import io
import json
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch
from uuid import uuid4

from PIL import Image
from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import AttendanceRecord, ClassSection, GradeLevel, SchoolYear, Student, StudentAttendanceQR, Subject, TeachingAssignment


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class TeacherAttendanceTests(TestCase):
    """Historical daily-record regressions; current gate access is tested separately."""
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.teacher = users.objects.create_user(username="qr_teacher", role="TEACHER")
        cls.other = users.objects.create_user(username="qr_other", role="TEACHER")
        cls.outsider = users.objects.create_user(username="qr_outsider", role="TEACHER")
        cls.principal = users.objects.create_user(username="qr_principal", role="ADMIN")
        cls.ict = users.objects.create_user(username="qr_ict", role="ICT")
        cls.guidance = users.objects.create_user(username="qr_guidance", role="GUIDANCE")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        cls.grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="QR Test", grade_level=cls.grade, school_year=cls.year, adviser=cls.teacher)
        cls.foreign_section = ClassSection.objects.create(name="Private", grade_level=cls.grade, school_year=cls.year, adviser=cls.outsider)
        cls.subject = Subject.objects.create(code="QR-MATH", name="Mathematics")
        cls.assignment = TeachingAssignment.objects.create(teacher=cls.other, subject=cls.subject, section=cls.section)
        cls.student = Student.objects.create(lrn="123456789012", first_name="Demo", last_name="Learner", section=cls.section)
        cls.foreign = Student.objects.create(lrn="123456789013", first_name="Private", last_name="Student", section=cls.foreign_section)
        cls.credential = StudentAttendanceQR.objects.create(student=cls.student, created_by=cls.teacher)
        cls.foreign_qr = StudentAttendanceQR.objects.create(student=cls.foreign, created_by=cls.outsider)

    def setUp(self):
        self.client.force_login(self.teacher)
        # Exercise the retained historical writer in isolation. The production
        # compatibility endpoint delegates to the new restricted gate scanner.
        from ..attendance_views import legacy_attendance_scan
        legacy = patch('apps.academic.gate_views.scan', side_effect=legacy_attendance_scan)
        legacy.start()
        self.addCleanup(legacy.stop)

    def url(self, name, *args):
        return reverse("academic:" + name, args=args)

    def scan(self, action="time_in", **overrides):
        data = {"qr": f"EDUGUARD-STUDENT:{self.credential.token}", "section": self.section.pk,
                "action": action, "date": timezone.localdate().isoformat()}
        data.update(overrides)
        return self.client.post(self.url("attendance_scan"), json.dumps(data), content_type="application/json")

    def test_teacher_page_uses_actual_roster_and_no_sample_attendance(self):
        response = self.client.get(self.url("attendance"))
        self.assertContains(response, "Demo")
        self.assertContains(response, "Not recorded")
        self.assertNotContains(response, 'id="teacher-scanner"')
        self.assertNotContains(response, "Private Student")
        self.assertNotContains(response, 'id="simulateScan"')
        self.assertNotContains(response, "1,248")
        self.assertEqual(response.context["recorded_count"], 0)

    def test_new_scans_update_time_in_and_time_out_to_current_server_time(self):
        self.assertEqual(self.scan().status_code, 200)
        record = AttendanceRecord.objects.get()
        first = record.time_in
        self.assertIsNone(record.time_out)
        self.assertEqual(record.recorded_by, self.teacher)
        self.assertEqual(record.section, self.section)
        self.assertTrue(self.scan().json()["updated"])
        record.refresh_from_db()
        self.assertGreater(record.time_in, first)
        self.assertEqual(self.scan("time_out").status_code, 200)
        record.refresh_from_db()
        last = record.time_out
        self.assertEqual(record.time_out_by, self.teacher)
        self.assertTrue(self.scan("time_out").json()["updated"])
        record.refresh_from_db()
        self.assertGreater(record.time_in, first)
        self.assertGreater(record.time_out, last)
        self.assertEqual(AttendanceRecord.objects.count(), 1)
        self.assertEqual(LogEntry.objects.filter(content_type__model="attendancerecord").count(), 4)

    def test_new_time_in_after_completed_record_reopens_and_audits_previous_times(self):
        self.scan()
        self.scan("time_out")
        record = AttendanceRecord.objects.get()
        old_in = timezone.localtime(record.time_in).isoformat()
        old_out = timezone.localtime(record.time_out).isoformat()
        result = self.scan().json()
        self.assertTrue(result["updated"])
        self.assertTrue(result["reopened"])
        record.refresh_from_db()
        self.assertIsNone(record.time_out)
        self.assertIsNone(record.time_out_by)
        history = LogEntry.objects.filter(content_type__model="attendancerecord").latest("pk")
        self.assertIn(old_in, history.change_message)
        self.assertIn(old_out, history.change_message)
        self.assertEqual(self.scan("time_out").status_code, 200)

    def test_time_out_before_time_in_is_rejected(self):
        self.assertEqual(self.scan("time_out").status_code, 409)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_rescan_at_1220_saves_1220_instead_of_the_previous_1200(self):
        first = datetime(2030, 11, 10, 4, 0, tzinfo=dt_timezone.utc)
        with patch("django.utils.timezone.now", return_value=first):
            result = self.scan().json()
        self.assertEqual(result["recorded_at"], "2030-11-10T12:00:00+08:00")
        self.assertEqual(result["scanned_at"], result["recorded_at"])
        with patch("django.utils.timezone.now", return_value=first + timedelta(minutes=20)):
            result = self.scan().json()
        self.assertTrue(result["updated"])
        self.assertEqual(result["scanned_at"], "2030-11-10T12:20:00+08:00")
        self.assertEqual(result["recorded_at"], "2030-11-10T12:20:00+08:00")
        self.assertEqual(AttendanceRecord.objects.get().time_in, first + timedelta(minutes=20))

    def test_subject_teacher_shares_one_daily_record_without_changing_adviser(self):
        self.scan()
        self.client.force_login(self.other)
        self.assertTrue(self.scan().json()["updated"])
        self.assertEqual(self.scan("time_out").status_code, 200)
        record = AttendanceRecord.objects.get()
        self.assertEqual(record.time_out_by, self.other)
        self.section.refresh_from_db()
        self.assertEqual(self.section.adviser, self.teacher)

    def test_foreign_unknown_plain_lrn_and_tampered_qr_rejected(self):
        for token, status in [(f"EDUGUARD-STUDENT:{self.foreign_qr.token}", 404),
                              (f"EDUGUARD-STUDENT:{uuid4()}", 404), (self.student.lrn, 400),
                              ("https://example.test/", 400), ("EDUGUARD-STUDENT:not-a-uuid", 400)]:
            self.assertEqual(self.scan(qr=token).status_code, status)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_other_class_and_inactive_student_are_rejected(self):
        self.assertEqual(self.scan(section=self.foreign_section.pk).status_code, 400)
        self.student.status = Student.Status.INACTIVE
        self.student.save(update_fields=["status"])
        self.assertEqual(self.scan().status_code, 404)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_revoked_class_access_and_inactive_year_rejected(self):
        self.client.force_login(self.other)
        self.assignment.is_active = False
        self.assignment.save(update_fields=["is_active"])
        self.assertEqual(self.scan().status_code, 400)
        self.client.force_login(self.teacher)
        SchoolYear.objects.update(is_active=False)
        self.assertEqual(self.scan().status_code, 400)
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_role_boundaries_cover_all_teacher_qr_endpoints(self):
        endpoints = [self.url("attendance_scan"), self.url("attendance_live"), self.url("attendance_export"), self.url("attendance_qr_cards"),
                     self.url("attendance_qr_issue", self.student.pk), self.url("attendance_qr_card", self.student.pk), self.url("attendance_qr_image", self.student.pk)]
        for actor in [self.principal, self.ict, self.guidance]:
            self.client.force_login(actor)
            for path in endpoints:
                self.assertEqual(self.client.get(path).status_code, 403)
                self.assertEqual(self.client.post(path, {}).status_code, 403)
        self.client.logout()
        for path in endpoints:
            self.assertEqual(self.client.get(path).status_code, 302)

    def test_csrf_and_method_required_for_scan_and_qr_issue(self):
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.teacher)
        for path in [self.url("attendance_scan"), self.url("attendance_qr_issue", self.student.pk)]:
            self.assertEqual(self.client.get(path).status_code, 405)
            self.assertEqual(secure.post(path, {}).status_code, 403)

    def test_missing_invalid_modes_and_bad_json_are_rejected(self):
        self.assertEqual(self.scan(action="automatic").status_code, 400)
        for raw in ["[]", "null", "{broken", "x" * 4097]:
            self.assertEqual(self.client.post(self.url("attendance_scan"), raw, content_type="application/json").status_code, 400)
        self.assertEqual(self.client.post(self.url("attendance_scan"), {}).status_code, 400)

    def test_client_cannot_backdate_or_override_server_timestamp(self):
        for day in [timezone.localdate() - timedelta(days=1), timezone.localdate() + timedelta(days=1)]:
            self.assertEqual(self.scan(date=day.isoformat()).status_code, 409)
        before = timezone.now()
        self.assertEqual(self.scan(time_in="2000-01-01T00:00:00Z", attendance_date="2000-01-01").status_code, 200)
        self.assertGreaterEqual(AttendanceRecord.objects.get().time_in, before)

    def test_philippine_midnight_creates_new_daily_record(self):
        first = datetime(2030, 11, 10, 15, 59, tzinfo=dt_timezone.utc)
        with patch("django.utils.timezone.now", return_value=first):
            self.assertEqual(self.scan().status_code, 200)
        with patch("django.utils.timezone.now", return_value=first + timedelta(minutes=2)):
            self.assertEqual(self.scan().status_code, 200)
        self.assertEqual({str(day) for day in AttendanceRecord.objects.values_list("attendance_date", flat=True)}, {"2030-11-10", "2030-11-11"})

    def test_gets_never_create_qr_or_attendance_rows(self):
        StudentAttendanceQR.objects.all().delete()
        for path in [self.url("attendance"), self.url("attendance_qr_cards")]:
            self.assertEqual(self.client.get(path).status_code, 200)
        self.assertEqual(self.client.get(self.url("attendance_qr_card", self.student.pk)).status_code, 404)
        self.assertFalse(StudentAttendanceQR.objects.exists())
        self.assertFalse(AttendanceRecord.objects.exists())

    def test_issue_once_retains_token_and_audits_only_creation(self):
        StudentAttendanceQR.objects.filter(student=self.student).delete()
        path = self.url("attendance_qr_issue", self.student.pk)
        self.assertEqual(self.client.post(path).status_code, 302)
        token = StudentAttendanceQR.objects.get(student=self.student).token
        self.assertEqual(self.client.post(path).status_code, 302)
        self.assertEqual(StudentAttendanceQR.objects.get(student=self.student).token, token)
        self.assertEqual(LogEntry.objects.filter(content_type__model="studentattendanceqr").count(), 1)

    def test_foreign_qr_cards_cannot_be_issued_viewed_or_downloaded(self):
        self.assertEqual(self.client.post(self.url("attendance_qr_issue", self.foreign.pk)).status_code, 403)
        for name in ["attendance_qr_card", "attendance_qr_image"]:
            self.assertEqual(self.client.get(self.url(name, self.foreign.pk)).status_code, 404)

    def test_generated_qr_is_real_png_and_private(self):
        response = self.client.get(self.url("attendance_qr_image", self.student.pk))
        self.assertEqual(response.status_code, 200)
        image = Image.open(io.BytesIO(response.content))
        self.assertEqual(image.format, "PNG")
        self.assertGreaterEqual(image.width, 250)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertEqual(response["X-Content-Type-Options"], "nosniff")

    def test_history_and_csv_contain_saved_times_and_no_foreign_rows(self):
        self.scan()
        response = self.client.get(self.url("attendance"))
        self.assertEqual(response.context["recorded_count"], 1)
        self.assertEqual(response.context["unrecorded_count"], 0)
        csv = self.client.get(self.url("attendance_export"))
        self.assertContains(csv, "Time-in recorded")
        self.assertContains(csv, self.student.lrn)
        self.assertNotContains(csv, self.foreign.lrn)
        self.assertContains(csv, "+08:00")

    def test_history_keeps_recorded_student_after_transfer_without_moving_record(self):
        self.scan()
        self.student.section = self.foreign_section
        self.student.save(update_fields=["section"])
        response = self.client.get(self.url("attendance"))
        self.assertEqual(response.context["recorded_count"], 1)
        self.assertContains(response, self.student.lrn)
        self.assertEqual(AttendanceRecord.objects.get().section, self.section)

    def test_recorded_section_cannot_be_relabelled_to_another_school_year(self):
        from ..school_admin_forms import SectionForm
        self.scan()
        year = SchoolYear.objects.create(name="2027-2028")
        form = SectionForm(instance=self.section, data={"name": self.section.name, "school_year": year.pk, "grade_level": self.grade.pk, "adviser": self.teacher.pk})
        self.assertFalse(form.is_valid())
        self.assertIn("school_year", form.errors)

    def test_transfer_same_day_does_not_overwrite_existing_daily_record(self):
        self.scan()
        self.student.section = self.foreign_section
        self.student.save(update_fields=["section"])
        self.client.force_login(self.outsider)
        self.assertEqual(self.scan(section=self.foreign_section.pk).status_code, 409)
        self.assertEqual(AttendanceRecord.objects.count(), 1)
        self.assertEqual(AttendanceRecord.objects.get().section, self.section)

    def test_database_uniqueness_and_time_order_constraints(self):
        self.scan()
        record = AttendanceRecord.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            AttendanceRecord.objects.create(student=self.student, section=self.section, attendance_date=record.attendance_date, time_in=timezone.now(), recorded_by=self.teacher)
        with self.assertRaises(IntegrityError), transaction.atomic():
            AttendanceRecord.objects.filter(pk=record.pk).update(time_out=record.time_in-timedelta(seconds=1))

    def test_failed_audit_rolls_back_scan_and_issue(self):
        with patch("apps.academic.attendance_views._log", side_effect=IntegrityError("audit failure")):
            with self.assertRaises(IntegrityError): self.scan()
        self.assertFalse(AttendanceRecord.objects.exists())
        StudentAttendanceQR.objects.filter(student=self.student).delete()
        with patch("apps.academic.attendance_views._log", side_effect=IntegrityError("audit failure")):
            with self.assertRaises(IntegrityError): self.client.post(self.url("attendance_qr_issue", self.student.pk))
        self.assertFalse(StudentAttendanceQR.objects.filter(student=self.student).exists())

    def test_past_view_is_readonly_and_future_or_foreign_filter_rejected(self):
        response = self.client.get(self.url("attendance"), {"date": (timezone.localdate()-timedelta(days=1)).isoformat()})
        self.assertNotContains(response, 'id="teacher-scanner"')
        for data in [{"date": "2999-01-01"}, {"section": self.foreign_section.pk}, {"date": "invalid"}]:
            response = self.client.get(self.url("attendance"), data)
            self.assertTrue(response.context["filter_form"].errors)
            self.assertFalse(response.context["can_scan"])
        SchoolYear.objects.update(is_active=False)
        self.assertEqual(self.client.get(self.url("attendance")).context["roster_count"], 0)
