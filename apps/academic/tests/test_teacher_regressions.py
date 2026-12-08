"""Live attendance and concurrent Teacher edit regressions."""
from datetime import date, datetime, timezone as dt_timezone
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..form_versions import model_version
from ..material_forms import LearningMaterialForm
from ..models import AttendanceRecord, ClassSection, GradeLevel, LearningMaterial, LearningRequirement, RequirementRecord, SchoolYear, Student
from ..requirement_forms import LearningRequirementForm, RequirementStatusForm


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TeacherRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.teacher = users.objects.create_user(username="live_teacher", role="TEACHER")
        cls.other = users.objects.create_user(username="live_other", role="TEACHER")
        cls.admin = users.objects.create_user(username="live_admin", role="ADMIN")
        year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", school_year=year, grade_level=grade, adviser=cls.teacher)
        cls.foreign_section = ClassSection.objects.create(name="Foreign", school_year=year, grade_level=grade, adviser=cls.other)
        cls.student = Student.objects.create(lrn="123456789012", first_name="Live", last_name="Student", section=cls.section)
        cls.foreign = Student.objects.create(lrn="123456789013", first_name="Private", last_name="Student", section=cls.foreign_section)
        cls.requirement = LearningRequirement.objects.create(title="Reading response", subject="English", due_date=date(2026, 12, 1), section=cls.section, created_by=cls.teacher)
        cls.record = RequirementRecord.objects.create(requirement=cls.requirement, student=cls.student)
        cls.material = LearningMaterial.objects.create(title="Reading guide", section=cls.section, uploaded_by=cls.teacher,
            file="learning_materials/retained.pdf", original_filename="guide.pdf", file_size=10)

    def setUp(self):
        self.client.force_login(self.teacher)
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        setting = override_settings(MEDIA_ROOT=media.name)
        setting.enable()
        self.addCleanup(setting.disable)

    def url(self, name, *args):
        return reverse("academic:" + name, args=args)

    def test_live_api_returns_server_clock_and_scoped_fragment_without_writes(self):
        now = datetime(2030, 11, 10, 17, 5, 6, tzinfo=dt_timezone.utc)
        with patch("django.utils.timezone.now", return_value=now):
            data = self.client.get(self.url("attendance_live")).json()
        self.assertEqual(data["server_now"], now.isoformat())
        self.assertFalse(data["can_scan"])
        self.assertIn(self.student.lrn, data["records_html"])
        self.assertNotIn(self.foreign.lrn, data["records_html"])
        self.assertNotIn("teacher-scanner", data["records_html"])
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_live_api_rejects_foreign_class_and_post(self):
        self.assertEqual(self.client.get(self.url("attendance_live"), {"section": self.foreign_section.pk}).status_code, 403)
        self.assertEqual(self.client.post(self.url("attendance_live"), {}).status_code, 405)

    def test_live_updates_show_external_scan_and_do_not_change_recorded_time(self):
        stamp = timezone.now()
        record = AttendanceRecord.objects.create(student=self.student, section=self.section, attendance_date=timezone.localdate(), time_in=stamp, recorded_by=self.teacher)
        for _ in range(3):
            self.assertIn("Time-in recorded", self.client.get(self.url("attendance_live")).json()["records_html"])
        record.refresh_from_db()
        self.assertEqual(record.time_in, stamp)
        record.time_out = timezone.now()
        record.time_out_by = self.teacher
        record.save()
        self.assertIn("Completed", self.client.get(self.url("attendance_live")).json()["records_html"])

    def test_live_api_revocation_stops_access(self):
        self.assertEqual(self.client.get(self.url("attendance_live")).status_code, 200)
        ClassSection.objects.filter(pk=self.section.pk).update(adviser=self.other)
        self.assertEqual(self.client.get(self.url("attendance_live"), {"section": self.section.pk}).status_code, 403)

    def test_midnight_marks_open_previous_day_scanner_unavailable(self):
        with patch("django.utils.timezone.now", return_value=datetime(2030, 11, 10, 16, 1, tzinfo=dt_timezone.utc)):
            data = self.client.get(self.url("attendance_live"), {"date": "2030-11-10"}).json()
        self.assertFalse(data["can_scan"])

    def test_clock_and_refresh_markup_are_present_for_today_and_history(self):
        for query in [{}, {"date": "2020-01-01"}]:
            response = self.client.get(self.url("attendance"), query)
            self.assertContains(response, 'id="attendance-clock"')
            self.assertContains(response, 'data-live-url="/attendance/live/"')
            self.assertContains(response, "teacher_attendance.js?v=4")

    def test_live_fragment_retains_pagination(self):
        Student.objects.bulk_create([Student(lrn=f"98765432{i:04}", first_name=f"Learner {i}", last_name="Student", section=self.section) for i in range(31)])
        data = self.client.get(self.url("attendance_live"), {"page": "2"}).json()
        self.assertIn("Page 2 of 2", data["records_html"])

    def status_data(self, status="SUBMITTED"):
        return {"status": status, "notes": "Checked by Teacher", "edit_version": model_version(self.record)}

    def test_stale_requirement_status_cannot_overwrite_newer_saved_notes(self):
        url = self.url("requirement_status", self.requirement.pk, self.record.pk)
        old = self.status_data()
        self.assertEqual(self.client.post(url, old).status_code, 302)
        stale = {**old, "status": "MISSING", "notes": "Old browser tab"}
        response = self.client.post(url, stale)
        self.assertTrue(response.context["form"].non_field_errors())
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, "SUBMITTED")
        self.assertEqual(self.record.notes, "Checked by Teacher")
        self.assertEqual(self.record.history.count(), 1)

    def test_missing_or_cross_record_version_cannot_update_status(self):
        url = self.url("requirement_status", self.requirement.pk, self.record.pk)
        for version in ["", model_version(self.requirement)]:
            response = self.client.post(url, {**self.status_data(), "edit_version": version})
            self.assertTrue(response.context["form"].errors)
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, "PENDING")

    def test_requirement_metadata_stale_save_keeps_latest_details(self):
        url = self.url("requirement_edit", self.requirement.pk)
        data = {"title": "Latest title", "subject": "English", "due_date": "2026-12-01", "edit_version": model_version(self.requirement)}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        response = self.client.post(url, {**data, "title": "Stale title"})
        self.assertTrue(response.context["form"].non_field_errors())
        self.requirement.refresh_from_db()
        self.assertEqual(self.requirement.title, "Latest title")

    def test_material_metadata_stale_save_keeps_latest_title_file_and_owner(self):
        url = self.url("material_edit", self.material.pk)
        data = {"title": "Latest guide", "section": self.section.pk, "edit_version": model_version(self.material)}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        response = self.client.post(url, {**data, "title": "Stale guide"})
        self.assertTrue(response.context["form"].non_field_errors())
        self.material.refresh_from_db()
        self.assertEqual(self.material.title, "Latest guide")
        self.assertEqual(self.material.file.name, "learning_materials/retained.pdf")
        self.assertEqual(self.material.uploaded_by, self.teacher)

    def revoke_after_clean(self, form_class):
        original = form_class.clean
        def clean(form):
            data = original(form)
            ClassSection.objects.filter(pk=self.section.pk).update(adviser=self.other)
            return data
        return patch.object(form_class, "clean", clean)

    def test_material_upload_rechecks_access_and_does_not_store_file_when_revoked(self):
        with self.revoke_after_clean(LearningMaterialForm):
            response = self.client.post(self.url("material_upload"), {"title": "Revoked upload", "section": self.section.pk,
                "file": SimpleUploadedFile("guide.pdf", b"%PDF-1.4\nSample")})
        self.assertIn("section", response.context["form"].errors)
        self.assertEqual(LearningMaterial.objects.count(), 1)
        from django.conf import settings
        from pathlib import Path
        self.assertFalse(list(Path(settings.MEDIA_ROOT).rglob("*.pdf")))

    def test_requirement_creation_rechecks_class_before_roster_save(self):
        with self.revoke_after_clean(LearningRequirementForm):
            response = self.client.post(self.url("requirement_create"), {"title": "Revoked requirement", "subject": "English", "due_date": "2026-12-01", "section": self.section.pk})
        self.assertIn("section", response.context["form"].errors)
        self.assertEqual(LearningRequirement.objects.count(), 1)
        self.assertEqual(RequirementRecord.objects.count(), 1)

    def test_status_update_rechecks_class_access_after_validation(self):
        with self.revoke_after_clean(RequirementStatusForm):
            response = self.client.post(self.url("requirement_status", self.requirement.pk, self.record.pk), self.status_data())
        self.assertTrue(response.context["form"].non_field_errors())
        self.record.refresh_from_db()
        self.assertEqual(self.record.status, "PENDING")
        self.assertFalse(self.record.history.exists())

    def test_material_metadata_rechecks_access_after_validation(self):
        with self.revoke_after_clean(LearningMaterialForm):
            response = self.client.post(self.url("material_edit", self.material.pk), {"title": "Revoked edit", "section": self.section.pk, "edit_version": model_version(self.material)})
        self.assertTrue(response.context["form"].non_field_errors())
        self.material.refresh_from_db()
        self.assertEqual(self.material.title, "Reading guide")

    def test_edit_version_is_hidden_and_has_no_visible_label(self):
        for path in [self.url("material_edit", self.material.pk), self.url("requirement_edit", self.requirement.pk), self.url("requirement_status", self.requirement.pk, self.record.pk)]:
            response = self.client.get(path)
            self.assertContains(response, 'type="hidden" name="edit_version"')
            self.assertNotContains(response, 'for="id_edit_version"')
