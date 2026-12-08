from datetime import date
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..material_forms import available_material_sections
from ..material_views import visible_materials
from ..models import (
    ClassSection, GradeLevel, GradingPeriod, LearningMaterial, LearningRequirement,
    RequirementRecord, SchoolYear, Student, Subject, TeachingAssignment,
)
from ..school_admin_views import RESOURCES
from ..views import visible_students


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class SchoolAdministrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_user(username="setup_admin", role="ADMIN")
        cls.teacher = User.objects.create_user(username="setup_teacher", role="TEACHER")
        cls.other = User.objects.create_user(username="setup_other", role="TEACHER")
        cls.guidance = User.objects.create_user(username="setup_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True, start_date=date(2026, 6, 1), end_date=date(2027, 4, 30))
        cls.grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", school_year=cls.year, grade_level=cls.grade, adviser=cls.other)
        cls.subject = Subject.objects.create(code="MATH", name="Mathematics")
        cls.subject.grade_levels.add(cls.grade)
        cls.student = Student.objects.create(lrn="987654321001", first_name="Sample", last_name="Student", section=cls.section)

    def setUp(self):
        self.client.force_login(self.admin)

    def add_url(self, resource):
        return reverse("academic:school_setup_add", args=[resource])

    def edit_url(self, resource, obj):
        return reverse("academic:school_setup_edit", args=[resource, obj.pk])

    def post_edit(self,resource,obj,data):
        url=self.edit_url(resource,obj)
        token=self.client.get(url).context['form']['edit_version'].value()
        return self.client.post(url,{**data,'edit_version':token})

    def test_admin_dashboard_and_reports_use_actual_records(self):
        response = self.client.get(reverse("academic:dashboard"))
        self.assertTemplateUsed(response, "eduguard/admin_overview.html")
        stats = dict(response.context["statistics"])
        self.assertEqual(stats["Registered students"], 1)
        self.assertEqual(stats["Learning requirements"], 0)
        self.assertNotContains(response, "94.6%")
        self.assertNotContains(response, "1,248")
        self.assertContains(response, "Advanced Administration")
        self.assertNotContains(response, 'href="' + reverse("academic:school_setup", args=["school-years"]) + '"')
        self.assertTemplateUsed(self.client.get(reverse("academic:reports")), "eduguard/admin_reports.html")

    def test_all_setup_list_and_add_pages_render_inside_eduguard(self):
        for resource in RESOURCES:
            with self.subTest(resource=resource):
                self.assertEqual(self.client.get(reverse("academic:school_setup", args=[resource])).status_code, 200)
                self.assertEqual(self.client.get(self.add_url(resource)).status_code, 200)

    def test_teacher_guidance_and_unknown_roles_cannot_access_admin_endpoints(self):
        urls = [reverse("academic:administration"), reverse("academic:admin_accounts"),
                reverse("academic:admin_reports"), reverse("academic:admin_export", args=["summary"]),
                reverse("academic:school_setup", args=["subjects"]), self.add_url("subjects"),
                self.edit_url("subjects", self.subject), reverse("academic:activate_school_year", args=[self.year.pk])]
        for user in (self.teacher, self.guidance):
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.assertEqual(Subject.objects.count(), 1)

    def test_anonymous_users_are_redirected_to_login(self):
        self.client.logout()
        for url in [reverse("academic:administration"), self.add_url("subjects"), reverse("academic:admin_export", args=["students"])]:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_create_and_edit_subject_generates_private_key_and_writes_audit(self):
        response = self.client.post(self.add_url("subjects"), {"code": " eng ", "name": "English", "is_active": "on", "grade_levels": [self.grade.pk]})
        self.assertRedirects(response, reverse("academic:school_setup", args=["subjects"]))
        subject = Subject.objects.get(name="English")
        original_code = subject.code
        self.assertTrue(original_code.startswith("SUB-"))
        self.assertTrue(LogEntry.objects.filter(user=self.admin, object_id=str(subject.pk), action_flag=1).exists())
        self.post_edit("subjects", subject, {"code": "CHANGED", "name": "English updated", "grade_levels": [self.grade.pk]})
        subject.refresh_from_db()
        self.assertEqual(subject.name, "English updated")
        self.assertEqual(subject.code, original_code)
        self.assertFalse(subject.is_active)
        self.assertTrue(LogEntry.objects.filter(user=self.admin, object_id=str(subject.pk), action_flag=2).exists())

    def test_subject_form_does_not_offer_or_accept_a_user_supplied_code(self):
        response = self.client.get(self.add_url("subjects"))
        self.assertNotIn("code", response.context["form"].fields)
        self.assertNotContains(response, 'name="code"')

    def test_create_year_does_not_silently_switch_active_year(self):
        self.client.post(self.add_url("school-years"), {"name": "2027-2028", "is_active": "on"})
        year = SchoolYear.objects.get(name="2027-2028")
        self.assertFalse(year.is_active)
        self.assertTrue(SchoolYear.objects.get(pk=self.year.pk).is_active)

    def test_activate_switches_exactly_one_year_and_preserves_records(self):
        year = SchoolYear.objects.create(name="2027-2028")
        url = reverse("academic:activate_school_year", args=[year.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertRedirects(self.client.post(url), reverse("academic:school_setup", args=["school-years"]))
        self.assertEqual(list(SchoolYear.objects.filter(is_active=True).values_list("pk", flat=True)), [year.pk])
        self.assertTrue(Student.objects.filter(pk=self.student.pk).exists())

    def test_school_year_dates_are_validated(self):
        response = self.client.post(self.add_url("school-years"), {"name": "Invalid year", "start_date": "2027-01-01", "end_date": "2026-01-01"})
        self.assertIn("end_date", response.context["form"].errors)

    def test_legacy_multiple_active_years_can_be_resolved_by_activation(self):
        other_year = SchoolYear.objects.create(name="2027-2028", is_active=True)
        response = self.post_edit("school-years", self.year, {"name": self.year.name})
        self.assertTrue(response.context["form"].non_field_errors())
        self.client.post(reverse("academic:activate_school_year", args=[other_year.pk]))
        self.assertEqual(SchoolYear.objects.filter(is_active=True).count(), 1)

    def test_create_grade_section_and_student(self):
        self.assertEqual(self.client.post(self.add_url("grade-levels"), {"name": "Grade 8", "level_order": 8, "department": "JHS"}).status_code, 302)
        response = self.client.post(self.add_url("sections"), {"name": "Two", "grade_level": self.grade.pk, "school_year": self.year.pk, "adviser": self.teacher.pk})
        self.assertEqual(response.status_code, 302)
        section = ClassSection.objects.get(name="Two")
        response = self.client.post(self.add_url("students"), {"lrn": "987654321002", "first_name": "New", "last_name": "Student", "section": section.pk, "status": "ACTIVE"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Student.objects.get(lrn="987654321002").section, section)

    def test_student_lrn_and_birth_date_validation(self):
        response = self.client.post(self.add_url("students"), {"lrn": "123", "first_name": "Test", "last_name": "Student", "status": "ACTIVE", "birth_date": "2999-01-01"})
        self.assertIn("lrn", response.context["form"].errors)
        self.assertIn("birth_date", response.context["form"].errors)

    def test_guidance_cannot_be_assigned_as_a_new_adviser_or_teacher(self):
        response = self.client.post(self.add_url("sections"), {"name": "Two", "grade_level": self.grade.pk, "school_year": self.year.pk, "adviser": self.guidance.pk})
        self.assertIn("adviser", response.context["form"].errors)
        response = self.client.post(self.add_url("teaching-assignments"), {"teacher": self.guidance.pk, "subject": self.subject.pk, "section": self.section.pk, "is_active": "on"})
        self.assertIn("teacher", response.context["form"].errors)

    def test_teaching_assignment_grants_section_access_without_adviser_change(self):
        self.assertNotIn(self.section, available_material_sections(self.teacher))
        response = self.client.post(self.add_url("teaching-assignments"), {
            "teacher": self.teacher.pk, "subject": self.subject.pk, "section": self.section.pk, "is_active": "on",
        })
        self.assertEqual(response.status_code, 302)
        self.assertIn(self.section, available_material_sections(self.teacher))
        _, students = visible_students(self.teacher)
        self.assertIn(self.student, students)
        self.section.refresh_from_db()
        self.assertEqual(self.section.adviser, self.other)

    def test_multiple_assignments_do_not_duplicate_accessible_records(self):
        TeachingAssignment.objects.create(teacher=self.teacher, subject=self.subject, section=self.section)
        other_subject = Subject.objects.create(code="ENG", name="English")
        TeachingAssignment.objects.create(teacher=self.teacher, subject=other_subject, section=self.section)
        self.assertEqual(available_material_sections(self.teacher).count(), 1)
        self.assertEqual(visible_students(self.teacher)[1].count(), 1)

    def test_deactivation_of_assignment_subject_or_year_revokes_access(self):
        assignment = TeachingAssignment.objects.create(teacher=self.teacher, subject=self.subject, section=self.section)
        for obj, field in [(assignment, "is_active"), (self.subject, "is_active"), (self.year, "is_active")]:
            setattr(obj, field, False)
            obj.save()
            self.assertNotIn(self.section, available_material_sections(self.teacher))
            setattr(obj, field, True)
            obj.save()
        self.assertIn(self.section, available_material_sections(self.teacher))

    def test_existing_assignment_to_inactive_teacher_can_be_deactivated(self):
        assignment = TeachingAssignment.objects.create(teacher=self.teacher, subject=self.subject, section=self.section)
        self.teacher.is_active = False
        self.teacher.save()
        response = self.post_edit("teaching-assignments", assignment, {
            "teacher": self.teacher.pk, "subject": self.subject.pk, "section": self.section.pk,
        })
        self.assertEqual(response.status_code, 302)
        assignment.refresh_from_db()
        self.assertFalse(assignment.is_active)

    def test_assigned_subject_teacher_can_upload_and_monitor_class_requirements(self):
        TeachingAssignment.objects.create(teacher=self.teacher, subject=self.subject, section=self.section)
        requirement = LearningRequirement.objects.create(title="Class requirement", subject="Mathematics", due_date=date(2026, 12, 1), section=self.section, created_by=self.other)
        RequirementRecord.objects.create(requirement=requirement, student=self.student)
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("academic:requirement_detail", args=[requirement.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "Update status")
        for url in ("material_upload", "lesson_plan_upload", "requirement_create"):
            self.assertIn(self.section, self.client.get(reverse(f"academic:{url}")).context["form"].fields["section"].queryset)

    def test_subject_teacher_material_visibility_remains_scoped_to_classes(self):
        TeachingAssignment.objects.create(teacher=self.teacher, subject=self.subject, section=self.section)
        material = LearningMaterial.objects.create(title="Class file", section=self.section, uploaded_by=self.other, file="learning_materials/not-opened.pdf", original_filename="test.pdf", file_size=1)
        self.assertIn(material, visible_materials(self.teacher))
        self.assertNotIn(material, visible_materials(self.guidance))

    def test_grading_period_dates_order_and_duplicates(self):
        data = {"name": "Period 1", "school_year": self.year.pk, "order": 1, "start_date": "2026-06-01", "end_date": "2026-08-01"}
        self.assertEqual(self.client.post(self.add_url("grading-periods"), data).status_code, 302)
        response = self.client.post(self.add_url("grading-periods"), {**data, "name": "Period 2"})
        self.assertTrue(response.context["form"].errors)
        response = self.client.post(self.add_url("grading-periods"), {**data, "name": "Period 3", "order": 0, "start_date": "2025-01-01"})
        self.assertIn("order", response.context["form"].errors)
        self.assertIn("start_date", response.context["form"].errors)
        self.assertEqual(GradingPeriod.objects.count(), 1)

    def test_school_year_edit_cannot_exclude_existing_period_dates(self):
        GradingPeriod.objects.create(name="Period 1", school_year=self.year, order=1, start_date=date(2026, 6, 1), end_date=date(2026, 8, 1))
        response = self.post_edit("school-years", self.year, {"name": self.year.name, "start_date": "2026-09-01", "end_date": "2027-04-30"})
        self.assertTrue(response.context["form"].non_field_errors())

    def test_unknown_resources_are_404_and_exports_are_safe(self):
        self.assertEqual(self.client.get(self.add_url("accounts_user")).status_code, 404)
        self.subject.name = "=HYPERLINK(bad)"
        self.subject.save()
        response = self.client.get(reverse("academic:admin_export", args=["subjects"]))
        self.assertContains(response, "'=HYPERLINK(bad)")
        self.assertIn("no-store", response["Cache-Control"])
        for resource in ["summary", *RESOURCES]:
            self.assertEqual(self.client.get(reverse("academic:admin_export", args=[resource])).status_code, 200)

    def test_accounts_page_does_not_expose_password_hashes_or_grant_staff(self):
        response = self.client.get(reverse("academic:admin_accounts"))
        self.assertContains(response, "setup_teacher")
        self.assertNotContains(response, self.admin.password)
        self.admin.refresh_from_db()
        self.assertFalse(self.admin.is_staff)

    def test_csrf_required_for_all_admin_writes(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        for url in [self.add_url("subjects"), self.edit_url("subjects", self.subject), reverse("academic:activate_school_year", args=[self.year.pk])]:
            self.assertEqual(client.post(url, {}).status_code, 403)

    def test_search_and_pagination(self):
        for index in range(31):
            Subject.objects.create(code=f"SUB{index:02}", name=f"Subject {index}")
        url = reverse("academic:school_setup", args=["subjects"])
        self.assertEqual(self.client.get(url, {"page": 2}).context["record_page"].paginator.count, 32)
        self.assertEqual(len(self.client.get(url, {"page": 2}).context["rows"]), 2)
        self.assertEqual(self.client.get(url, {"q": "Mathematics"}).context["record_page"].paginator.count, 1)

    def test_section_cannot_move_linked_records_to_another_year_or_grade(self):
        new_year = SchoolYear.objects.create(name="2027-2028")
        new_grade = GradeLevel.objects.create(name="Grade 8", level_order=8, department="JHS")
        data = {"name": self.section.name, "grade_level": new_grade.pk,
                "school_year": new_year.pk, "adviser": self.other.pk}
        response = self.post_edit("sections", self.section, data)
        self.assertIn("grade_level", response.context["form"].errors)
        self.assertIn("school_year", response.context["form"].errors)
        self.section.refresh_from_db()
        self.assertEqual(self.section.school_year_id, self.year.pk)
        self.assertEqual(self.section.grade_level_id, self.grade.pk)

    def test_empty_section_can_be_corrected_and_linked_section_can_change_adviser(self):
        new_year = SchoolYear.objects.create(name="2027-2028")
        empty = ClassSection.objects.create(name="Empty", grade_level=self.grade, school_year=self.year)
        response = self.post_edit("sections", empty, {
            "name": "Corrected", "grade_level": self.grade.pk, "school_year": new_year.pk, "adviser": self.teacher.pk,
        })
        self.assertEqual(response.status_code, 302)
        response = self.post_edit("sections", self.section, {
            "name": self.section.name, "grade_level": self.grade.pk, "school_year": self.year.pk, "adviser": self.teacher.pk,
        })
        self.assertEqual(response.status_code, 302)
        self.section.refresh_from_db()
        self.assertEqual(self.section.adviser_id, self.teacher.pk)

    def test_concurrent_duplicate_save_shows_form_error_instead_of_server_error(self):
        with patch("apps.academic.school_admin_forms.SubjectForm.save", side_effect=IntegrityError("duplicate key")):
            response = self.client.post(self.add_url("subjects"), {"code": "SCI", "name": "Science", "is_active": "on", "grade_levels": [self.grade.pk]})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].non_field_errors())
        self.assertFalse(Subject.objects.filter(code="SCI").exists())
