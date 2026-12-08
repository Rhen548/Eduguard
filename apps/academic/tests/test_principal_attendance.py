import csv
import io
import json
from datetime import datetime, time, timedelta

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import AttendanceRecord, ClassSection, GradeLevel, SchoolYear, Student, StudentAttendanceQR
from ..school_admin_views import _log


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class PrincipalAttendanceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.principal = users.objects.create_user(username="attendance_principal", role="ADMIN")
        cls.superuser = users.objects.create_superuser(username="attendance_super", email="super@example.test", role="TEACHER")
        cls.teacher = users.objects.create_user(username="attendance_teacher", role="TEACHER")
        cls.other = users.objects.create_user(username="attendance_other", role="TEACHER")
        cls.guidance = users.objects.create_user(username="attendance_guidance", role="GUIDANCE")
        cls.ict = users.objects.create_user(username="attendance_ict", role="ICT")
        cls.year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        cls.old_year = SchoolYear.objects.create(name="2025-2026")
        cls.grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.other_grade = GradeLevel.objects.create(name="Grade 8", level_order=8, department="JHS")
        cls.section = ClassSection.objects.create(name="One", school_year=cls.year, grade_level=cls.grade, adviser=cls.teacher)
        cls.other_section = ClassSection.objects.create(name="Two", school_year=cls.year, grade_level=cls.other_grade, adviser=cls.other)
        cls.old_section = ClassSection.objects.create(name="Previous", school_year=cls.old_year, grade_level=cls.grade)
        cls.student = Student.objects.create(lrn="123456789001", first_name="Demo", last_name="Learner", section=cls.section)
        cls.other_student = Student.objects.create(lrn="123456789002", first_name="Other", last_name="Learner", section=cls.other_section)
        cls.unscanned = Student.objects.create(lrn="123456789003", first_name="Unscanned", last_name="Learner", section=cls.section)
        cls.old_student = Student.objects.create(lrn="123456789004", first_name="Historical", last_name="Learner", status="INACTIVE", section=cls.old_section)
        cls.today = timezone.localdate()
        cls.yesterday = cls.today - timedelta(days=1)
        stamp = timezone.make_aware(datetime.combine(cls.today, time(8)))
        cls.record = AttendanceRecord.objects.create(student=cls.student, section=cls.section, attendance_date=cls.today, time_in=stamp, time_out=stamp+timedelta(hours=1), recorded_by=cls.teacher, time_out_by=cls.teacher)
        cls.other_record = AttendanceRecord.objects.create(student=cls.other_student, section=cls.other_section, attendance_date=cls.today, time_in=stamp, recorded_by=cls.other)
        cls.previous_record = AttendanceRecord.objects.create(student=cls.student, section=cls.section, attendance_date=cls.yesterday, time_in=stamp-timedelta(days=1), recorded_by=cls.teacher)
        cls.archived_record = AttendanceRecord.objects.create(student=cls.old_student, section=cls.old_section, attendance_date=cls.yesterday, time_in=stamp-timedelta(days=1), recorded_by=cls.teacher)

    def setUp(self):
        self.client.force_login(self.principal)

    def url(self, name="attendance", *args):
        return reverse("academic:"+name, args=args)

    def test_principal_page_uses_actual_schoolwide_records_and_roster(self):
        response = self.client.get(self.url())
        self.assertTemplateUsed(response, "eduguard/principal_attendance.html")
        self.assertEqual(response.context["active_count"], 3)
        self.assertEqual(response.context["time_in_count"], 2)
        self.assertEqual(response.context["time_out_count"], 1)
        self.assertEqual(response.context["fourth_count"], 1)
        for student in [self.student, self.other_student, self.unscanned]: self.assertContains(response, student.lrn)
        for text in ["1,248", "Demo QR scan", "Export sample CSV", "Guardian SMS Preview"]: self.assertNotContains(response, text)
        self.assertContains(response, "Not recorded")
        self.assertNotContains(response, 'id="teacher-scanner"')
        self.assertNotContains(response, 'id="attendance-scan-form"')

    def test_year_grade_section_and_multiword_student_search_filter_consistently(self):
        query = {"school_year":self.year.pk, "grade":self.grade.pk, "section":self.section.pk, "q":"Demo Learner"}
        response = self.client.get(self.url(), query)
        self.assertEqual(response.context["time_in_count"], 1)
        self.assertEqual(response.context["active_count"], 1)
        self.assertNotContains(response, self.other_student.lrn)
        self.assertNotContains(response, self.unscanned.lrn)
        export = self.client.get(self.url("principal_attendance_export"), query)
        self.assertContains(export, self.student.lrn)
        self.assertNotContains(export, self.other_student.lrn)
        live = self.client.get(self.url("principal_attendance_live"), query).json()
        self.assertIn(self.student.lrn, live["html"])
        self.assertNotIn(self.other_student.lrn, live["html"])

    def test_range_counts_records_and_unique_students_without_inventing_missing_days(self):
        query={"start_date":str(self.yesterday),"end_date":str(self.today)}
        response=self.client.get(self.url(),query)
        self.assertFalse(response.context["single_day"])
        self.assertEqual(response.context["time_in_count"],3)
        self.assertEqual(response.context["fourth_count"],2)
        self.assertEqual(response.context["record_page"].paginator.count,3)
        self.assertNotContains(response,self.unscanned.lrn)
        rows=list(csv.reader(io.StringIO(self.client.get(self.url("principal_attendance_export"),query).content.decode("utf-8-sig"))))
        self.assertEqual(len(rows),4)
        self.assertFalse(any(row[-1]=="Not recorded" for row in rows[1:]))

    def test_archived_year_keeps_inactive_student_records(self):
        response=self.client.get(self.url(),{"school_year":self.old_year.pk,"start_date":str(self.yesterday)})
        self.assertEqual(response.context["active_count"],0)
        self.assertEqual(response.context["time_in_count"],1)
        self.assertContains(response,self.old_student.lrn)

    def test_record_filters_follow_saved_section_after_transfer(self):
        Student.objects.filter(pk=self.student.pk).update(section=self.other_section)
        response=self.client.get(self.url(),{"section":self.section.pk})
        rows=response.context["record_page"].object_list
        saved=next(item for item in rows if item["record"])
        self.assertEqual(saved["section"],self.section)
        self.assertContains(response,self.student.lrn)
        self.assertEqual(AttendanceRecord.objects.get(pk=self.record.pk).section,self.section)

    def test_invalid_filters_do_not_show_data_or_allow_exports(self):
        invalid=[{"start_date":"not-a-date"},{"start_date":str(self.today+timedelta(days=1))},
                 {"start_date":str(self.today),"end_date":str(self.yesterday)},
                 {"start_date":str(self.today-timedelta(days=367)),"end_date":str(self.today)},
                 {"school_year":self.old_year.pk,"section":self.section.pk},
                 {"grade":self.other_grade.pk,"section":self.section.pk},
                 {"section":"9999999999999999999"},{"school_year":"invalid"},{"q":"x"*151}]
        for query in invalid:
            with self.subTest(query=query):
                response=self.client.get(self.url(),query)
                self.assertTrue(response.context["filter_form"].errors)
                self.assertEqual(response.context["record_page"].paginator.count,0)
                self.assertNotContains(response,self.student.lrn)
                self.assertEqual(self.client.get(self.url("principal_attendance_export"),query).status_code,400)
                self.assertEqual(self.client.get(self.url("principal_attendance_live"),query).status_code,400)

    def test_no_active_year_falls_back_to_explicit_all_years(self):
        SchoolYear.objects.update(is_active=False)
        self.assertEqual(self.client.get(self.url()).status_code,200)
        response=self.client.get(self.url(),{"school_year":"","start_date":str(self.yesterday)})
        self.assertEqual(response.context["time_in_count"],2)

    def test_export_is_actual_filtered_philippine_time_and_formula_safe(self):
        Student.objects.filter(pk=self.student.pk).update(last_name="=Danger")
        response=self.client.get(self.url("principal_attendance_export"),{"q":self.student.lrn})
        rows=list(csv.reader(io.StringIO(response.content.decode("utf-8-sig"))))
        self.assertEqual(len(rows),2)
        self.assertTrue(rows[1][5].startswith("'=Danger"))
        self.assertIn("08:00:00+08:00",rows[1][6])
        self.assertEqual(rows[1][-1],"Completed")
        self.assertIn("no-store",response["Cache-Control"])

    def test_history_is_scoped_to_attendance_record_and_read_only(self):
        from types import SimpleNamespace
        req=SimpleNamespace(user=self.teacher)
        _log(req,self.record,message="Updated QR time-in; previous time-in retained.")
        _log(req,self.student,message="Unrelated student action")
        response=self.client.get(self.url("principal_attendance_history",self.record.pk))
        self.assertContains(response,"previous time-in retained")
        self.assertNotContains(response,"Unrelated student action")
        self.assertEqual(self.client.get(self.url("principal_attendance_history",999999)).status_code,404)

    def test_teacher_guidance_and_ict_cannot_access_principal_endpoints(self):
        paths=[self.url("principal_attendance_export"),self.url("principal_attendance_live"),self.url("principal_attendance_history",self.record.pk)]
        for user in [self.teacher,self.guidance,self.ict]:
            self.client.force_login(user)
            for path in paths:
                self.assertEqual(self.client.get(path).status_code,403)
                self.assertEqual(self.client.post(path,{}).status_code,403)
        self.client.logout()
        for path in paths:self.assertEqual(self.client.get(path).status_code,302)

    def test_superuser_is_supported_regardless_of_business_role_field(self):
        self.client.force_login(self.superuser)
        self.assertTemplateUsed(self.client.get(self.url()),"eduguard/principal_attendance.html")
        self.assertEqual(self.client.get(self.url("principal_attendance_export")).status_code,200)

    def test_all_principal_attendance_endpoints_reject_writes(self):
        for path in [self.url(),self.url("principal_attendance_export"),self.url("principal_attendance_live"),self.url("principal_attendance_history",self.record.pk)]:
            self.assertEqual(self.client.post(path,{}).status_code,405)

    def test_views_exports_and_history_never_change_attendance_or_qr_records(self):
        before=list(AttendanceRecord.objects.order_by("pk").values())
        logs=LogEntry.objects.count()
        for path in [self.url(),self.url("principal_attendance_export"),self.url("principal_attendance_live"),self.url("principal_attendance_history",self.record.pk)]:self.client.get(path)
        self.assertEqual(before,list(AttendanceRecord.objects.order_by("pk").values()))
        self.assertEqual(logs,LogEntry.objects.count())
        self.assertFalse(StudentAttendanceQR.objects.exists())

    def test_pagination_preserves_filters_and_live_page(self):
        Student.objects.bulk_create([Student(lrn=f"98765432{i:04}",first_name=f"Person {i}",last_name="Learner",section=self.section) for i in range(32)])
        query={"q":"Learner","page":"2","start_date":str(self.today),"end_date":str(self.today)}
        response=self.client.get(self.url(),query)
        self.assertEqual(response.context["record_page"].number,2)
        self.assertIn("q=Learner",response.context["filter_query"])
        self.assertIn("page=2",response.context["page_query"])
        self.assertIn("Page 2 of 2",self.client.get(self.url("principal_attendance_live"),query).json()["html"])

    def test_legacy_scan_does_not_bypass_designated_gate_operator_permission(self):
        credential=StudentAttendanceQR.objects.create(student=self.unscanned,created_by=self.teacher)
        data={"qr":f"EDUGUARD-STUDENT:{credential.token}","section":self.section.pk,"date":str(self.today),"action":"time_in"}
        self.assertEqual(self.client.post(self.url("attendance_scan"),json.dumps(data),content_type="application/json").status_code,403)
        self.client.force_login(self.teacher)
        self.assertTemplateUsed(self.client.get(self.url()),"eduguard/teacher_attendance.html")
        self.assertEqual(self.client.post(self.url("attendance_scan"),json.dumps(data),content_type="application/json").status_code,403)
        self.client.force_login(self.principal)
        response=self.client.get(self.url(),{"q":self.unscanned.lrn})
        self.assertEqual(response.context["time_in_count"],0)
        self.assertEqual(response.context["fourth_count"],1)

    def test_guidance_attendance_uses_assigned_records_without_samples(self):
        self.client.force_login(self.guidance)
        response=self.client.get(self.url())
        self.assertTemplateUsed(response,"eduguard/guidance_attendance.html")
        self.assertContains(response,"No assigned learners match these filters.")
        self.assertNotContains(response,'1,248')
