import re
from datetime import timedelta
from unittest.mock import patch

from axes.models import AccessAttempt, AccessAttemptExpiration, AccessFailureLog, AccessLog
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import AccountUnlockChallenge, AccountUnlockThrottle
from .. import account_unlock


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AccountUnlockTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.principal = users.objects.create_superuser(username="unlock_principal", role="ADMIN", email="principal@example.test", password="InitialSchoolAccess!2026")
        cls.ict = users.objects.create_user(username="unlock_ict", role="ICT", email="ict@example.test", password="InitialSchoolAccess!2026")
        cls.teacher = users.objects.create_user(username="unlock_teacher", role="TEACHER", email="teacher@example.test", password="InitialSchoolAccess!2026")

    def setUp(self):
        self.start = reverse("academic:unlock_request")
        self.verify = reverse("academic:unlock_verify")
        self.complete = reverse("academic:unlock_complete")
        self.attempt = self.lock(self.principal)

    def lock(self, user, ip="127.0.0.1", username=None, agent="test-browser", failures=5):
        attempt = AccessAttempt.objects.create(username=username or user.username, ip_address=ip,
                                               user_agent=agent, failures_since_start=failures)
        AccessAttemptExpiration.objects.create(access_attempt=attempt, expires_at=timezone.now() + timedelta(minutes=5))
        return attempt

    def request_code(self, user=None, client=None, ip="127.0.0.1"):
        user = user or self.principal
        client = client or self.client
        response = client.post(self.start, {"username": user.username, "email": user.email}, REMOTE_ADDR=ip)
        self.assertRedirects(response, self.verify)
        return re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[-1].body).group(0)

    def wrong_code(self, code):
        return "000000" if code != "000000" else "111111"

    def allow_resend(self, user=None):
        user = user or self.principal
        AccountUnlockThrottle.objects.filter(key="account:" + str(user.pk)).update(last_attempt_at=timezone.now() - timedelta(seconds=61))

    def test_request_stores_only_code_hash_and_does_not_clear_lockout(self):
        code = self.request_code()
        challenge = AccountUnlockChallenge.objects.get(user=self.principal)
        state = self.client.session[account_unlock.SESSION_KEY]
        self.assertNotEqual(challenge.code_hash, code)
        self.assertEqual(len(challenge.code_hash), 64)
        self.assertNotIn("code", state)
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_success_is_targeted_preserves_history_password_and_role_and_is_audited(self):
        same_pair = self.lock(self.principal, agent="second-browser")
        other_ip = self.lock(self.principal, ip="127.0.0.2")
        other_user = self.lock(self.ict)
        failure = AccessFailureLog.objects.create(username=self.principal.username, ip_address="127.0.0.1", locked_out=True)
        login = AccessLog.objects.create(username=self.principal.username, ip_address="127.0.0.1")
        password = self.principal.password
        code = self.request_code()
        self.assertRedirects(self.client.post(self.verify, {"code": code}), self.complete)
        self.assertFalse(AccessAttempt.objects.filter(pk__in=[self.attempt.pk, same_pair.pk]).exists())
        self.assertTrue(AccessAttempt.objects.filter(pk=other_ip.pk).exists())
        self.assertTrue(AccessAttempt.objects.filter(pk=other_user.pk).exists())
        self.assertTrue(AccessFailureLog.objects.filter(pk=failure.pk).exists())
        self.assertTrue(AccessLog.objects.filter(pk=login.pk).exists())
        self.principal.refresh_from_db()
        self.assertEqual(self.principal.password, password)
        self.assertEqual(self.principal.role, "ADMIN")
        self.assertTrue(self.principal.is_superuser)
        self.assertNotIn("_auth_user_id", self.client.session)
        log = LogEntry.objects.get(change_message__contains="email OTP self-unlock")
        self.assertEqual(log.user, self.principal)
        self.assertNotIn(code, log.change_message)

    def test_principal_and_ict_can_recover_independently_when_both_locked(self):
        ict_attempt = self.lock(self.ict)
        second = Client()
        principal_code = self.request_code()
        ict_code = self.request_code(self.ict, second)
        self.assertEqual(self.client.post(self.verify, {"code": principal_code}).status_code, 302)
        self.assertTrue(AccessAttempt.objects.filter(pk=ict_attempt.pk).exists())
        self.assertEqual(second.post(self.verify, {"code": ict_code}).status_code, 302)
        self.assertFalse(AccessAttempt.objects.filter(pk=ict_attempt.pk).exists())
        self.ict.refresh_from_db()
        self.assertEqual(self.ict.role, "ICT")
        self.assertFalse(self.ict.is_superuser)

    def test_teacher_can_unlock_own_account_with_registered_email(self):
        attempt = self.lock(self.teacher)
        code = self.request_code(self.teacher)
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 302)
        self.assertFalse(AccessAttempt.objects.filter(pk=attempt.pk).exists())
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())

    def test_generic_request_and_verification_errors_do_not_disclose_account_existence(self):
        code = self.request_code()
        known = self.client.post(self.verify, {"code": self.wrong_code(code)})
        unknown = Client()
        response = unknown.post(self.start, {"username": "missing", "email": "missing@example.test"})
        self.assertRedirects(response, self.verify)
        invalid = unknown.post(self.verify, {"code": self.wrong_code(code)})
        self.assertEqual(invalid.status_code, known.status_code)
        self.assertEqual(invalid.context["error"], known.context["error"])
        self.assertEqual(len(mail.outbox), 1)

    def test_unlocked_wrong_email_inactive_and_shared_email_accounts_get_no_code(self):
        self.client.post(self.start, {"username": self.principal.username, "email": "wrong@example.test"})
        self.client.post(self.start, {"username": self.ict.username, "email": self.ict.email})
        self.principal.is_active = False
        self.principal.save(update_fields=["is_active"])
        self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email})
        self.principal.is_active = True
        self.principal.save(update_fields=["is_active"])
        get_user_model().objects.create_user(username="duplicate_email", email=self.principal.email)
        self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email})
        self.assertEqual(len(mail.outbox), 0)
        self.assertFalse(AccountUnlockChallenge.objects.exists())

    def test_browser_and_ip_binding_prevent_reuse_elsewhere(self):
        code = self.request_code()
        self.assertEqual(Client().post(self.verify, {"code": code}).status_code, 400)
        self.assertEqual(self.client.post(self.verify, {"code": code}, REMOTE_ADDR="127.0.0.2").status_code, 400)
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 302)

    def test_five_incorrect_codes_cannot_be_bypassed_by_refresh_or_cache_reset(self):
        code = self.request_code()
        for _ in range(4):
            self.assertEqual(self.client.post(self.verify, {"code": self.wrong_code(code)}).status_code, 400)
        self.assertEqual(self.client.post(self.verify, {"code": self.wrong_code(code)}).status_code, 429)
        cache.clear()
        self.client.get(self.verify)
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 429)
        self.assertEqual(AccountUnlockChallenge.objects.get().attempts, 5)
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())

    def test_malformed_codes_also_consume_the_verification_attempt_budget(self):
        self.request_code()
        for code in ["", "1", "abcdef", "１２３４５６"]:
            self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)
        self.assertEqual(self.client.post(self.verify, {"code": "9999999"}).status_code, 429)
        self.assertEqual(AccountUnlockChallenge.objects.get().attempts, 5)

    def test_expired_and_consumed_codes_cannot_unlock(self):
        code = self.request_code()
        AccountUnlockChallenge.objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())

    def test_code_is_single_use_even_if_old_session_state_is_restored(self):
        code = self.request_code()
        state = dict(self.client.session[account_unlock.SESSION_KEY])
        self.client.post(self.verify, {"code": code})
        attempt = self.lock(self.principal)
        session = self.client.session
        session[account_unlock.SESSION_KEY] = state
        session.save()
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)
        self.assertTrue(AccessAttempt.objects.filter(pk=attempt.pk).exists())

    def test_cooldown_does_not_destroy_existing_code_and_resend_invalidates_old_code(self):
        with patch("apps.academic.account_unlock.secrets.randbelow", return_value=123456):
            code = self.request_code()
        token = AccountUnlockChallenge.objects.get().token_hash
        self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email})
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(AccountUnlockChallenge.objects.get().token_hash, token)
        self.allow_resend()
        with patch("apps.academic.account_unlock.secrets.randbelow", return_value=654321):
            new_code = self.request_code()
        self.assertNotEqual(code, new_code)
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)
        self.assertEqual(self.client.post(self.verify, {"code": new_code}).status_code, 302)

    def test_send_limits_are_persistent_and_account_wide(self):
        for _ in range(5):
            self.request_code()
            self.allow_resend()
        self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email})
        self.assertEqual(len(mail.outbox), 5)
        cache.clear()
        other_ip = "127.0.0.2"
        self.lock(self.principal, ip=other_ip)
        Client().post(self.start, {"username": self.principal.username, "email": self.principal.email}, REMOTE_ADDR=other_ip)
        self.assertEqual(len(mail.outbox), 5)

    def test_ip_limit_and_expired_rate_window(self):
        for index in range(15):
            self.client.post(self.start, {"username": "missing" + str(index), "email": "missing@example.test"})
        self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email})
        self.assertEqual(len(mail.outbox), 0)
        AccountUnlockThrottle.objects.update(window_started_at=timezone.now() - timedelta(hours=2), last_attempt_at=timezone.now() - timedelta(hours=2))
        self.request_code()
        self.assertEqual(len(mail.outbox), 1)

    def test_password_email_role_or_active_status_change_revokes_outstanding_code(self):
        for field, value in [("password", "!changed"), ("email", "changed@example.test"), ("role", "TEACHER"), ("is_active", False), ("is_superuser", False)]:
            with self.subTest(field=field):
                self.principal.refresh_from_db()
                original = getattr(self.principal, field)
                AccountUnlockThrottle.objects.all().delete()
                code = self.request_code()
                get_user_model().objects.filter(pk=self.principal.pk).update(**{field: value})
                self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)
                self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())
                get_user_model().objects.filter(pk=self.principal.pk).update(**{field: original})
                self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)

    def test_case_variants_and_split_user_agent_counters_are_scoped_correctly(self):
        self.attempt.delete()
        first = self.lock(self.principal, username=self.principal.username.upper(), failures=2)
        second = self.lock(self.principal, agent="another-browser", failures=3)
        code = self.request_code()
        self.client.post(self.verify, {"code": code})
        self.assertFalse(AccessAttempt.objects.filter(pk__in=[first.pk, second.pk]).exists())

    @override_settings(AXES_CLIENT_IP_CALLABLE=lambda request: request.META.get("REMOTE_ADDR"))
    def test_ipv6_mapped_address_normalization_does_not_block_owner(self):
        ip = "::ffff:127.0.0.1"
        attempt = self.lock(self.principal, ip=ip)
        code = self.request_code(ip=ip)
        self.assertEqual(self.client.post(self.verify, {"code": code}, REMOTE_ADDR=ip).status_code, 302)
        self.assertFalse(AccessAttempt.objects.filter(pk=attempt.pk).exists())

    def test_failed_email_delivery_never_produces_a_usable_unlock(self):
        with patch("apps.academic.account_unlock.send_mail", side_effect=RuntimeError("SMTP unavailable")), patch("apps.academic.account_unlock.secrets.randbelow", return_value=123456):
            response = self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email})
        self.assertRedirects(response, self.verify)
        self.assertIsNotNone(AccountUnlockChallenge.objects.get().consumed_at)
        self.assertEqual(self.client.post(self.verify, {"code": "123456"}).status_code, 400)
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())

    def test_request_verify_require_csrf_and_get_does_not_send_or_unlock(self):
        self.assertEqual(self.client.get(self.start).status_code, 200)
        self.assertFalse(AccountUnlockChallenge.objects.exists())
        self.assertRedirects(self.client.get(self.complete), self.start)
        protected = Client(enforce_csrf_checks=True)
        self.assertEqual(protected.post(self.start, {"username": self.principal.username, "email": self.principal.email}).status_code, 403)
        self.assertEqual(protected.post(self.verify, {"code": "123456"}).status_code, 403)
        self.assertIn("no-store", self.client.get(self.start)["Cache-Control"])
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())

    def test_unlock_and_forgot_password_codes_are_separate(self):
        with patch("apps.academic.password_recovery.secrets.randbelow", return_value=111111):
            self.client.post(reverse("academic:forgot_password"), {"email": self.principal.email})
        with patch("apps.academic.account_unlock.secrets.randbelow", return_value=222222):
            self.request_code()
        self.assertEqual(self.client.post(self.verify, {"code": "111111"}).status_code, 400)
        self.assertEqual(self.client.post(reverse("academic:password_reset_verify"), {"code": "222222"}).status_code, 400)
        self.assertEqual(self.client.post(self.verify, {"code": "222222"}).status_code, 302)

    def test_audit_failure_rolls_back_unlock_and_keeps_challenge_usable(self):
        code = self.request_code()
        with patch("apps.academic.account_unlock.LogEntry.objects.create", side_effect=IntegrityError("audit unavailable")):
            with self.assertRaises(IntegrityError):
                self.client.post(self.verify, {"code": code})
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())
        self.assertIsNone(AccountUnlockChallenge.objects.get().consumed_at)
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 302)

    def test_verification_ignores_forged_target_account_fields(self):
        other = self.lock(self.ict)
        code = self.request_code()
        self.assertEqual(self.client.post(self.verify, {"code": code, "username": self.ict.username, "user_id": self.ict.pk, "email": self.ict.email}).status_code, 302)
        self.assertTrue(AccessAttempt.objects.filter(pk=other.pk).exists())
        self.assertFalse(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())

    def test_missing_client_ip_never_becomes_an_unscoped_reset(self):
        code = self.request_code()
        response = self.client.post(self.verify, {"code": code}, REMOTE_ADDR="")
        self.assertEqual(response.status_code, 400)
        self.assertTrue(AccessAttempt.objects.filter(pk=self.attempt.pk).exists())
        self.client.post(self.start, {"username": self.principal.username, "email": self.principal.email}, REMOTE_ADDR="")
        self.assertEqual(len(mail.outbox), 1)

    @override_settings(AXES_ENABLED=True)
    def test_real_axes_lockout_then_otp_unlock_then_normal_password_login(self):
        login = reverse("academic:login")
        data = {"username": self.principal.username, "password": "InitialSchoolAccess!2026"}
        response = self.client.post(login, data)
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "Unlock using email OTP", status_code=429)
        code = self.request_code()
        self.assertRedirects(self.client.post(self.verify, {"code": code}), self.complete)
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertRedirects(self.client.post(login, data), reverse("academic:dashboard"))
