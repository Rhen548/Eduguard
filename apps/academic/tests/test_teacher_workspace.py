import csv
from datetime import timedelta
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..lesson_forms import LessonPlanForm
from ..models import (ClassSection, GradeLevel, LearningMaterial, LearningRequirement, LessonPlan, LessonPlanSchedule,
                     LessonPlanScheduleAssignment, RequirementRecord, SchoolYear, Student, Subject, TeachingAssignment)


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class TeacherWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.teacher = users.objects.create_user(username="workspace_teacher", role="TEACHER", first_name="Renato", last_name="Tamayo")
        cls.other = users.objects.create_user(username="workspace_other", role="TEACHER")
        cls.principal = users.objects.create_user(username="workspace_principal", role="ADMIN")
        cls.ict = users.objects.create_user(username="workspace_ict", role="ICT")
        cls.guidance = users.objects.create_user(username="workspace_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        cls.old_year = SchoolYear.objects.create(name="2025-2026")
        grade = GradeLevel.objects.create(name="Grade 10", level_order=10, department="JHS")
        cls.section = ClassSection.objects.create(name="Aguinaldo", grade_level=grade, school_year=cls.year, adviser=cls.teacher)
        cls.taught = ClassSection.objects.create(name="Rizal", grade_level=grade, school_year=cls.year, adviser=cls.other)
        cls.private = ClassSection.objects.create(name="Private class", grade_level=grade, school_year=cls.year, adviser=cls.other)
        cls.old_section = ClassSection.objects.create(name="Archived class", grade_level=grade, school_year=cls.old_year, adviser=cls.teacher)
        for code in ["DEV", "MATH"]:
            subject = Subject.objects.create(code=code, name=code)
            TeachingAssignment.objects.create(teacher=cls.teacher, section=cls.taught, subject=subject)
        TeachingAssignment.objects.create(teacher=cls.other, section=cls.section, subject=Subject.objects.get(code="DEV"))
        for index, (section, status) in enumerate([(cls.section, "ACTIVE"), (cls.section, "ACTIVE"), (cls.section, "INACTIVE"),
                                                 (cls.taught, "ACTIVE"), (cls.private, "ACTIVE"), (cls.old_section, "ACTIVE")]):
            Student.objects.create(lrn=f"{index + 1:012d}", first_name="Student", last_name=str(index), section=section, status=status)
        for section in [cls.section, cls.taught, cls.private, cls.old_section]:
            LearningRequirement.objects.create(title="Requirement " + section.name, subject="DEV", section=section,
                                               created_by=cls.teacher, due_date=timezone.localdate() + timedelta(days=7))

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media = Path(media.name)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.client.force_login(self.teacher)

    def url(self, name, *args):
        return reverse("academic:" + name, args=args)

    def assignment(self, title="Week 2 schedule", days=2, section=None, teacher=None, **schedule_fields):
        schedule = LessonPlanSchedule.objects.create(title=title, subject="Application Development", coverage="Week 2",
                                                     section=section or self.section, deadline=timezone.now() + timedelta(days=days),
                                                     created_by=self.principal, **schedule_fields)
        return LessonPlanScheduleAssignment.objects.create(schedule=schedule, teacher=teacher or self.teacher)

    def make_plan(self, title="My lesson", section=None, teacher=None, **fields):
        return LessonPlan.objects.create(title=title, subject="Application Development", section=section or self.section,
                                         submitted_by=teacher or self.teacher, file="lesson_plans/metadata-only.pdf",
                                         original_filename="lesson.pdf", file_size=20, **fields)

    def upload_data(self, assignment=None):
        data = {"title": "Week 2 - Application Development Lesson Plan", "subject": "Application Development",
                "section": self.section.pk, "coverage": "Week 2",
                "file": SimpleUploadedFile("week-2.pdf", b"%PDF-1.4\nOriginal lesson plan")}
        if assignment:
            data.update(schedule_assignment=assignment.pk, schedule_version=assignment.schedule.version)
        return data

    def test_dashboard_shows_real_assigned_counts_and_no_fictional_charts(self):
        self.make_plan(status="APPROVED")
        self.make_plan(title="Archived own lesson", section=self.old_section, status="NEEDS_REVISION")
        self.make_plan(title="Other teacher secret", teacher=self.other, status="NEEDS_REVISION", review_comments="Private feedback")
        response = self.client.get(self.url("dashboard"))
        self.assertTemplateUsed(response, "eduguard/teacher_dashboard.html")
        metrics = {item["label"]: item["value"] for item in response.context["dashboard_metrics"]}
        self.assertEqual(metrics, {"Active Assigned Students": "3", "Learning Requirements": "2", "Submitted Lesson Plans": "2", "Needs Revision": "1"})
        self.assertEqual(response.context["class_count"], 2)
        self.assertEqual({row.pk: row.active_student_count for row in response.context["teaching_sections"]}, {self.section.pk: 2, self.taught.pk: 1})
        for text in ["94.6%", "85.3", "Sample Student Profiles", "Private feedback", "Other teacher secret", "Private class"]:
            self.assertNotContains(response, text)

    def test_schedule_counts_are_own_current_required_and_not_cancelled(self):
        self.assignment(title="Pending own")
        self.assignment(title="Missing own", days=-2)
        on_time = self.assignment(title="On-time own")
        late = self.assignment(title="Late own", days=-2)
        self.make_plan(title="On time plan", schedule_assignment=on_time)
        self.make_plan(title="Late plan", schedule_assignment=late)
        self.assignment(title="Cancelled private schedule", days=-2, is_cancelled=True)
        removed = self.assignment(title="Removed schedule", days=-2)
        removed.is_required = False
        removed.save(update_fields=["is_required"])
        self.assignment(title="Other teacher schedule", teacher=self.other)
        self.assignment(title="Old year schedule", section=self.old_section)
        response = self.client.get(self.url("dashboard"))
        self.assertEqual(dict(response.context["timing_counts"]), {"Pending": 1, "Missing": 1, "On Time": 1, "Late": 1})
        self.assertEqual([row["timing"] for row in response.context["due_rows"]], ["Missing", "Pending"])
        for title in ["Cancelled private schedule", "Removed schedule", "Other teacher schedule", "Old year schedule"]:
            self.assertNotContains(response, title)

    def test_current_schedule_remains_visible_if_class_access_changes_but_submit_is_closed(self):
        assignment = self.assignment(title="Transferred class deadline", section=self.taught)
        TeachingAssignment.objects.filter(teacher=self.teacher, section=self.taught).update(is_active=False)
        response = self.client.get(self.url("dashboard"))
        self.assertEqual(dict(response.context["timing_counts"])["Pending"], 1)
        self.assertFalse(response.context["due_rows"][0]["can_submit"])
        self.assertContains(response, "Transferred class deadline")
        self.assertNotContains(response, '?assignment=' + str(assignment.pk))

    def test_dashboard_retains_own_feedback_but_closes_archived_or_cancelled_revisions(self):
        self.make_plan(title="Current revision", status="NEEDS_REVISION", review_comments="Add clear objectives.")
        self.make_plan(title="Archived revision", section=self.old_section, status="NEEDS_REVISION", review_comments="Archived own feedback.")
        cancelled = self.assignment(is_cancelled=True)
        self.make_plan(title="Cancelled revision", status="NEEDS_REVISION", schedule_assignment=cancelled)
        response = self.client.get(self.url("dashboard"))
        rows = {row["plan"].title: row["can_revise"] for row in response.context["revision_rows"]}
        self.assertEqual(rows, {"Current revision": True, "Archived revision": False, "Cancelled revision": False})
        self.assertContains(response, "Add clear objectives.")

    def test_no_active_year_or_classes_shows_empty_states_without_sample_fallback(self):
        self.make_plan(title="Retained author history")
        SchoolYear.objects.update(is_active=False)
        response = self.client.get(self.url("dashboard"))
        self.assertContains(response, "No active school year")
        self.assertContains(response, "Retained author history")
        self.assertEqual(dict(response.context["timing_counts"]), {"Pending": 0, "On Time": 0, "Late": 0, "Missing": 0})
        self.assertEqual(response.context["class_count"], 0)
        self.assertEqual(response.context["dashboard_metrics"][0]["value"], "0")

    def test_recent_upload_order_uses_original_date_for_imported_records(self):
        old = self.make_plan(title="Older upload", last_submitted_at=timezone.now() - timedelta(days=1))
        imported = self.make_plan(title="Newest imported record")
        LessonPlan.objects.filter(pk=old.pk).update(submitted_at=timezone.now() - timedelta(days=2))
        response = self.client.get(self.url("dashboard"))
        self.assertEqual(response.context["recent_plans"][0].pk, imported.pk)

    def test_stale_or_other_teacher_schedule_link_does_not_become_unscheduled_upload(self):
        other = self.assignment(teacher=self.other)
        cancelled = self.assignment(is_cancelled=True)
        removed = self.assignment()
        removed.is_required = False
        removed.save(update_fields=["is_required"])
        for value in [other.pk, cancelled.pk, removed.pk, "not-an-id", "9999999999999999999", ""]:
            self.assertEqual(self.client.get(self.url("lesson_plan_upload"), {"assignment": value}).status_code, 404)
        self.assertEqual(self.client.get(self.url("lesson_plan_upload")).status_code, 200)

    def test_old_submit_link_opens_existing_own_submission(self):
        assignment = self.assignment()
        plan = self.make_plan(schedule_assignment=assignment)
        self.assertRedirects(self.client.get(self.url("lesson_plan_upload"), {"assignment": assignment.pk}), self.url("lesson_plan_detail", plan.pk))

    def test_class_access_is_rechecked_before_saving_new_upload(self):
        original_valid = LessonPlanForm.is_valid
        def revoke_after_validation(form):
            valid = original_valid(form)
            ClassSection.objects.filter(pk=self.section.pk).update(adviser=self.other)
            return valid
        with patch.object(LessonPlanForm, "is_valid", revoke_after_validation):
            response = self.client.post(self.url("lesson_plan_upload"), self.upload_data())
        self.assertIn("section", response.context["form"].errors)
        self.assertFalse(LessonPlan.objects.exists())
        self.assertFalse(list(self.media.rglob("*.pdf")))

    def test_scheduled_upload_revision_and_principal_approval_work_end_to_end(self):
        principal = Client()
        principal.force_login(self.principal)
        data = {"title": "Week 2 - Application Development Lesson Plan", "subject": "Application Development", "coverage": "Week 2",
                "section": self.section.pk, "teachers": [self.teacher.pk],
                "deadline": (timezone.localtime() + timedelta(days=14)).strftime("%Y-%m-%dT%H:%M")}
        response = principal.post(self.url("lesson_schedule_create"), data)
        self.assertEqual(response.status_code, 302)
        assignment = LessonPlanScheduleAssignment.objects.get(teacher=self.teacher)
        self.assertEqual(dict(self.client.get(self.url("dashboard")).context["timing_counts"])["Pending"], 1)
        prefill = self.client.get(self.url("lesson_plan_upload"), {"assignment": assignment.pk})
        self.assertEqual(prefill.context["form"].initial["schedule_assignment"], assignment.pk)
        self.assertEqual(self.client.post(self.url("lesson_plan_upload"), self.upload_data(assignment)).status_code, 302)
        plan = LessonPlan.objects.get()
        first_upload = plan.submitted_at
        first_file = Path(plan.file.path)
        original_bytes = first_file.read_bytes()
        review_url = self.url("lesson_plan_review", plan.pk)
        def review(status, comments=""):
            initial = principal.get(review_url).context["form"].initial
            return principal.post(review_url, {**initial, "status": status, "comments": comments})
        self.assertEqual(review("FOR_REVIEW").status_code, 302)
        self.assertEqual(review("NEEDS_REVISION", "Add clear learning objectives and assessment activities.").status_code, 302)
        response = self.client.get(self.url("dashboard"))
        self.assertEqual(response.context["dashboard_metrics"][3]["value"], "1")
        self.assertContains(response, "Add clear learning objectives and assessment activities.")
        self.assertEqual(self.client.post(review_url + "?role=admin", {"status": "APPROVED"}).status_code, 403)
        revision_url = self.url("lesson_plan_revision", plan.pk)
        initial = self.client.get(revision_url).context["form"].initial
        response = self.client.post(revision_url, {**initial, "file": SimpleUploadedFile("week-2-revised.pdf", b"%PDF-1.4\nRevised learning objectives")})
        self.assertEqual(response.status_code, 302)
        plan.refresh_from_db()
        self.assertEqual(plan.status, "SUBMITTED")
        self.assertEqual(plan.revision_number, 2)
        self.assertEqual(plan.submitted_at, first_upload)
        self.assertEqual(plan.versions.count(), 2)
        self.assertEqual(first_file.read_bytes(), original_bytes)
        self.assertTrue(plan.reviews.filter(comments__contains="Add clear learning objectives").exists())
        self.assertEqual(review("APPROVED", "Approved for classroom use.").status_code, 302)
        response = self.client.get(self.url("dashboard"))
        self.assertEqual(response.context["dashboard_metrics"][3]["value"], "0")
        self.assertEqual(response.context["plan_counts"]["approved"], 1)
        self.assertEqual(dict(response.context["timing_counts"])["On Time"], 1)
        download = self.client.get(self.url("lesson_plan_version_download", plan.pk, 1))
        self.assertEqual(b"".join(download.streaming_content), original_bytes)
        download.close()
        exported = self.client.get(self.url("lesson_plan_export")).content.decode("utf-8-sig")
        rows = list(csv.reader(StringIO(exported)))
        self.assertEqual(rows[1][rows[0].index("Version")], "2")
        self.assertEqual(rows[1][rows[0].index("Status")], "Approved")
        self.client.force_login(self.other)
        for name in ["lesson_plan_detail", "lesson_plan_download", "lesson_plan_revision"]:
            self.assertEqual(self.client.get(self.url(name, plan.pk)).status_code, 404)
        self.client.force_login(self.ict)
        self.assertEqual(self.client.get(self.url("lesson_plan_detail", plan.pk)).status_code, 403)

    def test_teacher_resource_upload_requirement_status_and_other_roles_remain_scoped(self):
        response = self.client.post(self.url("material_upload"), {
            "title": "Week 2 class handout", "section": self.section.pk, "description": "Class exercise",
            "file": SimpleUploadedFile("handout.pdf", b"%PDF-1.4\nClass handout"),
        })
        self.assertEqual(response.status_code, 302)
        material = LearningMaterial.objects.get()
        self.assertEqual(material.uploaded_by, self.teacher)
        requirement = LearningRequirement.objects.get(section=self.section)
        student = Student.objects.filter(section=self.section, status="ACTIVE").first()
        record = RequirementRecord.objects.create(requirement=requirement, student=student)
        from ..form_versions import model_version
        response = self.client.post(self.url("requirement_status", requirement.pk, record.pk), {"edit_version": model_version(record), "status": "SUBMITTED", "notes": "Recorded by class teacher"})
        self.assertEqual(response.status_code, 302)
        record.refresh_from_db()
        self.assertEqual(record.status, "SUBMITTED")
        self.assertEqual(record.history.count(), 1)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url("requirement_detail", requirement.pk)).status_code, 200)
        self.assertEqual(self.client.post(self.url("requirement_status", requirement.pk, record.pk), {"status": "MISSING"}).status_code, 404)
        download = self.client.get(self.url("material_download", material.pk))
        self.assertEqual(download.status_code, 200)
        download.close()
        self.assertEqual(self.client.get(self.url("material_edit", material.pk)).status_code, 404)
        self.client.force_login(self.guidance)
        self.assertEqual(self.client.get(self.url("requirement_detail", requirement.pk)).status_code, 200)
        self.assertEqual(self.client.post(self.url("requirement_status", requirement.pk, record.pk), {"status": "MISSING"}).status_code, 403)
        self.assertEqual(self.client.get(self.url("material_download", material.pk)).status_code, 403)
        record.refresh_from_db()
        self.assertEqual(record.status, "SUBMITTED")
