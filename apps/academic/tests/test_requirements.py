from datetime import date
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..models import (
    ClassSection, GradeLevel, LearningRequirement, RequirementRecord,
    RequirementStatusChange, SchoolYear, Student,
)
from ..form_versions import model_version


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class RequirementMonitoringTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.teacher = User.objects.create_user(username="req_teacher", role="TEACHER")
        cls.other = User.objects.create_user(username="other_req_teacher", role="TEACHER")
        cls.admin = User.objects.create_user(username="req_admin", role="ADMIN")
        cls.guidance = User.objects.create_user(username="req_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", school_year=cls.year, grade_level=grade, adviser=cls.teacher)
        cls.other_section = ClassSection.objects.create(name="Two", school_year=cls.year, grade_level=grade, adviser=cls.other)
        cls.student = Student.objects.create(lrn="123456789001", first_name="Assigned", last_name="Student", section=cls.section)
        cls.second = Student.objects.create(lrn="123456789002", first_name="Second", last_name="Student", section=cls.section)
        cls.inactive = Student.objects.create(lrn="123456789003", first_name="Inactive", last_name="Student", section=cls.section, status="INACTIVE")
        cls.outsider = Student.objects.create(lrn="123456789004", first_name="Other", last_name="Student", section=cls.other_section)

    def setUp(self):
        self.client.force_login(self.teacher)
        self.list_url = reverse("academic:requirements")
        self.create_url = reverse("academic:requirement_create")

    def create(self, **overrides):
        data = {"title": "Reading reflection", "subject": "English", "section": self.section.pk,
                "description": "Read and reflect", "due_date": "2020-01-01", "created_by": self.admin.pk}
        data.update(overrides)
        return self.client.post(self.create_url, data)

    def make_requirement(self, **overrides):
        data = {"title": "Saved requirement", "subject": "English", "section": self.section,
                "created_by": self.teacher, "due_date": date(2020, 1, 1)}
        data.update(overrides)
        requirement = LearningRequirement.objects.create(**data)
        student = self.outsider if requirement.section_id == self.other_section.pk else self.student
        RequirementRecord.objects.create(requirement=requirement, student=student)
        return requirement

    def detail_url(self, requirement):
        return reverse("academic:requirement_detail", args=[requirement.pk])

    def status_url(self, record):
        return reverse("academic:requirement_status", args=[record.requirement_id, record.pk])

    def status_data(self, record, **data):
        record.refresh_from_db()
        return {"edit_version": model_version(record), **data}

    def test_creation_snapshots_active_students_as_pending_even_after_due_date(self):
        response = self.create()
        requirement = LearningRequirement.objects.get()
        self.assertRedirects(response, self.detail_url(requirement))
        self.assertEqual(requirement.created_by, self.teacher)
        self.assertEqual(set(requirement.records.values_list("student_id", flat=True)), {self.student.pk, self.second.pk})
        self.assertEqual(set(requirement.records.values_list("status", flat=True)), {"PENDING"})
        self.assertEqual(RequirementStatusChange.objects.count(), 0)
        self.assertNotContains(self.client.get(self.create_url), 'type="file"')

    def test_forged_section_and_empty_section_are_rejected(self):
        self.assertIn("section", self.create(section=self.other_section.pk).context["form"].errors)
        Student.objects.filter(section=self.section).update(status="INACTIVE")
        self.assertIn("section", self.create().context["form"].errors)
        self.assertEqual(LearningRequirement.objects.count(), 0)

    def test_required_fields_are_validated(self):
        response = self.create(title="", subject="", due_date="invalid")
        self.assertEqual(set(response.context["form"].errors), {"title", "subject", "due_date"})
        self.assertEqual(LearningRequirement.objects.count(), 0)

    def test_other_class_is_hidden_from_all_read_and_write_routes(self):
        requirement = self.make_requirement(section=self.other_section, created_by=self.other, title="Other class private")
        record = requirement.records.get()
        self.assertNotContains(self.client.get(self.list_url), "Other class private")
        urls = [self.detail_url(requirement), self.status_url(record),
                reverse("academic:requirement_edit", args=[requirement.pk]),
                reverse("academic:requirement_export", args=[requirement.pk]),
                reverse("academic:requirement_history", args=[requirement.pk, record.pk])]
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 404)
        self.assertEqual(self.client.post(self.status_url(record), {"status": "SUBMITTED"}).status_code, 404)

    def test_teacher_can_view_but_not_edit_another_authors_requirement_in_own_class(self):
        requirement = self.make_requirement(created_by=self.admin)
        record = requirement.records.get()
        response = self.client.get(self.detail_url(requirement))
        self.assertContains(response, "Read-only access")
        self.assertNotContains(response, "Update status")
        self.assertEqual(self.client.post(self.status_url(record), {"status": "SUBMITTED"}).status_code, 404)

    def test_guidance_has_read_only_list_roster_history_and_export(self):
        requirement = self.make_requirement()
        record = requirement.records.get()
        self.client.force_login(self.guidance)
        for url in [self.list_url, self.detail_url(requirement),
                    reverse("academic:requirement_history", args=[requirement.pk, record.pk]),
                    reverse("academic:requirement_export", args=[requirement.pk])]:
            self.assertEqual(self.client.get(url).status_code, 200)
        response = self.client.get(self.list_url)
        self.assertContains(response, "Guidance access is read-only")
        self.assertContains(response, 'href="/requirements/"')
        self.assertNotContains(response, "New requirement")
        for url in [self.create_url, self.status_url(record), reverse("academic:requirement_edit", args=[requirement.pk])]:
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url, {"status": "SUBMITTED"}).status_code, 403)
        record.refresh_from_db()
        self.assertEqual(record.status, "PENDING")

    def test_status_change_saves_authoritative_actor_and_history(self):
        requirement = self.make_requirement()
        record = requirement.records.get()
        response = self.client.post(self.status_url(record), {
            "edit_version": model_version(record),
            "status": "SUBMITTED", "notes": "Checked paper copy", "updated_by": self.admin.pk,
        })
        self.assertRedirects(response, self.detail_url(requirement))
        record.refresh_from_db()
        self.assertEqual(record.updated_by, self.teacher)
        self.assertEqual(record.status, "SUBMITTED")
        change = record.history.get()
        self.assertEqual((change.previous_status, change.status, change.changed_by), ("PENDING", "SUBMITTED", self.teacher))
        response = self.client.get(reverse("academic:requirement_history", args=[requirement.pk, record.pk]))
        self.assertContains(response, "Checked paper copy")
        self.assertContains(response, "req_teacher")

    def test_duplicate_save_does_not_duplicate_history_but_note_change_does(self):
        record = self.make_requirement().records.get()
        for _ in range(2):
            self.client.post(self.status_url(record), self.status_data(record, status="MISSING", notes="Not received"))
        self.assertEqual(record.history.count(), 1)
        self.client.post(self.status_url(record), self.status_data(record, status="MISSING", notes="Parent contacted"))
        self.assertEqual(record.history.count(), 2)

    def test_invalid_status_or_notes_do_not_change_database(self):
        record = self.make_requirement().records.get()
        for data in [{"status": "APPROVED"}, {"status": "SUBMITTED", "notes": "x" * 1001}]:
            self.assertTrue(self.client.post(self.status_url(record), data).context["form"].errors)
        record.refresh_from_db()
        self.assertEqual(record.status, "PENDING")
        self.assertEqual(record.history.count(), 0)

    def test_record_cannot_be_updated_through_another_requirement(self):
        first = self.make_requirement()
        second = self.make_requirement()
        wrong_url = reverse("academic:requirement_status", args=[first.pk, second.records.get().pk])
        self.assertEqual(self.client.post(wrong_url, {"status": "SUBMITTED"}).status_code, 404)

    def test_edit_cannot_move_roster_or_change_author(self):
        requirement = self.make_requirement()
        response = self.client.post(reverse("academic:requirement_edit", args=[requirement.pk]), {
            "edit_version": model_version(requirement),
            "title": "Updated requirement", "subject": "Science", "description": "Updated",
            "due_date": "2026-12-01", "section": self.other_section.pk, "created_by": self.admin.pk,
        })
        self.assertRedirects(response, self.detail_url(requirement))
        requirement.refresh_from_db()
        self.assertEqual(requirement.title, "Updated requirement")
        self.assertEqual(requirement.section, self.section)
        self.assertEqual(requirement.created_by, self.teacher)

    def test_roster_snapshot_survives_student_class_transfer(self):
        requirement = self.make_requirement()
        self.student.section = self.other_section
        self.student.save()
        self.assertEqual(requirement.records.get().student, self.student)
        response = self.client.get(self.detail_url(requirement))
        self.assertContains(response, self.student.lrn)

    def test_search_missing_filter_and_counts_include_full_roster(self):
        requirement = self.make_requirement(title="Find me")
        record = requirement.records.get()
        record.status = "MISSING"
        record.save()
        RequirementRecord.objects.create(requirement=requirement, student=self.second, status="SUBMITTED")
        response = self.client.get(self.list_url, {"q": "Find", "missing": "1"})
        result = response.context["requirement_page"][0]
        self.assertEqual((result.total_count, result.missing_count, result.submitted_count), (2, 1, 1))
        response = self.client.get(self.detail_url(requirement), {"status": "MISSING"})
        self.assertEqual(len(response.context["record_page"]), 1)
        self.assertEqual(response.context["total_count"], 2)

    def test_csv_uses_actual_records_and_neutralizes_formulas(self):
        requirement = self.make_requirement(title="=HYPERLINK(bad)")
        record = requirement.records.get()
        record.notes = "+danger"
        record.save()
        response = self.client.get(reverse("academic:requirement_export", args=[requirement.pk]))
        text = response.content.decode("utf-8-sig")
        self.assertIn("'=HYPERLINK(bad)", text)
        self.assertIn("'+danger", text)
        self.assertIn(self.student.lrn, text)
        self.assertIn("Pending", text)
        self.assertIn("no-store", response["Cache-Control"])

    def test_admin_can_manage_requirements_in_any_section(self):
        requirement = self.make_requirement(section=self.other_section, created_by=self.other)
        record = requirement.records.get()
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse("academic:requirement_edit", args=[requirement.pk])).status_code, 200)
        self.assertRedirects(self.client.post(self.status_url(record), self.status_data(record, status="SUBMITTED")), self.detail_url(requirement))
        record.refresh_from_db()
        self.assertEqual(record.updated_by, self.admin)

    def test_inactive_year_and_adviser_reassignment_revoke_teacher_access(self):
        requirement = self.make_requirement()
        self.year.is_active = False
        self.year.save()
        self.assertEqual(self.client.get(self.detail_url(requirement)).status_code, 404)
        self.assertIn("section", self.create().context["form"].errors)
        self.year.is_active = True
        self.year.save()
        self.section.adviser = self.other
        self.section.save()
        self.assertEqual(self.client.get(self.detail_url(requirement)).status_code, 404)

    def test_csrf_and_read_endpoint_method_restrictions(self):
        requirement = self.make_requirement()
        record = requirement.records.get()
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.teacher)
        self.assertEqual(client.post(self.create_url, {}).status_code, 403)
        self.assertEqual(client.post(self.status_url(record), {"status": "SUBMITTED"}).status_code, 403)
        for url in [self.list_url, self.detail_url(requirement),
                    reverse("academic:requirement_history", args=[requirement.pk, record.pk]),
                    reverse("academic:requirement_export", args=[requirement.pk])]:
            self.assertEqual(self.client.post(url).status_code, 405)

    def test_anonymous_users_cannot_access_requirement_routes(self):
        requirement = self.make_requirement()
        record = requirement.records.get()
        self.client.logout()
        for url in [self.list_url, self.create_url, self.detail_url(requirement), self.status_url(record),
                    reverse("academic:requirement_export", args=[requirement.pk])]:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_requirement_and_roster_creation_are_atomic(self):
        with patch.object(RequirementRecord.objects, "bulk_create", side_effect=IntegrityError("simulated failure")):
            with self.assertRaises(IntegrityError):
                self.create()
        self.assertEqual(LearningRequirement.objects.count(), 0)
        self.assertEqual(RequirementRecord.objects.count(), 0)

    def test_roster_unique_student_constraint(self):
        requirement = self.make_requirement()
        with self.assertRaises(IntegrityError), transaction.atomic():
            RequirementRecord.objects.create(requirement=requirement, student=self.student)

    def test_dashboard_requirement_counts_are_database_backed(self):
        requirement = self.make_requirement()
        record = requirement.records.get()
        record.status = "MISSING"
        record.save()
        response = self.client.get(reverse("academic:dashboard"))
        metric = next(m for m in response.context["dashboard_metrics"] if m["label"] == "Learning Requirements")
        self.assertEqual(metric["value"], "1")
        self.client.force_login(self.guidance)
        response = self.client.get(reverse("academic:dashboard"))
        metric = next(m for m in response.context["dashboard_metrics"] if m["label"] == "Missing Requirement Records")
        self.assertEqual(metric["value"], "1")

    def test_requirement_list_pagination_is_stable(self):
        for index in range(21):
            self.make_requirement(title=f"Requirement {index}")
        first = self.client.get(self.list_url).context["requirement_page"]
        second = self.client.get(self.list_url, {"page": 2}).context["requirement_page"]
        self.assertEqual(len(first), 20)
        self.assertEqual(len(second), 1)
        self.assertFalse(set(item.pk for item in first) & set(item.pk for item in second))
