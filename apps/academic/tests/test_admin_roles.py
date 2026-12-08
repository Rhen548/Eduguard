import re

from axes.models import AccessAttempt
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core import mail
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..models import ClassSection, GradeLevel, LessonPlan, LessonPlanSchedule, SchoolYear, Subject
from ..school_admin_views import _log


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   EMAIL_BACKEND="django.core.mail.backends.locmem.EmailBackend")
class AdminRoleSeparationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.principal = users.objects.create_superuser(username="principal", role="ADMIN", email="principal@example.test", password="InitialSchoolAccess!2026")
        cls.other_principal = users.objects.create_user(username="other_principal", role="ADMIN", email="otherprincipal@example.test")
        cls.ict = users.objects.create_user(username="ict_coordinator", role="ICT", email="ict@example.test", password="InitialSchoolAccess!2026")
        cls.other_ict = users.objects.create_user(username="other_ict", role="ICT", email="otherict@example.test")
        cls.teacher = users.objects.create_user(username="role_teacher", role="TEACHER", email="teacher@example.test")
        cls.guidance = users.objects.create_user(username="role_guidance", role="GUIDANCE", email="guidance@example.test")
        year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="Rizal", school_year=year, grade_level=grade, adviser=cls.teacher)
        cls.plan = LessonPlan.objects.create(title="Private academic submission", subject="Math", section=cls.section,
                                            submitted_by=cls.teacher, file="lesson_plans/not-opened.pdf", original_filename="lesson.pdf", file_size=1)

    def setUp(self):
        self.client.force_login(self.ict)

    def url(self, name, *args):
        return reverse("academic:" + name, args=args)

    def account_data(self, role="TEACHER", **overrides):
        data = {"username": "new_staff", "first_name": "New", "last_name": "Staff",
                "email": "newstaff@example.test", "role": role, "is_active": "on",
                "password1": "TemporarySchoolAccess!2026", "password2": "TemporarySchoolAccess!2026"}
        data.update(overrides)
        return data

    def edit_data(self, account, **overrides):
        data = {"username": account.username, "first_name": account.first_name, "last_name": account.last_name,
                "email": account.email, "role": account.role, "is_active": "on"}
        data.update(overrides)
        return data

    def test_ict_can_sign_in_and_reaches_technical_dashboard(self):
        self.client.logout()
        response = self.client.post(self.url("login"), {"username": "ict_coordinator", "password": "InitialSchoolAccess!2026"})
        self.assertRedirects(response, self.url("dashboard"))
        response = self.client.get(self.url("dashboard"))
        self.assertTemplateUsed(response, "eduguard/admin_overview.html")
        self.assertContains(response, "System Administration")
        self.assertContains(response, "ICT Coordinator / System Admin")
        self.assertContains(response, "admin-interface")
        for name in ["lesson_plans", "lesson_schedules", "learning_materials", "requirements", "attendance", "grades", "interventions", "early_warning"]:
            self.assertNotContains(response, 'href="' + self.url(name) + '"')
        self.assertNotContains(response, "Submitted lesson plans")

    def test_ict_cannot_open_or_post_to_academic_views_or_downloads(self):
        urls = [self.url(name) for name in ["lesson_plans", "lesson_schedules", "lesson_schedule_create", "lesson_plan_upload",
                                           "lesson_plan_export", "learning_materials", "material_upload", "requirements",
                                           "requirement_create", "grades", "attendance", "early_warning", "interventions"]]
        urls += [self.url(name, self.plan.pk) for name in ["lesson_plan_detail", "lesson_plan_review", "lesson_plan_download", "lesson_plan_revision"]]
        urls += [self.url("lesson_plan_version_download", self.plan.pk, 1)]
        for url in urls:
            with self.subTest(url=url):
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)

    def test_ict_can_manage_school_setup_and_export_technical_reports(self):
        self.assertEqual(self.client.get(self.url("school_setup", "sections")).status_code, 200)
        response = self.client.post(self.url("school_setup_add", "subjects"), {"code": "SCI", "name": "Science", "is_active": "on", "grade_levels": [self.section.grade_level_id]})
        self.assertEqual(response.status_code, 302)
        self.assertTrue(Subject.objects.filter(name="Science").exists())
        self.assertEqual(self.client.get(self.url("admin_export", "subjects")).status_code, 200)
        response = self.client.get(self.url("admin_export", "summary"))
        self.assertContains(response, "School accounts")
        self.assertNotContains(response, "Approved lesson plans")
        for name in ["reports", "admin_reports"]:
            response = self.client.get(self.url(name))
            self.assertContains(response, "School Setup Reports")
            self.assertNotContains(response, "Export lesson-plan CSV")

    def test_principal_can_create_ict_without_granting_django_superuser_privileges(self):
        self.client.force_login(self.principal)
        response = self.client.post(self.url("admin_account_create"), self.account_data(role="ICT", is_superuser="on", is_staff="on"))
        self.assertEqual(response.status_code, 302)
        account = get_user_model().objects.get(username="new_staff")
        self.assertEqual(account.role, "ICT")
        self.assertFalse(account.is_superuser)
        self.assertFalse(account.is_staff)

    def test_ict_can_create_regular_staff_but_not_principal_or_ict_accounts(self):
        for role in ["ADMIN", "ICT"]:
            response = self.client.post(self.url("admin_account_create"), self.account_data(role=role))
            self.assertIn("role", response.context["form"].errors)
        self.assertFalse(get_user_model().objects.filter(username="new_staff").exists())
        for role in ["TEACHER", "GUIDANCE"]:
            response = self.client.post(self.url("admin_account_create"), self.account_data(role=role,
                                        username="new_" + role.lower(), email=role.lower() + "new@example.test"))
            self.assertEqual(response.status_code, 302)

    def test_ict_cannot_edit_or_reset_any_principal_or_peer_ict_account(self):
        for account in [self.principal, self.other_principal, self.other_ict]:
            for name in ["admin_account_edit", "admin_account_password"]:
                self.assertEqual(self.client.get(self.url(name, account.pk)).status_code, 404)
                self.assertEqual(self.client.post(self.url(name, account.pk), self.edit_data(account)).status_code, 404)
        response = self.client.get(self.url("admin_accounts"))
        allowed = {account.pk for account, manageable in response.context["account_rows"] if manageable}
        self.assertEqual(allowed, {self.ict.pk, self.teacher.pk, self.guidance.pk})

    def test_ict_cannot_promote_regular_account_or_self_even_with_forged_fields(self):
        for role in ["ADMIN", "ICT"]:
            response = self.client.post(self.url("admin_account_edit", self.teacher.pk), self.edit_data(self.teacher, role=role))
            self.assertIn("role", response.context["form"].errors)
        response = self.client.post(self.url("admin_account_edit", self.ict.pk), self.edit_data(self.ict, role="ADMIN", is_superuser="on", is_staff="on"))
        self.assertEqual(response.status_code, 302)
        self.ict.refresh_from_db()
        self.assertEqual(self.ict.role, "ICT")
        self.assertFalse(self.ict.is_superuser)
        self.assertFalse(self.ict.is_staff)

    def test_ict_can_reset_teacher_password_and_own_password_preserves_session(self):
        data = {"new_password1": "ChangedSchoolAccess!2026", "new_password2": "ChangedSchoolAccess!2026"}
        self.assertEqual(self.client.post(self.url("admin_account_password", self.teacher.pk), data).status_code, 302)
        self.teacher.refresh_from_db()
        self.assertTrue(self.teacher.check_password(data["new_password1"]))
        self.assertEqual(self.client.post(self.url("admin_account_password", self.ict.pk), data).status_code, 302)
        self.assertEqual(self.client.get(self.url("dashboard")).status_code, 200)

    def test_ict_cannot_reset_principal_lockout_but_can_reset_staff(self):
        for account in [self.principal, self.other_principal, self.teacher]:
            attempt = AccessAttempt.objects.create(username=account.username, ip_address="127.0.0.1", failures_since_start=5)
            response = self.client.post(self.url("admin_login_unlock", attempt.pk))
            if account.role == "ADMIN":
                self.assertEqual(response.status_code, 403)
                self.assertTrue(AccessAttempt.objects.filter(pk=attempt.pk).exists())
            else:
                self.assertEqual(response.status_code, 302)
                self.assertFalse(AccessAttempt.objects.filter(pk=attempt.pk).exists())

    def test_ict_activity_and_dashboard_exclude_academic_audit_details(self):
        from types import SimpleNamespace
        request = SimpleNamespace(user=self.principal)
        _log(request, self.plan, message="Private academic review feedback.")
        _log(request, self.section, message="Updated adviser assignment.")
        _log(request, self.teacher, message="Updated teacher account.")
        for name in ["admin_activity", "dashboard"]:
            response = self.client.get(self.url(name))
            self.assertNotContains(response, "Private academic review feedback.")
            self.assertNotContains(response, self.plan.title)
            self.assertContains(response, "Updated adviser assignment.")
        self.client.force_login(self.principal)
        self.assertContains(self.client.get(self.url("admin_activity")), "Private academic review feedback.")

    def test_principal_keeps_academic_review_and_can_manage_ict(self):
        self.client.force_login(self.principal)
        self.assertEqual(self.client.get(self.url("lesson_plan_review", self.plan.pk)).status_code, 200)
        self.assertEqual(self.client.get(self.url("admin_account_edit", self.ict.pk)).status_code, 200)
        self.assertContains(self.client.get(self.url("dashboard")), "Principal Dashboard")
        self.assertContains(self.client.get(self.url("dashboard")), self.url("lesson_plans"))

    def test_ict_otp_recovery_and_role_login_still_work(self):
        self.client.logout()
        self.client.post(self.url("forgot_password"), {"email": self.ict.email})
        self.assertEqual(len(mail.outbox), 1)
        code = re.search(r"(?<!\d)\d{6}(?!\d)", mail.outbox[0].body).group(0)
        self.client.post(self.url("password_reset_verify"), {"code": code})
        data = {"new_password1": "RecoveredSchoolAccess!2026", "new_password2": "RecoveredSchoolAccess!2026"}
        self.assertRedirects(self.client.post(self.url("password_reset_create"), data), self.url("password_reset_complete"))
        self.assertRedirects(self.client.post(self.url("login"), {"username": self.ict.username, "password": data["new_password1"]}), self.url("dashboard"))

    def test_ict_write_controls_still_require_csrf(self):
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.ict)
        for url in [self.url("admin_account_create"), self.url("school_setup_add", "subjects"), self.url("admin_account_edit", self.teacher.pk)]:
            self.assertEqual(protected.post(url, {}).status_code, 403)

    def test_protected_principal_cannot_be_relabelled_as_ict_while_retaining_superuser_access(self):
        protected = get_user_model().objects.create_superuser(username="protected_second_principal", role="ADMIN", email="second@example.test")
        self.client.force_login(self.principal)
        response = self.client.post(self.url("admin_account_edit", protected.pk), self.edit_data(protected, role="ICT"))
        self.assertIn("role", response.context["form"].errors)
        protected.refresh_from_db()
        self.assertEqual(protected.role, "ADMIN")
        self.assertTrue(protected.is_superuser)
