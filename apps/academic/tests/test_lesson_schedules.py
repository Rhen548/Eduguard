from datetime import timedelta
from unittest.mock import patch
from tempfile import TemporaryDirectory

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.utils.formats import date_format

from ..lesson_forms import LessonPlanScheduleForm
from ..models import (ClassSection, GradeLevel, LessonPlan, LessonPlanSchedule,
                     LessonPlanScheduleAssignment, LessonPlanScheduleChange, SchoolYear, Subject, TeachingAssignment)


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class LessonScheduleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.admin = users.objects.create_user(username="schedule_admin", role="ADMIN")
        cls.teacher = users.objects.create_user(username="schedule_teacher", role="TEACHER")
        cls.other = users.objects.create_user(username="schedule_other", role="TEACHER")
        cls.outsider = users.objects.create_user(username="schedule_outsider", role="TEACHER")
        cls.guidance = users.objects.create_user(username="schedule_guidance", role="GUIDANCE")
        year = SchoolYear.objects.create(name="2026-2027", is_active=True)
        grade = GradeLevel.objects.create(name="Grade 7", level_order=7, department="JHS")
        cls.section = ClassSection.objects.create(name="One", grade_level=grade, school_year=year, adviser=cls.teacher)
        subject = Subject.objects.create(code="MATH", name="Mathematics")
        TeachingAssignment.objects.create(teacher=cls.other, subject=subject, section=cls.section)

    def setUp(self):
        media = TemporaryDirectory()
        self.addCleanup(media.cleanup)
        override = override_settings(MEDIA_ROOT=media.name)
        override.enable()
        self.addCleanup(override.disable)
        self.schedule = LessonPlanSchedule.objects.create(
            title="Week 1 mathematics", subject="Mathematics", coverage="Week 1", section=self.section,
            deadline=(timezone.now() + timedelta(days=2)).replace(second=0, microsecond=0), created_by=self.admin,
        )
        self.assignment = LessonPlanScheduleAssignment.objects.create(schedule=self.schedule, teacher=self.teacher)
        self.other_assignment = LessonPlanScheduleAssignment.objects.create(schedule=self.schedule, teacher=self.other)
        self.client.force_login(self.teacher)

    def url(self, name="lesson_schedule_detail"):
        return reverse("academic:" + name, args=[self.schedule.pk])

    def upload(self, **overrides):
        data = {"title": "My lesson", "subject": "Mathematics", "coverage": "Week 1",
                "section": self.section.pk, "schedule_assignment": self.assignment.pk,
                "schedule_version": self.schedule.version,
                "file": SimpleUploadedFile("lesson.pdf", b"%PDF-1.4\nLesson document")}
        data.update(overrides)
        return self.client.post(reverse("academic:lesson_plan_upload"), data)

    def form_data(self, **overrides):
        data = {"title": "Next week", "subject": "Mathematics", "coverage": "Week 2",
                "section": self.section.pk, "teachers": [self.teacher.pk, self.other.pk],
                "deadline": (timezone.localtime() + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")}
        data.update(overrides)
        return data

    def edit_data(self, **overrides):
        self.schedule.refresh_from_db()
        data = {"title": self.schedule.title, "section": self.schedule.section_id,
                "subject": self.schedule.subject, "coverage": self.schedule.coverage,
                "deadline": timezone.localtime(self.schedule.deadline).strftime("%Y-%m-%dT%H:%M"),
                "teachers": list(self.schedule.assignments.filter(is_required=True).values_list("teacher_id", flat=True)),
                "reason": "Extended submission deadline.", "version": self.schedule.version}
        data.update(overrides)
        return data

    def edit(self, **overrides):
        self.client.force_login(self.admin)
        return self.client.post(self.url("lesson_schedule_edit"), self.edit_data(**overrides))

    def cancel(self, **overrides):
        self.client.force_login(self.admin)
        self.schedule.refresh_from_db()
        data = {"reason": "Duplicate schedule; use the updated Week 1 schedule.", "version": self.schedule.version}
        data.update(overrides)
        return self.client.post(self.url("lesson_schedule_cancel"), data)

    def test_admin_publishes_schedule_with_fixed_teacher_roster(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse("academic:lesson_schedule_create"), self.form_data())
        self.assertEqual(response.status_code, 302)
        schedule = LessonPlanSchedule.objects.get(title="Next week")
        self.assertEqual(set(schedule.assignments.values_list("teacher_id", flat=True)), {self.teacher.pk, self.other.pk})
        self.assertEqual(schedule.created_by, self.admin)
        self.assertEqual(timezone.localtime(schedule.deadline).hour, (timezone.localtime() + timedelta(days=3)).hour)

    def test_create_requires_admin_and_guidance_is_denied_all_schedule_views(self):
        create = reverse("academic:lesson_schedule_create")
        self.assertEqual(self.client.get(create).status_code, 403)
        self.assertEqual(self.client.post(create, self.form_data()).status_code, 403)
        self.client.force_login(self.guidance)
        for url in [create, reverse("academic:lesson_schedules"), self.url(), self.url("lesson_schedule_export")]:
            self.assertEqual(self.client.get(url).status_code, 403)
        self.assertEqual(LessonPlanSchedule.objects.count(), 1)

    def test_teacher_sees_only_own_assignment_and_unassigned_teacher_gets_404(self):
        response = self.client.get(self.url())
        self.assertContains(response, self.teacher.username)
        self.assertNotContains(response, self.other.username)
        csv = self.client.get(self.url("lesson_schedule_export"))
        self.assertContains(csv, self.teacher.username)
        self.assertNotContains(csv, self.other.username)
        self.client.force_login(self.outsider)
        self.assertEqual(self.client.get(self.url()).status_code, 404)
        self.assertEqual(self.client.get(self.url("lesson_schedule_export")).status_code, 404)
        self.assertNotContains(self.client.get(reverse("academic:lesson_schedules")), self.schedule.title)

    def test_schedule_rejects_unassigned_inactive_or_non_teacher_recipients(self):
        for teacher in [self.outsider, self.admin, self.guidance]:
            form = LessonPlanScheduleForm(data=self.form_data(teachers=[teacher.pk]))
            self.assertFalse(form.is_valid())
            self.assertIn("teachers", form.errors)
        self.teacher.is_active = False
        self.teacher.save(update_fields=["is_active"])
        self.assertFalse(LessonPlanScheduleForm(data=self.form_data(teachers=[self.teacher.pk])).is_valid())

    def test_past_deadline_and_inactive_year_rejected(self):
        form = LessonPlanScheduleForm(data=self.form_data(deadline="2000-01-01T09:00"))
        self.assertFalse(form.is_valid())
        self.assertIn("deadline", form.errors)
        SchoolYear.objects.update(is_active=False)
        form = LessonPlanScheduleForm(data=self.form_data())
        self.assertFalse(form.is_valid())
        self.assertIn("section", form.errors)

    def test_pending_missing_and_deadline_boundary(self):
        self.assertEqual(self.assignment.timing_status(self.schedule.deadline), "Pending")
        self.assertEqual(self.assignment.timing_status(self.schedule.deadline + timedelta(microseconds=1)), "Missing")
        LessonPlanSchedule.objects.filter(pk=self.schedule.pk).update(deadline=timezone.now() - timedelta(seconds=1))
        self.assertContains(self.client.get(self.url()), "Missing")

    def test_upload_prefills_schedule_and_counts_first_upload(self):
        response = self.client.get(reverse("academic:lesson_plan_upload"), {"assignment": self.assignment.pk})
        self.assertEqual(response.context["form"].initial["section"], self.section.pk)
        self.assertEqual(self.upload().status_code, 302)
        plan = LessonPlan.objects.get()
        self.assertEqual(plan.schedule_assignment, self.assignment)
        self.assertEqual(LessonPlanScheduleAssignment.objects.get(pk=self.assignment.pk).timing_status(), "On Time")
        self.assertContains(self.client.get(self.url()), "On Time")
        self.assertContains(self.client.get(reverse("academic:lesson_plan_detail", args=[plan.pk])), self.schedule.title)

    def test_late_upload_clears_missing_and_revisions_do_not_change_original_timing(self):
        LessonPlanSchedule.objects.filter(pk=self.schedule.pk).update(deadline=timezone.now() - timedelta(days=1))
        self.assertEqual(self.upload().status_code, 302)
        assignment = LessonPlanScheduleAssignment.objects.select_related("schedule", "submission").get(pk=self.assignment.pk)
        self.assertEqual(assignment.timing_status(), "Late")
        plan = assignment.submission
        LessonPlan.objects.filter(pk=plan.pk).update(submitted_at=assignment.schedule.deadline, last_submitted_at=timezone.now())
        self.assertEqual(LessonPlanScheduleAssignment.objects.get(pk=assignment.pk).timing_status(), "On Time")

    def test_cannot_submit_for_other_teacher_or_wrong_schedule_metadata(self):
        for overrides in [{"schedule_assignment": self.other_assignment.pk}, {"subject": "Science"}, {"coverage": "Week 3"}]:
            self.assertEqual(self.upload(**overrides).status_code, 200)
            self.assertFalse(LessonPlan.objects.exists())

    def test_duplicate_upload_rejected_and_one_to_one_enforced(self):
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(self.upload().status_code, 200)
        self.assertEqual(LessonPlan.objects.count(), 1)
        plan = LessonPlan.objects.get()
        plan.pk = None
        with self.assertRaises(IntegrityError), transaction.atomic():
            plan.save(force_insert=True)

    def test_unscheduled_upload_remains_supported_and_does_not_satisfy_schedule(self):
        self.assertEqual(self.upload(schedule_assignment="").status_code, 302)
        self.assertIsNone(LessonPlan.objects.get().schedule_assignment)
        self.assertEqual(self.assignment.timing_status(), "Pending")

    def test_existing_schedule_visible_after_assignment_change_but_upload_blocked(self):
        ClassSection.objects.filter(pk=self.section.pk).update(adviser=None)
        self.assertEqual(self.client.get(self.url()).status_code, 200)
        self.assertNotContains(self.client.get(self.url()), "?assignment=")
        self.assertEqual(self.upload().status_code, 200)
        self.assertFalse(LessonPlan.objects.exists())

    def test_admin_sees_all_recipients_and_csv_escapes_formulas(self):
        self.client.force_login(self.admin)
        response = self.client.get(self.url())
        self.assertContains(response, self.teacher.username)
        self.assertContains(response, self.other.username)
        self.schedule.title = "=1+1"
        self.schedule.save(update_fields=["title"])
        self.assertContains(self.client.get(self.url("lesson_schedule_export")), "'=1+1")

    def test_anonymous_access_redirects_to_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url()).status_code, 302)

    def test_publication_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.admin)
        response = client.post(reverse("academic:lesson_schedule_create"), self.form_data())
        self.assertEqual(response.status_code, 403)
        self.assertEqual(LessonPlanSchedule.objects.count(), 1)

    def test_wrong_section_and_archived_school_year_cannot_satisfy_schedule(self):
        second_section = ClassSection.objects.create(
            name="Two", grade_level=self.section.grade_level,
            school_year=self.section.school_year, adviser=self.teacher,
        )
        response = self.upload(section=second_section.pk)
        self.assertIn("section", response.context["form"].errors)
        SchoolYear.objects.update(is_active=False)
        response = self.upload()
        self.assertIn("schedule_assignment", response.context["form"].errors)
        self.assertFalse(LessonPlan.objects.exists())

    def test_deadline_requires_time_not_just_future_date(self):
        date_only = (timezone.localtime() + timedelta(days=3)).strftime("%Y-%m-%d")
        form = LessonPlanScheduleForm(data=self.form_data(deadline=date_only))
        self.assertFalse(form.is_valid())
        self.assertIn("deadline", form.errors)

    def test_teacher_filter_data_matches_section_assignments(self):
        self.client.force_login(self.admin)
        response = self.client.get(reverse("academic:lesson_schedule_create"))
        mapping = response.context["teacher_sections"]
        self.assertEqual(mapping[str(self.teacher.pk)], [self.section.pk])
        self.assertEqual(mapping[str(self.other.pk)], [self.section.pk])
        self.assertEqual(mapping[str(self.outsider.pk)], [])
        self.assertNotIn(str(self.guidance.pk), mapping)
        self.assertContains(response, 'type="checkbox"')
        self.assertNotContains(response, 'multiple="multiple"')

    def test_edit_deadline_records_reason_previous_details_and_activity(self):
        before = self.schedule.deadline
        new_deadline = (timezone.localtime(before) + timedelta(days=3)).strftime("%Y-%m-%dT%H:%M")
        self.assertEqual(self.edit(deadline=new_deadline).status_code, 302)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.version, 2)
        self.assertGreater(self.schedule.deadline, before)
        change = self.schedule.changes.get()
        self.assertEqual(change.action, "EDIT")
        self.assertEqual(change.reason, "Extended submission deadline.")
        self.assertEqual(change.before["deadline"], timezone.localtime(before).isoformat())
        self.assertEqual(change.after["deadline"], timezone.localtime(self.schedule.deadline).isoformat())
        self.assertContains(self.client.get(self.url()), "Extended submission deadline.")
        self.assertContains(self.client.get(self.url()), date_format(timezone.localtime(before), "M d, Y g:i A"))

    def test_edit_requires_reason_and_rejects_stale_version(self):
        response = self.edit(title="New title", reason="   ")
        self.assertIn("reason", response.context["form"].errors)
        old = self.edit_data(title="Stale title")
        self.assertEqual(self.edit(title="Saved title").status_code, 302)
        response = self.client.post(self.url("lesson_schedule_edit"), old)
        self.assertTrue(response.context["form"].non_field_errors())
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.title, "Saved title")
        self.assertEqual(self.schedule.changes.count(), 1)

    def test_noop_edit_does_not_add_history_or_change_version(self):
        self.assertEqual(self.edit().status_code, 302)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.version, 1)
        self.assertFalse(self.schedule.changes.exists())

    def test_edit_cannot_remove_submitted_teacher_or_move_section_or_subject(self):
        self.assertEqual(self.upload().status_code, 302)
        section = ClassSection.objects.create(name="Two", grade_level=self.section.grade_level,
                                             school_year=self.section.school_year, adviser=self.teacher)
        for overrides, field in [({"teachers": [self.other.pk]}, "teachers"),
                                 ({"section": section.pk, "teachers": [self.teacher.pk]}, "section"),
                                 ({"subject": "Science"}, "subject")]:
            response = self.edit(**overrides)
            self.assertIn(field, response.context["form"].errors)
        self.schedule.refresh_from_db()
        self.assertEqual(self.schedule.section_id, self.section.pk)
        self.assertEqual(self.schedule.subject, "Mathematics")
        self.assertEqual(LessonPlan.objects.count(), 1)
        self.assertFalse(self.schedule.changes.exists())

    def test_unsubmitted_teacher_removal_is_retained_as_history_and_blocks_upload(self):
        self.assertEqual(self.edit(teachers=[self.other.pk]).status_code, 302)
        self.assignment.refresh_from_db()
        self.assertFalse(self.assignment.is_required)
        self.assertEqual(self.assignment.timing_status(), "Removed")
        self.client.force_login(self.teacher)
        self.assertContains(self.client.get(self.url()), "No submission required")
        self.assertEqual(self.upload().status_code, 200)
        self.assertFalse(LessonPlan.objects.exists())
        self.assertEqual(self.edit(teachers=[self.teacher.pk, self.other.pk]).status_code, 302)
        self.assignment.refresh_from_db()
        self.assertTrue(self.assignment.is_required)
        self.assertEqual(LessonPlanScheduleAssignment.objects.count(), 2)

    def test_cancellation_retains_documents_and_reviews_but_blocks_revisions(self):
        self.upload()
        plan = LessonPlan.objects.get()
        original_file = plan.file.name
        LessonPlan.objects.filter(pk=plan.pk).update(status="NEEDS_REVISION", review_comments="Add examples.")
        self.assertEqual(self.cancel().status_code, 302)
        self.schedule.refresh_from_db()
        self.assertTrue(self.schedule.is_cancelled)
        self.assertEqual(self.schedule.cancelled_by, self.admin)
        self.assertEqual(self.schedule.changes.get().action, "CANCEL")
        plan.refresh_from_db()
        self.assertEqual(plan.file.name, original_file)
        self.assertEqual(plan.review_comments, "Add examples.")
        self.assertTrue(plan.file.storage.exists(plan.file.name))
        self.assertEqual(plan.versions.count(), 1)
        self.client.force_login(self.teacher)
        response = self.client.get(self.url())
        self.assertContains(response, "Cancelled schedule")
        self.assertEqual(dict(response.context["counts"]), {"Pending": 0, "On Time": 0, "Late": 0, "Missing": 0})
        self.assertEqual(self.client.get(reverse("academic:lesson_plan_revision", args=[plan.pk])).status_code, 400)
        self.assertEqual(self.client.get(reverse("academic:lesson_plan_detail", args=[plan.pk])).status_code, 200)
        response = self.client.get(reverse("academic:lesson_plan_download", args=[plan.pk]))
        self.assertEqual(response.status_code, 200)
        response.close()

    def test_cancellation_requires_reason_and_current_version_and_is_idempotent(self):
        self.assertIn("reason", self.cancel(reason="").context["form"].errors)
        self.assertTrue(self.cancel(version=9).context["form"].non_field_errors())
        self.assertEqual(self.cancel().status_code, 302)
        self.assertEqual(self.cancel().status_code, 302)
        self.assertEqual(self.schedule.changes.count(), 1)
        self.assertEqual(self.edit(title="Cannot edit").status_code, 302)
        self.schedule.refresh_from_db()
        self.assertNotEqual(self.schedule.title, "Cannot edit")

    def test_cancelled_schedule_rejects_new_upload_and_csv_marks_cancelled(self):
        self.cancel()
        self.client.force_login(self.other)
        response = self.upload(schedule_assignment=self.other_assignment.pk)
        self.assertIn("schedule_assignment", response.context["form"].errors)
        self.assertFalse(LessonPlan.objects.exists())
        self.assertContains(self.client.get(self.url("lesson_schedule_export")), "Cancelled")

    def test_stale_scheduled_upload_rejected_after_deadline_change(self):
        old_version = self.schedule.version
        self.edit(title="Updated schedule")
        self.client.force_login(self.teacher)
        self.assertIn("schedule_assignment", self.upload(schedule_version=old_version).context["form"].errors)
        self.assertFalse(LessonPlan.objects.exists())

    def test_edit_and_cancel_permissions_csrf_and_get_safety(self):
        urls = [self.url("lesson_schedule_edit"), self.url("lesson_schedule_cancel")]
        for user in [self.teacher, self.guidance]:
            self.client.force_login(user)
            for url in urls:
                self.assertEqual(self.client.get(url).status_code, 403)
                self.assertEqual(self.client.post(url, {}).status_code, 403)
        self.client.force_login(self.admin)
        for url in urls:
            self.assertEqual(self.client.get(url).status_code, 200)
        self.schedule.refresh_from_db()
        self.assertFalse(self.schedule.is_cancelled)
        self.assertFalse(self.schedule.changes.exists())
        protected = Client(enforce_csrf_checks=True)
        protected.force_login(self.admin)
        for url in urls:
            self.assertEqual(protected.post(url, {}).status_code, 403)

    def test_deadline_extension_recomputes_timing_without_rewriting_submission(self):
        self.upload()
        plan = LessonPlan.objects.get()
        submitted = plan.submitted_at
        LessonPlanSchedule.objects.filter(pk=self.schedule.pk).update(deadline=submitted - timedelta(minutes=1))
        self.assertEqual(LessonPlanScheduleAssignment.objects.get(pk=self.assignment.pk).timing_status(), "Late")
        self.edit(deadline=(timezone.localtime() + timedelta(days=4)).strftime("%Y-%m-%dT%H:%M"))
        self.assertEqual(LessonPlanScheduleAssignment.objects.get(pk=self.assignment.pk).timing_status(), "On Time")
        plan.refresh_from_db()
        self.assertEqual(plan.submitted_at, submitted)

    def test_failed_change_history_rolls_back_schedule_and_teacher_roster(self):
        with patch("apps.academic.lesson_schedule_views.LessonPlanScheduleChange.objects.create", side_effect=IntegrityError("simulated history failure")):
            with self.assertRaises(IntegrityError):
                self.edit(title="Must roll back", teachers=[self.other.pk])
        self.schedule.refresh_from_db()
        self.assignment.refresh_from_db()
        self.assertEqual(self.schedule.version, 1)
        self.assertEqual(self.schedule.title, "Week 1 mathematics")
        self.assertTrue(self.assignment.is_required)

    def test_inactive_existing_teacher_is_preserved_during_deadline_edit(self):
        self.teacher.is_active = False
        self.teacher.save(update_fields=["is_active"])
        self.assertEqual(self.edit(title="Updated title").status_code, 302)
        self.assignment.refresh_from_db()
        self.assertTrue(self.assignment.is_required)
        self.assertEqual(self.schedule.changes.count(), 1)

    def test_schedule_history_is_admin_only_and_hidden_version_has_no_visible_label(self):
        self.edit(title="Updated title", reason="Internal audit reason")
        response = self.client.get(self.url("lesson_schedule_edit"))
        self.assertContains(response, 'type="hidden" name="version"')
        self.assertNotContains(response, 'for="id_version"')
        self.client.force_login(self.teacher)
        response = self.client.get(self.url())
        self.assertNotContains(response, "Internal audit reason")
        self.assertNotContains(response, "Schedule change history")

    def test_monitoring_missing_filter_and_csv_match_actual_assignments(self):
        self.schedule.deadline=timezone.now()-timedelta(days=1);self.schedule.save()
        self.client.force_login(self.admin)
        response=self.client.get(reverse('academic:lesson_schedules'),{'timing':'Missing'})
        self.assertEqual(response.context['schedule_page'].paginator.count,1)
        exported=self.client.get(reverse('academic:lesson_schedule_report_export'),{'timing':'Missing'}).content.decode('utf-8-sig')
        self.assertIn('Missing',exported)
        self.assertIn(self.teacher.username,exported)
        self.assertIn(self.other.username,exported)
        self.client.force_login(self.teacher)
        exported=self.client.get(reverse('academic:lesson_schedule_report_export'),{'timing':'Missing'}).content.decode('utf-8-sig')
        self.assertIn(self.teacher.username,exported);self.assertNotIn(self.other.username,exported)

    def test_monitoring_invalid_filters_and_technical_roles_cannot_export(self):
        self.client.force_login(self.admin)
        self.assertEqual(self.client.get(reverse('academic:lesson_schedule_report_export'),{'school_year':'bad'}).status_code,400)
        self.client.force_login(self.guidance)
        self.assertEqual(self.client.get(reverse('academic:lesson_schedule_report_export')).status_code,403)
