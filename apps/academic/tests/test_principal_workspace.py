from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class PrincipalWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.principal = users.objects.create_superuser(username="workspace_principal", role="ADMIN", email="principal@example.test", password="InitialSchoolAccess!2026")
        cls.ict = users.objects.create_user(username="workspace_ict", role="ICT", email="ict@example.test")
        cls.teacher = users.objects.create_user(username="workspace_teacher", role="TEACHER", email="teacher@example.test")
        cls.guidance = users.objects.create_user(username="workspace_guidance", role="GUIDANCE", email="guidance@example.test")

    def setUp(self):
        self.client.force_login(self.principal)

    def url(self, name, *args):
        return reverse("academic:" + name, args=args)

    def create_data(self, **overrides):
        data = {"username": "new_ict_coordinator", "first_name": "ICT", "last_name": "Coordinator",
                "email": "newict@example.test", "role": "ICT", "is_active": "on",
                "password1": "TemporarySchoolAccess!2026", "password2": "TemporarySchoolAccess!2026"}
        data.update(overrides)
        return data

    def edit_data(self, user, **overrides):
        data = {"username": user.username, "first_name": user.first_name, "last_name": user.last_name,
                "email": user.email, "role": user.role, "is_active": "on"}
        data.update(overrides)
        return data

    def test_principal_dashboard_prioritizes_academics_and_hides_direct_support_links(self):
        response = self.client.get(self.url("dashboard"))
        for name in ["lesson_plans", "lesson_schedules", "requirements", "principal_administrators", "admin_activity", "my_account", "advanced_administration"]:
            self.assertContains(response, 'href="' + self.url(name) + '"')
        for url in [self.url("admin_accounts"), self.url("admin_account_create"), self.url("admin_login_security"), self.url("school_setup", "school-years")]:
            self.assertNotContains(response, 'href="' + url + '"')
        self.assertNotContains(self.client.get(self.url("students")), 'href="' + self.url("school_setup_add", "students") + '"')

    def test_advanced_hub_retains_principal_recovery_and_school_setup(self):
        response = self.client.get(self.url("advanced_administration"))
        for url in [self.url("admin_accounts"), self.url("admin_login_security"), self.url("advanced_reports"), self.url("school_setup", "students")]:
            self.assertContains(response, 'href="' + url + '"')
        self.assertEqual(self.client.get(self.url("admin_account_password", self.teacher.pk)).status_code, 200)

    def test_advanced_and_administrator_routes_are_principal_only(self):
        urls = [self.url("advanced_administration"), self.url("advanced_reports"), self.url("principal_administrators"), self.url("principal_administrator_create"),
                self.url("principal_administrator_edit", self.ict.pk), self.url("principal_administrator_password", self.ict.pk)]
        for user in [self.ict, self.teacher, self.guidance]:
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)

    def test_ict_retains_routine_technical_navigation(self):
        self.client.force_login(self.ict)
        response = self.client.get(self.url("dashboard"))
        for url in [self.url("admin_accounts"), self.url("admin_login_security"), self.url("school_setup", "school-years"), self.url("my_account")]:
            self.assertContains(response, 'href="' + url + '"')
        self.assertNotContains(response, 'href="' + self.url("advanced_administration") + '"')

    def test_administrator_list_excludes_regular_staff_and_creation_is_scoped(self):
        response = self.client.get(self.url("principal_administrators"))
        self.assertEqual({user.pk for user in response.context["account_page"]}, {self.principal.pk, self.ict.pk})
        self.assertNotContains(response, self.teacher.username)
        self.assertEqual(self.client.get(self.url("principal_administrators"), {"q": self.teacher.username}).context["account_page"].paginator.count, 0)
        response = self.client.post(self.url("principal_administrator_create"), self.create_data(role="TEACHER"))
        self.assertIn("role", response.context["form"].errors)
        self.assertFalse(get_user_model().objects.filter(username="new_ict_coordinator").exists())
        self.assertRedirects(self.client.post(self.url("principal_administrator_create"), self.create_data()), self.url("principal_administrators"))

    def test_scoped_administrator_edit_and_password_reject_teacher_targets(self):
        for name in ["principal_administrator_edit", "principal_administrator_password"]:
            self.assertEqual(self.client.get(self.url(name, self.teacher.pk)).status_code, 404)
            self.assertEqual(self.client.post(self.url(name, self.teacher.pk), {}).status_code, 404)
        response = self.client.post(self.url("principal_administrator_edit", self.ict.pk), self.edit_data(self.ict, role="TEACHER"))
        self.assertIn("role", response.context["form"].errors)
        self.assertRedirects(self.client.post(self.url("principal_administrator_edit", self.ict.pk), self.edit_data(self.ict, first_name="Updated")), self.url("principal_administrators"))

    def test_my_account_targets_current_user_and_locks_role_and_active_status(self):
        for actor in [self.principal, self.ict]:
            self.client.force_login(actor)
            response = self.client.get(self.url("my_account"))
            self.assertTrue(response.context["form"].fields["role"].disabled)
            self.assertTrue(response.context["form"].fields["is_active"].disabled)
            self.assertEqual(response.context["account"].pk, actor.pk)
            self.assertRedirects(self.client.post(self.url("my_account"), self.edit_data(actor, first_name="Updated self", role="GUIDANCE", is_active="", pk=self.teacher.pk)), self.url("my_account"))
            actor.refresh_from_db()
            self.assertEqual(actor.first_name, "Updated self")
            self.assertTrue(actor.is_active)
        self.principal.refresh_from_db()
        self.ict.refresh_from_db()
        self.teacher.refresh_from_db()
        self.assertEqual(self.principal.role, "ADMIN")
        self.assertEqual(self.ict.role, "ICT")
        self.assertEqual(self.teacher.first_name, "")

    def test_my_password_preserves_session_and_returns_to_my_account(self):
        data = {"new_password1": "UpdatedSchoolAccess!2026", "new_password2": "UpdatedSchoolAccess!2026"}
        self.assertRedirects(self.client.post(self.url("my_password"), data), self.url("my_account"))
        self.principal.refresh_from_db()
        self.assertTrue(self.principal.check_password(data["new_password1"]))
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 200)

    def test_principal_reports_focus_on_academics_and_setup_reports_remain_in_advanced(self):
        response = self.client.get(self.url("admin_reports"))
        self.assertContains(response, "Module reports")
        self.assertNotContains(response, "<h3>School setup exports</h3>")
        response = self.client.get(self.url("advanced_reports"))
        self.assertContains(response, "School setup exports")
        self.assertNotContains(response, "Export lesson-plan CSV")
        self.assertContains(response, self.url("admin_export", "summary") + "?scope=setup")
        response = self.client.get(self.url("admin_export", "summary"), {"scope": "setup"})
        self.assertContains(response, "School accounts")
        self.assertNotContains(response, "Approved lesson plans")

    def test_each_new_screen_highlights_one_navigation_link(self):
        urls = [self.url("advanced_administration"), self.url("advanced_reports"), self.url("principal_administrators"), self.url("principal_administrator_create"),
                self.url("principal_administrator_edit", self.ict.pk), self.url("principal_administrator_password", self.ict.pk), self.url("my_account"), self.url("my_password")]
        for url in urls:
            self.assertContains(self.client.get(url), 'class="nav-link active"', count=1)

    def test_new_account_writes_require_csrf(self):
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.principal)
        for url in [self.url("principal_administrator_create"), self.url("principal_administrator_edit", self.ict.pk),
                    self.url("principal_administrator_password", self.ict.pk), self.url("my_account"), self.url("my_password")]:
            self.assertEqual(protected.post(url, {}).status_code, 403)
