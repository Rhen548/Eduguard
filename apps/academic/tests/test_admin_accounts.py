from datetime import timedelta
from unittest.mock import patch

from axes.models import AccessAttempt, AccessAttemptExpiration, AccessFailureLog, AccessLog
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core import mail
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class AdminAccountManagementTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_user(username="account_admin", email="admin@example.test", role="ADMIN", password="InitialSecurePassphrase!2026")
        cls.teacher = User.objects.create_user(username="account_teacher", email="teacher@example.test", role="TEACHER", password="InitialSecurePassphrase!2026")
        cls.guidance = User.objects.create_user(username="account_guidance", email="guidance@example.test", role="GUIDANCE")
        cls.superuser = User.objects.create_superuser(username="protected_admin", email="protected@example.test", password="InitialSecurePassphrase!2026")

    def setUp(self):
        self.client.force_login(self.admin)
        self.list_url = reverse("academic:admin_accounts")
        self.create_url = reverse("academic:admin_account_create")

    def create_data(self, **overrides):
        data = {"username": "new_teacher", "first_name": "New", "last_name": "Teacher", "email": "new@example.test", "role": "TEACHER", "is_active": "on", "password1": "NewSecurePassphrase!2026", "password2": "NewSecurePassphrase!2026"}
        data.update(overrides)
        return data

    def edit_url(self, account):
        return reverse("academic:admin_account_edit", args=[account.pk])

    def password_url(self, account):
        return reverse("academic:admin_account_password", args=[account.pk])

    def edit_data(self, account, **overrides):
        data = {"username": account.username, "first_name": account.first_name, "last_name": account.last_name, "email": account.email, "role": account.role, "is_active": "on" if account.is_active else ""}
        data.update(overrides)
        return data

    def test_account_pages_are_in_eduguard_and_contain_no_django_admin_link(self):
        response = self.client.get(self.list_url)
        self.assertContains(response, "Create user")
        self.assertNotContains(response, 'href="/admin/')
        for url in (self.create_url, self.edit_url(self.teacher), self.password_url(self.teacher), reverse("academic:admin_login_security"), reverse("academic:admin_activity")):
            self.assertEqual(self.client.get(url).status_code, 200)

    def test_create_all_school_roles_without_granting_system_privileges(self):
        for role in ("ADMIN", "TEACHER", "GUIDANCE"):
            response = self.client.post(self.create_url, self.create_data(
                username=f"new_{role.lower()}", email=f"{role.lower()}_new@example.test", role=role,
                is_staff="on", is_superuser="on", user_permissions=[1], groups=[1],
            ))
            self.assertRedirects(response, self.list_url)
            account = get_user_model().objects.get(username=f"new_{role.lower()}")
            self.assertEqual(account.role, role)
            self.assertTrue(account.check_password("NewSecurePassphrase!2026"))
            self.assertFalse(account.is_staff)
            self.assertFalse(account.is_superuser)
            self.assertEqual(account.user_permissions.count(), 0)
            self.assertTrue(LogEntry.objects.filter(user=self.admin, object_id=str(account.pk), action_flag=1).exists())

    def test_created_user_can_use_existing_role_login(self):
        self.client.post(self.create_url, self.create_data())
        self.client.logout()
        self.assertRedirects(self.client.post(reverse("academic:login"), {"username": "new_teacher", "password": "NewSecurePassphrase!2026"}), reverse("academic:dashboard"))

    @override_settings(EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
    def test_new_account_uses_existing_forgot_password_otp_flow(self):
        import re
        self.client.post(self.create_url, self.create_data())
        self.client.post(reverse("academic:forgot_password"), {"email": "new@example.test"})
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[0].body).group(0)
        self.assertRedirects(self.client.post(reverse("academic:password_reset_verify"), {"code": code}), reverse("academic:password_reset_create"))
        response = self.client.post(reverse("academic:password_reset_create"), {"new_password1": "OtpChangedSecurePassphrase!2026", "new_password2": "OtpChangedSecurePassphrase!2026"})
        self.assertRedirects(response, reverse("academic:password_reset_complete"))
        self.assertTrue(get_user_model().objects.get(username="new_teacher").check_password("OtpChangedSecurePassphrase!2026"))

    def test_unique_valid_email_is_required_for_otp(self):
        for email in ("", "not-an-email", "TEACHER@EXAMPLE.TEST"):
            response = self.client.post(self.create_url, self.create_data(email=email))
            self.assertIn("email", response.context["form"].errors)
        self.assertFalse(get_user_model().objects.filter(username="new_teacher").exists())

    def test_duplicate_username_weak_password_and_mismatch_are_rejected(self):
        for overrides, field in [({"username": "ACCOUNT_TEACHER"}, "username"), ({"password1": "tiny", "password2": "tiny"}, "password2"), ({"password2": "DifferentSecurePassphrase!2026"}, "password2")]:
            response = self.client.post(self.create_url, self.create_data(**overrides))
            self.assertIn(field, response.context["form"].errors)

    def test_edit_role_and_profile_ignores_forged_privileges(self):
        response = self.client.post(self.edit_url(self.teacher), self.edit_data(self.teacher, first_name="Updated", role="GUIDANCE", is_staff="on", is_superuser="on"))
        self.assertRedirects(response, self.list_url)
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.first_name, "Updated")
        self.assertEqual(self.teacher.role, "GUIDANCE")
        self.assertFalse(self.teacher.is_staff)
        self.assertFalse(self.teacher.is_superuser)

    def test_edit_rejects_duplicate_username_and_email(self):
        response = self.client.post(self.edit_url(self.teacher), self.edit_data(self.teacher, username=self.guidance.username.upper(), email=self.guidance.email.upper()))
        self.assertIn("username", response.context["form"].errors)
        self.assertIn("email", response.context["form"].errors)

    def test_deactivation_retains_account_and_blocks_existing_session(self):
        teacher_client = Client()
        teacher_client.force_login(self.teacher)
        self.assertEqual(teacher_client.get(reverse("academic:dashboard")).status_code, 200)
        self.assertRedirects(self.client.post(self.edit_url(self.teacher), self.edit_data(self.teacher, is_active="")), self.list_url)
        self.teacher.refresh_from_db()
        self.assertFalse(self.teacher.is_active)
        self.assertEqual(teacher_client.get(reverse("academic:dashboard")).status_code, 302)
        self.assertTrue(get_user_model().objects.filter(pk=self.teacher.pk).exists())
        self.assertRedirects(self.client.post(self.edit_url(self.teacher), self.edit_data(self.teacher, is_active="on")), self.list_url)

    def test_admin_cannot_deactivate_or_change_own_role(self):
        response = self.client.post(self.edit_url(self.admin), self.edit_data(self.admin, is_active="", role="TEACHER"))
        self.assertIn("is_active", response.context["form"].errors)
        self.assertIn("role", response.context["form"].errors)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertEqual(self.admin.role, "ADMIN")

    def test_last_active_admin_cannot_be_removed(self):
        self.superuser.is_active = False
        self.superuser.save()
        response = self.client.post(self.edit_url(self.admin), self.edit_data(self.admin, is_active="", role="TEACHER"))
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertTrue(get_user_model().objects.get(pk=self.admin.pk).is_active)

    def test_normal_admin_cannot_edit_or_reset_superuser(self):
        for url in (self.edit_url(self.superuser), self.password_url(self.superuser)):
            self.assertEqual(self.client.get(url).status_code, 404)
            self.assertEqual(self.client.post(url, self.edit_data(self.superuser)).status_code, 404)

    def test_superuser_can_manage_existing_protected_account(self):
        self.client.force_login(self.superuser)
        self.assertEqual(self.client.get(self.edit_url(self.superuser)).status_code, 200)
        self.assertEqual(self.client.get(self.password_url(self.superuser)).status_code, 200)

    def test_password_reset_uses_validators_and_invalidates_other_sessions(self):
        teacher_client = Client()
        teacher_client.force_login(self.teacher)
        response = self.client.post(self.password_url(self.teacher), {"new_password1": "tiny", "new_password2": "tiny"})
        self.assertTrue(response.context["form"].errors)
        response = self.client.post(self.password_url(self.teacher), {"new_password1": "ChangedSecurePassphrase!2026", "new_password2": "ChangedSecurePassphrase!2026"})
        self.assertRedirects(response, self.list_url)
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.check_password("ChangedSecurePassphrase!2026"))
        self.assertEqual(teacher_client.get(reverse("academic:dashboard")).status_code, 302)
        self.assertFalse(LogEntry.objects.filter(change_message__contains="ChangedSecurePassphrase").exists())

    def test_own_password_change_preserves_admin_session(self):
        response = self.client.post(self.password_url(self.admin), {"new_password1": "ChangedSecurePassphrase!2026", "new_password2": "ChangedSecurePassphrase!2026"})
        self.assertRedirects(response, self.list_url)
        self.assertEqual(self.client.get(reverse("academic:administration")).status_code, 200)

    def test_teacher_guidance_and_anonymous_cannot_access_account_controls(self):
        urls = [self.list_url, self.create_url, self.edit_url(self.teacher), self.password_url(self.teacher), reverse("academic:admin_login_security"), reverse("academic:admin_activity")]
        for user in (self.teacher, self.guidance):
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_csrf_required_for_account_controls(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        for url in (self.create_url, self.edit_url(self.teacher), self.password_url(self.teacher)):
            self.assertEqual(client.post(url, {}).status_code, 403)

    def test_concurrent_duplicate_account_create_returns_readable_form_error(self):
        with patch("apps.academic.account_views.AccountCreateForm.save", side_effect=IntegrityError("duplicate username")):
            response = self.client.post(self.create_url, self.create_data())
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertFalse(get_user_model().objects.filter(username="new_teacher").exists())

    def test_legacy_django_admin_urls_redirect_to_eduguard(self):
        for url in ("/admin/", "/admin/login/", "/admin/accounts/user/add/", "/admin/auth/group/"):
            self.assertRedirects(self.client.get(url), reverse("academic:administration"))


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class AdminLoginSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_user(username="security_console_admin", role="ADMIN")
        cls.teacher = User.objects.create_user(username="security_console_teacher", role="TEACHER")
        cls.superuser = User.objects.create_superuser(username="security_console_super", email="super@example.test", password="SecurePassphrase!2026")

    def setUp(self):
        self.client.force_login(self.admin)

    def attempt(self, username="locked_teacher", ip="127.0.0.1", agent="test"):
        attempt = AccessAttempt.objects.create(username=username, ip_address=ip, user_agent=agent, failures_since_start=5, get_data="private_get_marker", post_data="private_password_marker")
        AccessAttemptExpiration.objects.create(access_attempt=attempt, expires_at=timezone.now() + timedelta(minutes=5))
        return attempt

    def url(self, attempt):
        return reverse("academic:admin_login_unlock", args=[attempt.pk])

    def test_reset_targets_only_selected_username_and_ip_and_retains_history(self):
        first = self.attempt()
        same_pair = self.attempt(agent="another-browser")
        other_ip = self.attempt(ip="127.0.0.2")
        other_user = self.attempt(username="another_teacher")
        failure = AccessFailureLog.objects.create(username="locked_teacher", ip_address="127.0.0.1", locked_out=True)
        login = AccessLog.objects.create(username="locked_teacher", ip_address="127.0.0.1")
        response = self.client.post(self.url(first))
        self.assertRedirects(response, reverse("academic:admin_login_security"))
        self.assertFalse(AccessAttempt.objects.filter(pk__in=[first.pk, same_pair.pk]).exists())
        self.assertTrue(AccessAttempt.objects.filter(pk=other_ip.pk).exists())
        self.assertTrue(AccessAttempt.objects.filter(pk=other_user.pk).exists())
        self.assertTrue(AccessFailureLog.objects.filter(pk=failure.pk).exists())
        self.assertTrue(AccessLog.objects.filter(pk=login.pk).exists())
        self.assertTrue(LogEntry.objects.filter(change_message__contains="Reset failed login attempts").exists())

    def test_no_login_payload_or_password_is_displayed(self):
        self.attempt()
        response = self.client.get(reverse("academic:admin_login_security"))
        self.assertContains(response, "locked_teacher")
        self.assertNotContains(response, "private_get_marker")
        self.assertNotContains(response, "private_password_marker")

    def test_unknown_or_incomplete_entry_cannot_trigger_global_reset(self):
        incomplete = self.attempt(ip=None)
        valid = self.attempt()
        self.assertEqual(self.client.post(self.url(incomplete)).status_code, 400)
        self.assertTrue(AccessAttempt.objects.filter(pk=valid.pk).exists())
        self.assertEqual(self.client.post(reverse("academic:admin_login_unlock", args=[999999])).status_code, 404)

    def test_protected_admin_attempts_require_superuser(self):
        attempt = self.attempt(username=self.superuser.username.upper())
        self.assertEqual(self.client.post(self.url(attempt)).status_code, 403)
        self.client.force_login(self.superuser)
        self.assertRedirects(self.client.post(self.url(attempt)), reverse("academic:admin_login_security"))

    def test_reset_requires_post_csrf_and_admin_role(self):
        attempt = self.attempt()
        self.assertEqual(self.client.get(self.url(attempt)).status_code, 405)
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.url(attempt)).status_code, 403)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.url(attempt)).status_code, 403)
        self.assertTrue(AccessAttempt.objects.filter(pk=attempt.pk).exists())

    @override_settings(AXES_ENABLED=True)
    def test_real_locked_out_user_can_log_in_after_admin_resets_attempts(self):
        self.teacher.set_password("SecurePassphrase!2026")
        self.teacher.save()
        browser = Client()
        for _ in range(5):
            response = browser.post(reverse("academic:login"), {"username": self.teacher.username, "password": "wrong"})
        self.assertEqual(response.status_code, 429)
        attempt = AccessAttempt.objects.get(username=self.teacher.username)
        self.assertRedirects(self.client.post(self.url(attempt)), reverse("academic:admin_login_security"))
        self.assertRedirects(browser.post(reverse("academic:login"), {"username": self.teacher.username, "password": "SecurePassphrase!2026"}), reverse("academic:dashboard"))
