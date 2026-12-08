import re
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .. import password_recovery


@override_settings(
    AXES_ENABLED=False,
    EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend",
)
class PasswordRecoveryTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = get_user_model().objects.create_user(
            username="recovery_teacher",
            email="recovery@example.com",
            password="InitialStrongPassphrase!2026",
            role="TEACHER",
        )
        self.start = reverse("academic:forgot_password")
        self.verify = reverse("academic:password_reset_verify")
        self.create = reverse("academic:password_reset_create")

    def request_code(self):
        response = self.client.post(self.start, {"email": self.user.email})
        self.assertRedirects(response, reverse("academic:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[0].body)
        self.assertIsNotNone(code)
        return code.group(0)

    def test_known_email_gets_otp_not_link(self):
        code = self.request_code()
        self.assertEqual(len(code), 6)
        self.assertNotIn("/forgot-password/confirm/", mail.outbox[0].body)

    def test_unknown_email_is_not_disclosed(self):
        response = self.client.post(self.start, {"email": "missing@example.com"})
        self.assertRedirects(response, reverse("academic:password_reset_done"))
        self.assertEqual(len(mail.outbox), 0)

    def test_inactive_user_cannot_get_code(self):
        self.user.is_active = False
        self.user.save(update_fields=["is_active"])
        self.client.post(self.start, {"email": self.user.email})
        self.assertEqual(len(mail.outbox), 0)

    def test_password_form_blocked_without_verified_code(self):
        self.assertRedirects(self.client.get(self.create), self.start)
        self.assertRedirects(self.client.post(self.create, {
            "new_password1": "ChangedStrongPassphrase!2026",
            "new_password2": "ChangedStrongPassphrase!2026",
        }), self.start)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("InitialStrongPassphrase!2026"))

    def test_valid_code_resets_password_and_is_single_use(self):
        code = self.request_code()
        self.assertRedirects(self.client.post(self.verify, {"code": code}), self.create)
        self.assertContains(self.client.get(self.create), "Create a new password")
        response = self.client.post(self.create, {
            "new_password1": "ChangedStrongPassphrase!2026",
            "new_password2": "ChangedStrongPassphrase!2026",
        })
        self.assertRedirects(response, reverse("academic:password_reset_complete"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password("ChangedStrongPassphrase!2026"))
        self.assertRedirects(self.client.get(self.create), self.start)
        self.assertNotEqual(self.client.post(self.verify, {"code": code}).status_code, 302)

    def test_invalid_code_is_rejected(self):
        code = self.request_code()
        incorrect = "000000" if code != "000000" else "111111"
        response = self.client.post(self.verify, {"code": incorrect})
        self.assertEqual(response.status_code, 400)
        self.assertRedirects(self.client.get(self.create), self.start)

    def test_five_wrong_codes_invalidate_recovery(self):
        code = self.request_code()
        incorrect = "000000" if code != "000000" else "111111"
        for _ in range(4):
            self.assertEqual(self.client.post(self.verify, {"code": incorrect}).status_code, 400)
        self.assertEqual(self.client.post(self.verify, {"code": incorrect}).status_code, 429)
        self.assertRedirects(self.client.get(self.create), self.start)

    def test_expired_code_cannot_be_used(self):
        code = self.request_code()
        state = self.client.session
        payload = state[password_recovery.SESSION_KEY]
        payload["expires"] = 1
        state[password_recovery.SESSION_KEY] = payload
        state.save()
        response = self.client.post(self.verify, {"code": code})
        self.assertEqual(response.status_code, 400)

    def test_password_change_before_verification_invalidates_code(self):
        code = self.request_code()
        self.user.set_password("ChangedByAdminSecurePassword!2026")
        self.user.save(update_fields=["password"])
        self.assertEqual(self.client.post(self.verify, {"code": code}).status_code, 400)

    def test_legacy_token_link_does_not_bypass_otp(self):
        from django.contrib.auth.tokens import default_token_generator
        from django.utils.encoding import force_bytes
        from django.utils.http import urlsafe_base64_encode
        uid = urlsafe_base64_encode(force_bytes(self.user.pk))
        token = default_token_generator.make_token(self.user)
        url = reverse("academic:password_reset_confirm", kwargs={"uidb64": uid, "token": token})
        self.assertRedirects(self.client.get(url), self.start)

    def test_resending_too_soon_does_not_issue_another_code(self):
        self.request_code()
        response = self.client.post(self.start, {"email": self.user.email})
        self.assertRedirects(response, reverse("academic:password_reset_done"))
        self.assertEqual(len(mail.outbox), 1)

    def test_verified_window_expires(self):
        code = self.request_code()
        self.client.post(self.verify, {"code": code})
        state = self.client.session
        payload = state[password_recovery.SESSION_KEY]
        payload["verified_at"] = 1
        state[password_recovery.SESSION_KEY] = payload
        state.save()
        self.assertRedirects(self.client.get(self.create), self.start)
