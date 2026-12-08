from datetime import timedelta
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.apps import apps
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, connection
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from ..models import ClassSection, GradeLevel, LessonPlan, LessonPlanReview, LessonPlanVersion, SchoolYear


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class LessonPlanReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.admin = User.objects.create_user(username="review_admin", role="ADMIN")
        cls.second_admin = User.objects.create_user(username="second_review_admin", role="ADMIN")
        cls.teacher = User.objects.create_user(username="review_teacher", role="TEACHER")
        cls.other = User.objects.create_user(username="other_review_teacher", role="TEACHER")
        cls.guidance = User.objects.create_user(username="review_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", grade_level=grade, school_year=cls.year, adviser=cls.teacher)

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        self.media = Path(media.name)
        settings = override_settings(MEDIA_ROOT=media.name)
        settings.enable()
        self.addCleanup(settings.disable)
        self.client.force_login(self.teacher)
        self.client.post(reverse("academic:lesson_plan_upload"), {
            "title": "Fractions lesson", "subject": "Mathematics", "section": self.section.pk,
            "file": SimpleUploadedFile("original.pdf", b"%PDF-1.4\nOriginal document"),
            "status": "APPROVED", "reviewed_by": self.admin.pk,
        })
        self.plan = LessonPlan.objects.get()
        self.client.force_login(self.admin)

    def detail_url(self, plan=None):
        return reverse("academic:lesson_plan_detail", args=[(plan or self.plan).pk])

    def review_url(self):
        return reverse("academic:lesson_plan_review", args=[self.plan.pk])

    def revision_url(self):
        return reverse("academic:lesson_plan_revision", args=[self.plan.pk])

    def review_data(self, status="FOR_REVIEW", comments="", **overrides):
        self.plan.refresh_from_db()
        data = {"status": status, "comments": comments, "revision_number": self.plan.revision_number,
                "review_marker": self.plan.reviews.values_list("pk", flat=True).first() or 0}
        data.update(overrides)
        return data

    def review(self, status="FOR_REVIEW", comments="", **overrides):
        return self.client.post(self.review_url(), self.review_data(status, comments, **overrides))

    def revise(self, **overrides):
        self.plan.refresh_from_db()
        data = {"revision_number": self.plan.revision_number,
                "review_marker": self.plan.reviews.values_list("pk", flat=True).first() or 0,
                "file": SimpleUploadedFile("revised.pdf", b"%PDF-1.4\nRevised document")}
        data.update(overrides)
        return self.client.post(self.revision_url(), data)

    def test_new_submission_has_original_version_and_cannot_forge_approval(self):
        self.assertEqual(self.plan.status, "SUBMITTED")
        self.assertIsNone(self.plan.reviewed_by)
        self.assertEqual(self.plan.revision_number, 1)
        version = self.plan.versions.get()
        self.assertEqual(version.file.name, self.plan.file.name)
        self.assertEqual(version.submitted_by, self.teacher)
        self.assertEqual(self.plan.reviews.count(), 0)

    def test_submission_dates_render_latest_upload_and_legacy_fallback(self):
        original = timezone.now() - timedelta(days=7)
        latest = timezone.now()
        for latest_value in (latest, None):
            with self.subTest(latest_value=latest_value):
                LessonPlan.objects.filter(pk=self.plan.pk).update(submitted_at=original, last_submitted_at=latest_value)
                expected = date_format(timezone.localtime(latest_value or original), "M d, Y g:i A")
                original_text = date_format(timezone.localtime(original), "M d, Y g:i A")
                self.assertContains(self.client.get(reverse("academic:lesson_plans")), f"<td>{expected}</td>", html=True)
                detail = self.client.get(self.detail_url())
                self.assertContains(detail, f"<div><dt>Latest submission</dt><dd>{expected}</dd></div>", html=True)
                self.assertContains(detail, f"<div><dt>Original submission</dt><dd>{original_text}</dd></div>", html=True)

    def test_get_review_does_not_change_status_or_create_review(self):
        self.assertEqual(self.client.get(self.review_url()).status_code, 200)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "SUBMITTED")
        self.assertEqual(self.plan.reviews.count(), 0)

    def test_admin_status_updates_record_actor_version_time_and_audit(self):
        self.assertRedirects(self.review("FOR_REVIEW", "Checking objectives", reviewed_by=self.teacher.pk), self.detail_url())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "FOR_REVIEW")
        self.assertEqual(self.plan.reviewed_by, self.admin)
        review = self.plan.reviews.get()
        self.assertEqual((review.previous_status, review.status, review.revision_number), ("SUBMITTED", "FOR_REVIEW", 1))
        self.assertEqual(review.reviewed_by, self.admin)
        self.assertIsNotNone(review.reviewed_at)
        self.assertTrue(LogEntry.objects.filter(change_message__contains="lesson-plan version 1").exists())

    def test_revision_request_requires_explanatory_comments(self):
        response = self.review("NEEDS_REVISION", "   ")
        self.assertIn("comments", response.context["form"].errors)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "SUBMITTED")
        self.assertEqual(self.plan.reviews.count(), 0)

    def test_invalid_status_missing_tokens_and_oversized_comments_rejected(self):
        for data in [self.review_data("SUBMITTED"), self.review_data("APPROVED", "x" * 2001), {"status": "APPROVED"}]:
            response = self.client.post(self.review_url(), data)
            self.assertTrue(response.context["form"].errors)
        self.assertEqual(self.plan.reviews.count(), 0)

    def test_teacher_and_guidance_cannot_review_even_by_direct_post(self):
        for user in (self.teacher, self.other, self.guidance):
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.review_url()).status_code, 403)
            self.assertEqual(self.review("APPROVED").status_code, 403)
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "SUBMITTED")

    def test_author_sees_feedback_and_history_but_other_teachers_cannot(self):
        self.review("NEEDS_REVISION", "Add clear learning objectives.")
        self.client.force_login(self.teacher)
        response = self.client.get(self.detail_url())
        self.assertContains(response, "Add clear learning objectives.")
        self.assertContains(response, "Submit revised file")
        self.assertNotContains(response, "Save review")
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.detail_url()).status_code, 404)
        self.assertEqual(self.client.get(reverse("academic:lesson_plan_version_download", args=[self.plan.pk, 1])).status_code, 404)

    def test_complete_revision_and_approval_cycle_preserves_original_and_history(self):
        original_time = self.plan.submitted_at
        original_path = self.plan.file.name
        self.review("NEEDS_REVISION", "Add examples.")
        self.client.force_login(self.teacher)
        self.assertRedirects(self.revise(), self.detail_url())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.revision_number, 2)
        self.assertEqual(self.plan.status, "SUBMITTED")
        self.assertEqual(self.plan.submitted_at, original_time)
        self.assertIsNone(self.plan.reviewed_by)
        self.assertEqual(self.plan.review_comments, "")
        self.assertNotEqual(self.plan.file.name, original_path)
        self.assertEqual(self.plan.versions.count(), 2)
        self.assertEqual(self.plan.reviews.count(), 1)
        for number, expected in [(1, b"%PDF-1.4\nOriginal document"), (2, b"%PDF-1.4\nRevised document")]:
            response = self.client.get(reverse("academic:lesson_plan_version_download", args=[self.plan.pk, number]))
            self.assertEqual(b"".join(response.streaming_content), expected)
            self.assertIn("no-store", response["Cache-Control"])
            response.close()
        self.client.force_login(self.admin)
        self.assertRedirects(self.review("APPROVED", "Updated examples verified."), self.detail_url())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "APPROVED")
        self.assertEqual(self.plan.reviews.first().revision_number, 2)

    def test_revisions_are_limited_to_author_and_requested_active_class(self):
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.get(self.revision_url()).status_code, 400)
        self.client.force_login(self.admin)
        self.review("NEEDS_REVISION", "Update the plan.")
        self.assertEqual(self.client.get(self.revision_url()).status_code, 404)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.revision_url()).status_code, 404)
        self.client.force_login(self.teacher)
        self.year.is_active = False
        self.year.save()
        self.assertEqual(self.client.get(self.revision_url()).status_code, 400)
        self.assertEqual(self.client.get(self.detail_url()).status_code, 200)

    def test_revision_revalidates_document_type_and_never_changes_title_or_author(self):
        self.review("NEEDS_REVISION", "Update the plan.")
        self.client.force_login(self.teacher)
        response = self.revise(file=SimpleUploadedFile("fake.pdf", b"not a PDF"))
        self.assertIn("file", response.context["form"].errors)
        self.assertRedirects(self.revise(title="Forged title", submitted_by=self.admin.pk, status="APPROVED"), self.detail_url())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.title, "Fractions lesson")
        self.assertEqual(self.plan.submitted_by, self.teacher)
        self.assertEqual(self.plan.status, "SUBMITTED")

    def test_stale_review_cannot_overwrite_newer_review(self):
        stale_data = self.review_data("APPROVED")
        self.client.force_login(self.second_admin)
        self.review("NEEDS_REVISION", "New feedback.")
        self.client.force_login(self.admin)
        response = self.client.post(self.review_url(), stale_data)
        self.assertTrue(response.context["form"].non_field_errors())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "NEEDS_REVISION")

    def test_stale_review_cannot_approve_replacement_file(self):
        self.review("NEEDS_REVISION", "Update examples.")
        stale_data = self.review_data("APPROVED")
        self.client.force_login(self.teacher)
        self.revise()
        self.client.force_login(self.admin)
        response = self.client.post(self.review_url(), stale_data)
        self.assertTrue(response.context["form"].non_field_errors())
        self.plan.refresh_from_db()
        self.assertEqual((self.plan.status, self.plan.revision_number), ("SUBMITTED", 2))

    def test_revision_cannot_silently_discard_newer_feedback(self):
        self.review("NEEDS_REVISION", "First feedback.")
        old_marker = self.plan.reviews.first().pk
        self.review("NEEDS_REVISION", "Updated feedback.")
        self.client.force_login(self.teacher)
        response = self.revise(review_marker=old_marker)
        self.assertTrue(response.context["form"].non_field_errors())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.review_comments, "Updated feedback.")
        self.assertEqual(self.plan.revision_number, 1)

    def test_identical_review_does_not_duplicate_history(self):
        self.review("APPROVED", "Verified.")
        original_time = self.plan.reviews.first().reviewed_at
        self.assertRedirects(self.review("APPROVED", "Verified."), self.detail_url())
        self.assertEqual(self.plan.reviews.count(), 1)
        self.assertEqual(self.plan.reviews.first().reviewed_at, original_time)

    def test_missing_document_cannot_be_approved(self):
        self.plan.file.delete(save=False)
        response = self.review("APPROVED")
        self.assertTrue(response.context["form"].non_field_errors())
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "SUBMITTED")

    def test_failed_revision_transaction_preserves_old_file_and_state(self):
        self.review("NEEDS_REVISION", "Update examples.")
        original = self.plan.versions.get()
        self.client.force_login(self.teacher)
        with patch("apps.academic.lesson_views.ensure_current_version", side_effect=[original, IntegrityError("simulated failure")]):
            with self.assertRaises(IntegrityError):
                self.revise()
        self.plan.refresh_from_db()
        self.assertEqual(self.plan.status, "NEEDS_REVISION")
        self.assertEqual(self.plan.revision_number, 1)
        self.assertTrue(Path(self.plan.file.path).is_file())
        self.assertEqual(len(list(self.media.rglob("*.pdf"))), 1)

    def test_status_filter_counts_and_export_are_real_and_scoped(self):
        self.review("APPROVED", "=Unsafe spreadsheet formula")
        response = self.client.get(reverse("academic:lesson_plans"), {"status": "APPROVED"})
        self.assertEqual(response.context["approved_count"], 1)
        self.assertEqual(response.context["awaiting_count"], 0)
        self.assertEqual(len(response.context["plan_page"]), 1)
        self.client.force_login(self.teacher)
        response = self.client.get(reverse("academic:lesson_plan_export"), {"status": "APPROVED"})
        text = response.content.decode("utf-8-sig")
        self.assertIn("Approved", text)
        self.assertIn("'=Unsafe spreadsheet formula", text)
        self.client.force_login(self.other)
        self.assertNotContains(self.client.get(reverse("academic:lesson_plan_export")), "Fractions lesson")

    def test_review_and_revision_require_csrf_and_read_routes_reject_post(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        self.assertEqual(client.post(self.review_url(), self.review_data()).status_code, 403)
        self.review("NEEDS_REVISION", "Update examples.")
        client.force_login(self.teacher)
        self.assertEqual(client.post(self.revision_url(), {}).status_code, 403)
        for url in (self.detail_url(), reverse("academic:lesson_plan_export"), reverse("academic:lesson_plan_version_download", args=[self.plan.pk, 1])):
            self.assertEqual(self.client.post(url).status_code, 405)

    def test_guidance_and_anonymous_cannot_access_reviews_or_versions(self):
        urls = [self.detail_url(), self.review_url(), self.revision_url(), reverse("academic:lesson_plan_export"), reverse("academic:lesson_plan_version_download", args=[self.plan.pk, 1])]
        self.client.force_login(self.guidance)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.client.logout()
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 302)


@override_settings(AXES_ENABLED=False)
class LessonPlanReviewMigrationTests(TestCase):
    def test_existing_submission_becomes_version_one_without_file_changes(self):
        user = get_user_model().objects.create_user(username="legacy_plan_teacher", role="TEACHER")
        year = SchoolYear.objects.create(name="2026-2027")
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        section = ClassSection.objects.create(name="One", grade_level=grade, school_year=year)
        plan = LessonPlan.objects.create(title="Legacy plan", subject="English", section=section, submitted_by=user,
                                       file="lesson_plans/existing.pdf", original_filename="existing.pdf", file_size=42)
        old_time = timezone.now() - timedelta(days=7)
        LessonPlan.objects.filter(pk=plan.pk).update(submitted_at=old_time)
        migration = import_module("apps.academic.migrations.0008_lesson_plan_reviews")
        migration.preserve_existing_submissions(apps, SimpleNamespace(connection=connection))
        plan.refresh_from_db()
        version = plan.versions.get()
        self.assertEqual(version.number, 1)
        self.assertEqual(version.file.name, "lesson_plans/existing.pdf")
        self.assertEqual(plan.last_submitted_at, old_time)
        self.assertEqual(version.submitted_at, old_time)
        self.assertEqual(plan.status, "SUBMITTED")
