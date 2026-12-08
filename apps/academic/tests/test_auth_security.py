from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse


@override_settings(AXES_ENABLED=False)
class AuthenticationSecurityTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.teacher = User.objects.create_user(username="security_teacher", password="LongSecurePassphrase!2026", role="TEACHER")
        cls.guidance = User.objects.create_user(username="security_guidance", password="LongSecurePassphrase!2026", role="GUIDANCE")
        cls.admin = User.objects.create_user(username="security_admin", password="LongSecurePassphrase!2026", role="ADMIN")

    def test_protected_page_redirects_anonymous_user(self):
        response = self.client.get(reverse("academic:students"))
        self.assertEqual(response.status_code, 302)
        self.assertIn("login", response.url)

    def test_valid_teacher_login(self):
        response = self.client.post(reverse("academic:login"), {"username": "security_teacher", "password": "LongSecurePassphrase!2026"})
        self.assertRedirects(response, reverse("academic:dashboard"))
        self.assertEqual(self.client.get(reverse("academic:students")).status_code, 200)

    def test_invalid_password_rejected(self):
        response = self.client.post(reverse("academic:login"), {"username": "security_teacher", "password": "wrong-password"})
        self.assertEqual(response.status_code, 200)
        self.assertFalse("_auth_user_id" in self.client.session)

    def test_teacher_can_access_interventions(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("academic:interventions")).status_code, 200)

    def test_guidance_cannot_access_grades(self):
        self.client.force_login(self.guidance)
        self.assertEqual(self.client.get(reverse("academic:grades")).status_code, 403)

    def test_logout_requires_post(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(reverse("academic:logout")).status_code, 405)
        response = self.client.post(reverse("academic:logout"))
        self.assertRedirects(response, reverse("academic:login"))
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_login_response_is_not_cached(self):
        response = self.client.get(reverse("academic:login"))
        self.assertIn("no-store", response.get("Cache-Control", ""))

    def test_root_displays_login_instead_of_landing_page(self):
        response = self.client.get(reverse("academic:landing"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "eduguard/login.html")
        self.assertContains(response, 'name="username"')
        self.assertContains(response, 'name="password"')
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        self.assertContains(response, 'id="toggleEduguardPassword"')
        self.assertContains(response, 'href="/forgot-password/"')
        self.assertContains(response, "eduguard/css/login.css")

    def test_every_role_can_sign_in_and_reach_its_dashboard(self):
        for user in (self.admin, self.teacher, self.guidance):
            with self.subTest(role=user.role):
                self.client.logout()
                response = self.client.post(reverse("academic:login"), {
                    "username": user.username, "password": "LongSecurePassphrase!2026",
                })
                self.assertRedirects(response, reverse("academic:dashboard"))
                self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
                self.assertEqual(self.client.get(reverse("academic:landing")).url, reverse("academic:dashboard"))

    def test_remember_me_preserves_session_expiry(self):
        credentials = {"username": self.teacher.username, "password": "LongSecurePassphrase!2026"}
        self.client.post(reverse("academic:login"), {**credentials, "remember_me": "on"})
        self.assertEqual(self.client.session.get_expiry_age(), 28800)
        self.assertFalse(self.client.session.get_expire_at_browser_close())
        self.client.logout()
        self.client.post(reverse("academic:login"), credentials)
        self.assertTrue(self.client.session.get_expire_at_browser_close())

    def test_failed_login_keeps_username_and_remember_choice(self):
        response = self.client.post(reverse("academic:login"), {
            "username": self.teacher.username, "password": "WrongPassword!",
            "remember_me": "on",
        })
        self.assertContains(response, "Invalid username or password.")
        self.assertContains(response, 'value="security_teacher"')
        self.assertContains(response, 'id="rememberMe" checked')
        self.assertNotContains(response, 'value="WrongPassword!"')

    def test_login_still_requires_csrf(self):
        from django.test import Client
        client = Client(enforce_csrf_checks=True)
        self.assertEqual(client.post(reverse("academic:login"), {
            "username": self.teacher.username, "password": "LongSecurePassphrase!2026",
        }).status_code, 403)


@override_settings(AXES_ENABLED=True, SECURE_SSL_REDIRECT=False)
class LoginLockoutPresentationTests(TestCase):
    def test_five_failures_show_five_minute_lockout_with_countdown(self):
        get_user_model().objects.create_user(
            username="lockout_ui_teacher", password="LongSecurePassphrase!2026", role="TEACHER",
        )
        for _ in range(5):
            response = self.client.post(reverse("academic:login"), {
                "username": "lockout_ui_teacher", "password": "WrongPassword!",
            })
        self.assertEqual(response.status_code, 429)
        self.assertContains(response, "5-minute security lockout", status_code=429)
        self.assertContains(response, 'id="lockout-countdown"', status_code=429)
        response = self.client.post(reverse("academic:login"), {
            "username": "lockout_ui_teacher", "password": "LongSecurePassphrase!2026",
        })
        self.assertEqual(response.status_code, 429)
        self.assertNotIn("_auth_user_id", self.client.session)
