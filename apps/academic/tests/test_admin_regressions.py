"""Principal/ICT validation regressions; all writes use the isolated test DB."""
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest.mock import patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..account_forms import AccountPasswordForm
from ..lesson_forms import LessonPlanScheduleForm
from ..models import ClassSection, GradeLevel, LessonPlanSchedule, SchoolYear, Subject, TeachingAssignment


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   SESSION_ENGINE="django.contrib.sessions.backends.signed_cookies",
                   PASSWORD_HASHERS=["django.contrib.auth.hashers.MD5PasswordHasher"])
class AdminBackendRegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.principal = users.objects.create_user(username="audit_principal", role="ADMIN", email="principal@example.test")
        cls.ict = users.objects.create_user(username="audit_ict", role="ICT", email="ict@example.test")
        cls.teacher = users.objects.create_user(username="audit_teacher", role="TEACHER", email="teacher@example.test")
        cls.year = SchoolYear.objects.create(name="2030-2031", is_active=True)
        cls.grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="Audit", school_year=cls.year, grade_level=cls.grade, adviser=cls.teacher)
        cls.subject = Subject.objects.create(code="MATH", name="Mathematics")
        cls.subject.grade_levels.add(cls.grade)

    def setUp(self):
        self.client.force_login(self.principal)
        self.now = datetime(2030, 11, 10, 4, 30, 20, tzinfo=dt_timezone.utc)  # 12:30 PM Manila

    def schedule_data(self, **overrides):
        data = {"title": "TEST - Week 2 Mathematics", "section": self.section.pk,
                "subject": "Mathematics", "coverage": "Week 2", "teachers": [self.teacher.pk],
                "deadline": "2030-11-11T17:00"}
        data.update(overrides)
        return data

    def test_past_date_past_time_and_current_minute_rejected_without_js(self):
        with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now):
            for deadline in ["2030-11-09T17:00", "2030-11-10T12:29", "2030-11-10T12:30", "2030-11-11"]:
                with self.subTest(deadline=deadline):
                    response = self.client.post(reverse("academic:lesson_schedule_create"), self.schedule_data(deadline=deadline))
                    self.assertEqual(response.status_code, 200)
                    self.assertIn("deadline", response.context["form"].errors)
        self.assertFalse(LessonPlanSchedule.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def test_exact_now_rejected_and_next_minute_allowed_in_philippine_time(self):
        with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now):
            form = LessonPlanScheduleForm(data=self.schedule_data(deadline="2030-11-10T12:30:20"))
            self.assertFalse(form.is_valid())
            self.assertIn("deadline", form.errors)
            response = self.client.post(reverse("academic:lesson_schedule_create"), self.schedule_data(deadline="2030-11-10T12:31"))
            self.assertEqual(response.status_code, 302)
        schedule = LessonPlanSchedule.objects.get()
        self.assertEqual(schedule.deadline, datetime(2030, 11, 10, 4, 31, tzinfo=dt_timezone.utc))
        self.assertEqual(schedule.assignments.get().teacher, self.teacher)

    def test_picker_minimum_uses_server_manila_time(self):
        with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now):
            response = self.client.get(reverse("academic:lesson_schedule_create"))
        self.assertContains(response, 'min="2030-11-10T12:31"')
        self.assertContains(response, 'data-server-now="' + str(int(self.now.timestamp() * 1000)) + '"')
        self.assertContains(response, "lesson_schedule_form.js?v=2")

    def test_deadline_expiring_between_validation_and_publish_is_rejected(self):
        original_clean = LessonPlanScheduleForm.clean_deadline
        with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now) as clock:
            def expires_during_validation(form):
                value = original_clean(form)
                clock.return_value = value + timedelta(seconds=1)
                return value
            with patch.object(LessonPlanScheduleForm, "clean_deadline", expires_during_validation):
                response = self.client.post(reverse("academic:lesson_schedule_create"), self.schedule_data())
        self.assertEqual(response.status_code, 200)
        self.assertIn("deadline", response.context["form"].errors)
        self.assertFalse(LessonPlanSchedule.objects.exists())
        self.assertFalse(LogEntry.objects.exists())

    def make_schedule(self, deadline):
        schedule = LessonPlanSchedule.objects.create(title="Original", section=self.section, subject="Mathematics",
                                                     coverage="Week 2", deadline=deadline, created_by=self.principal)
        schedule.assignments.create(teacher=self.teacher)
        return schedule

    def edit_schedule(self, schedule, **overrides):
        data = self.schedule_data(title=schedule.title, deadline=timezone.localtime(schedule.deadline).strftime("%Y-%m-%dT%H:%M"),
                                  version=schedule.version, reason="Corrected title.")
        data.update(overrides)
        return self.client.post(reverse("academic:lesson_schedule_edit", args=[schedule.pk]), data)

    def test_existing_expired_deadline_keeps_original_seconds_when_title_changes(self):
        original = self.now - timedelta(days=1, microseconds=123)
        schedule = self.make_schedule(original)
        with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now):
            response = self.edit_schedule(schedule, title="Corrected title")
        self.assertEqual(response.status_code, 302)
        schedule.refresh_from_db()
        self.assertEqual(schedule.deadline, original)
        self.assertEqual(schedule.title, "Corrected title")
        self.assertEqual(schedule.changes.count(), 1)

    def test_noop_deadline_edit_does_not_truncate_seconds_or_create_audit(self):
        for deadline in [self.now - timedelta(days=1), self.now + timedelta(days=2)]:
            schedule = self.make_schedule(deadline)
            with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now):
                self.assertEqual(self.edit_schedule(schedule).status_code, 302)
            schedule.refresh_from_db()
            self.assertEqual(schedule.deadline, deadline)
            self.assertEqual(schedule.version, 1)
            self.assertFalse(schedule.changes.exists())

    def test_edit_cannot_replace_expired_deadline_with_another_past_deadline(self):
        original = self.now - timedelta(days=2)
        schedule = self.make_schedule(original)
        with patch("apps.academic.lesson_forms.timezone.now", return_value=self.now):
            response = self.edit_schedule(schedule, deadline="2030-11-09T17:00")
        self.assertIn("deadline", response.context["form"].errors)
        schedule.refresh_from_db()
        self.assertEqual(schedule.deadline, original)
        self.assertFalse(schedule.changes.exists())

    def test_ict_cannot_publish_schedule_even_with_valid_future_deadline(self):
        self.client.force_login(self.ict)
        self.assertEqual(self.client.post(reverse("academic:lesson_schedule_create"), self.schedule_data()).status_code, 403)
        self.assertFalse(LessonPlanSchedule.objects.exists())

    def account_data(self, **overrides):
        data = {"username": self.teacher.username, "first_name": "Changed", "last_name": "Teacher",
                "email": self.teacher.email, "role": "TEACHER", "is_active": "on"}
        data.update(overrides)
        return data

    def test_duplicate_account_edit_returns_form_error_and_rolls_back_for_both_admins(self):
        url = reverse("academic:admin_account_edit", args=[self.teacher.pk])
        for actor in [self.principal, self.ict]:
            self.client.force_login(actor)
            with patch("apps.academic.account_views.AccountEditForm.save", side_effect=IntegrityError("simulated conflict")):
                response = self.client.post(url, self.account_data())
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context["form"].non_field_errors())
            self.teacher.refresh_from_db()
            self.assertEqual(self.teacher.first_name, "")

    def test_account_audit_failure_rolls_back_profile_and_returns_form_error(self):
        with patch("apps.academic.account_views._log", side_effect=IntegrityError("simulated audit failure")):
            response = self.client.post(reverse("academic:admin_account_edit", args=[self.teacher.pk]), self.account_data())
        self.assertEqual(response.status_code, 200)
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.first_name, "")
        self.assertFalse(LogEntry.objects.exists())

    def test_password_save_cannot_restore_stale_profile_role_or_active_status(self):
        stale_user = get_user_model().objects.get(pk=self.teacher.pk)
        form = AccountPasswordForm(stale_user, {"new_password1": "CorrectHorseBattery!2030", "new_password2": "CorrectHorseBattery!2030"})
        self.assertTrue(form.is_valid(), form.errors)
        get_user_model().objects.filter(pk=self.teacher.pk).update(first_name="Latest profile", email="latest@example.test", role="GUIDANCE", is_active=False)
        form.save()
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.first_name, "Latest profile")
        self.assertEqual(self.teacher.email, "latest@example.test")
        self.assertEqual(self.teacher.role, "GUIDANCE")
        self.assertFalse(self.teacher.is_active)
        self.assertTrue(self.teacher.check_password("CorrectHorseBattery!2030"))

    def test_password_commit_false_does_not_write_to_database(self):
        before = self.teacher.password
        form = AccountPasswordForm(self.teacher, {"new_password1": "CorrectHorseBattery!2030", "new_password2": "CorrectHorseBattery!2030"})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertTrue(form.save(commit=False).check_password("CorrectHorseBattery!2030"))
        self.teacher.refresh_from_db()
        self.assertEqual(self.teacher.password, before)

    def test_active_assignment_rejects_inactive_subject_but_can_be_saved_inactive(self):
        self.subject.is_active = False
        self.subject.save(update_fields=["is_active"])
        for actor in [self.principal, self.ict]:
            self.client.force_login(actor)
            data = {"teacher": self.teacher.pk, "subject": self.subject.pk, "section": self.section.pk, "is_active": "on"}
            response = self.client.post(reverse("academic:school_setup_add", args=["teaching-assignments"]), data)
            self.assertIn("subject", response.context["form"].errors)
        self.assertFalse(TeachingAssignment.objects.exists())
        data["is_active"] = ""
        self.assertEqual(self.client.post(reverse("academic:school_setup_add", args=["teaching-assignments"]), data).status_code, 302)
        self.assertFalse(TeachingAssignment.objects.get().is_active)

    def test_student_lrn_rejects_unicode_digits_for_both_admins(self):
        for actor in [self.principal, self.ict]:
            self.client.force_login(actor)
            response = self.client.post(reverse("academic:school_setup_add", args=["students"]), {
                "lrn": "１２３４５６７８９０１２", "first_name": "Test", "last_name": "Student", "status": "ACTIVE",
            })
            self.assertIn("lrn", response.context["form"].errors)

    def test_forged_large_foreign_keys_return_form_errors_instead_of_crashing(self):
        for field in ["section", "teachers"]:
            data = self.schedule_data(**{field: ["9999999999999999999"] if field == "teachers" else "9999999999999999999"})
            response = self.client.post(reverse("academic:lesson_schedule_create"), data)
            self.assertEqual(response.status_code, 200)
            self.assertIn(field, response.context["form"].errors)

    def test_admin_dates_follow_manila_day_at_utc_boundary(self):
        with patch("django.utils.timezone.now", return_value=datetime(2030, 11, 10, 17, 0, tzinfo=dt_timezone.utc)):
            response = self.client.get(reverse("academic:administration"))
        self.assertEqual(str(response.context["today"]), "2030-11-11")
