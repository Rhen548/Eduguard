from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from ..material_forms import MAX_MATERIAL_SIZE
from ..models import ClassSection, GradeLevel, LessonPlan, SchoolYear


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class LessonPlanTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.teacher = User.objects.create_user(username="lesson_teacher", role="TEACHER")
        cls.other = User.objects.create_user(username="other_lesson_teacher", role="TEACHER")
        cls.admin = User.objects.create_user(username="lesson_admin", role="ADMIN")
        cls.guidance = User.objects.create_user(username="lesson_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", school_year=cls.year, grade_level=grade, adviser=cls.teacher)
        cls.other_section = ClassSection.objects.create(name="Two", school_year=cls.year, grade_level=grade, adviser=cls.other)

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media_path = Path(media.name)
        setting = override_settings(MEDIA_ROOT=media.name)
        setting.enable()
        self.addCleanup(setting.disable)
        self.client.force_login(self.teacher)
        self.list_url = reverse("academic:lesson_plans")
        self.upload_url = reverse("academic:lesson_plan_upload")

    def upload(self, **overrides):
        data = {
            "title": "Introduction to fractions", "subject": "Mathematics",
            "section": self.section.pk, "coverage": "Week 1",
            "file": SimpleUploadedFile("lesson.pdf", b"%PDF-1.4\n%%EOF"),
            "submitted_by": self.admin.pk, "submitted_at": "2000-01-01",
        }
        data.update(overrides)
        return self.client.post(self.upload_url, data)

    def make_plan(self, **overrides):
        values = {
            "title": "Teacher plan", "subject": "Mathematics",
            "section": self.section, "submitted_by": self.teacher,
            "file": SimpleUploadedFile("plan.pdf", b"%PDF-1.4\n%%EOF"),
            "original_filename": "plan.pdf", "file_size": 14,
        }
        values.update(overrides)
        return LessonPlan.objects.create(**values)

    def test_upload_list_download_and_server_recorded_submission(self):
        self.assertRedirects(self.upload(), self.list_url)
        plan = LessonPlan.objects.get()
        self.assertEqual(plan.submitted_by, self.teacher)
        self.assertNotEqual(plan.submitted_at.year, 2000)
        self.assertTrue(Path(plan.file.path).is_file())
        self.assertNotIn("lesson.pdf", plan.file.name)
        response = self.client.get(self.list_url)
        self.assertContains(response, "Introduction to fractions")
        self.assertContains(response, "Submitted")
        self.assertEqual(response.context["total_submitted"], 1)
        response = self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertIn("attachment;", response["Content-Disposition"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4\n%%EOF")
        response.close()

    def test_teacher_cannot_upload_to_another_section(self):
        response = self.upload(section=self.other_section.pk)
        self.assertIn("section", response.context["form"].errors)
        self.assertEqual(LessonPlan.objects.count(), 0)
        self.assertEqual(list(self.media_path.rglob("*.pdf")), [])

    def test_teacher_cannot_view_or_download_others_plans(self):
        plan = self.make_plan(title="Private colleague plan", submitted_by=self.other)
        self.assertNotContains(self.client.get(self.list_url), "Private colleague plan")
        self.assertEqual(self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk])).status_code, 404)

    def test_admin_can_view_and_download_all_submissions(self):
        plan = self.make_plan(submitted_by=self.other, section=self.other_section)
        self.client.force_login(self.admin)
        self.assertContains(self.client.get(self.list_url), "Teacher plan")
        response = self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()
        self.assertRedirects(self.upload(section=self.other_section.pk), self.list_url)

    def test_guidance_and_anonymous_are_denied(self):
        plan = self.make_plan()
        urls = [self.list_url, self.upload_url, reverse("academic:lesson_plan_download", args=[plan.pk])]
        self.client.force_login(self.guidance)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)
            self.assertEqual(self.client.post(url).status_code, 403)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)

    def test_inactive_year_blocks_new_upload_but_preserves_author_history(self):
        plan = self.make_plan()
        self.year.is_active = False
        self.year.save()
        self.assertIn("section", self.upload().context["form"].errors)
        self.assertContains(self.client.get(self.list_url), "Teacher plan")
        response = self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_reassignment_does_not_transfer_private_plans_to_new_adviser(self):
        plan = self.make_plan()
        self.section.adviser = self.other
        self.section.save()
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk])).status_code, 404)

    def test_required_fields_and_file_validation(self):
        for filename, content in [
            ("bad.html", b"<script/>"), ("fake.pdf", b"not a pdf"),
            ("empty.pdf", b""), ("large.pdf", b"%PDF-" + b"x" * MAX_MATERIAL_SIZE),
            ("slides.pptx", b"not a lesson plan document"), ("bad.docx", b"bad zip"),
        ]:
            with self.subTest(filename=filename):
                response = self.upload(file=SimpleUploadedFile(filename, content))
                self.assertIn("file", response.context["form"].errors)
        response = self.upload(title="", subject="")
        self.assertIn("title", response.context["form"].errors)
        self.assertIn("subject", response.context["form"].errors)
        self.assertEqual(LessonPlan.objects.count(), 0)

    def test_word_document_and_optional_coverage(self):
        output = BytesIO()
        with ZipFile(output, "w") as archive:
            archive.writestr("[Content_Types].xml", "<Types/>")
            archive.writestr("word/document.xml", "<document/>")
        self.assertRedirects(self.upload(coverage="", file=SimpleUploadedFile("plan.docx", output.getvalue())), self.list_url)

    def test_search_pagination_and_empty_state(self):
        self.assertContains(self.client.get(self.list_url), "No submitted lesson plans found")
        self.make_plan(title="Fractions lesson")
        self.make_plan(title="Reading lesson", subject="English")
        response = self.client.get(self.list_url, {"q": "Fractions"})
        self.assertContains(response, "Fractions lesson")
        self.assertNotContains(response, "Reading lesson")
        self.assertEqual(response.context["total_submitted"], 2)
        for index in range(19):
            self.make_plan(title=f"Plan {index}")
        self.assertEqual(len(self.client.get(self.list_url, {"page": 2}).context["plan_page"]), 1)

    def test_csrf_and_method_restrictions(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.teacher)
        self.assertEqual(client.post(self.upload_url, {}).status_code, 403)
        plan = self.make_plan()
        self.assertEqual(self.client.post(self.list_url).status_code, 405)
        self.assertEqual(self.client.post(reverse("academic:lesson_plan_download", args=[plan.pk])).status_code, 405)

    def test_missing_file_returns_404(self):
        plan = self.make_plan()
        plan.file.delete(save=False)
        self.assertEqual(self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk])).status_code, 404)

    def test_database_failure_cleans_only_new_upload(self):
        existing = self.make_plan()
        with patch.object(LessonPlan, "_save_table", side_effect=IntegrityError("simulated failure")):
            with self.assertRaises(IntegrityError):
                self.upload()
        self.assertTrue(Path(existing.file.path).is_file())
        self.assertEqual(len(list(self.media_path.rglob("*.pdf"))), 1)

    def test_teacher_dashboard_uses_real_submission_count(self):
        self.make_plan()
        self.make_plan(submitted_by=self.other)
        response = self.client.get(reverse("academic:dashboard"))
        metric = next(item for item in response.context["dashboard_metrics"] if item["label"] == "Submitted Lesson Plans")
        self.assertEqual(metric["value"], "1")
        self.assertNotContains(response, "Missing Lesson Plans")
