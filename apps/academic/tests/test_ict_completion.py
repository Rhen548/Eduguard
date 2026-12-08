"""ICT workflows and shared write regressions, using only the isolated test database."""
import csv
import json
from datetime import timedelta
from io import StringIO
from unittest.mock import patch

from axes.models import AccessAttempt, AccessAttemptExpiration
from django.contrib.admin.models import LogEntry, CHANGE
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.db import IntegrityError, connection
from django.test import Client, TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from . import test_student_directory as fixtures
from ..models import GradeAssessment, GradeEnrollment, GradeScore, SchoolYear, TeachingAssignment
from ..school_admin_views import RESOURCES, _resource_queryset


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class IctCompletionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixtures.StudentDirectoryTests.setUpTestData.__func__(cls)
        for account, email in [(cls.ict, 'ict@example.test'), (cls.teacher, 'teacher@example.test'), (cls.guidance, 'guidance@example.test')]:
            account.email = email
            account.save(update_fields=['email'])

    def setUp(self):
        self.client.force_login(self.ict)

    def url(self, name, *args):
        return reverse('academic:' + name, args=args)

    def edit_account(self, account, **overrides):
        data = dict(username=account.username, first_name=account.first_name, last_name=account.last_name,
                    email=account.email, role=account.role, is_active='on')
        return self.client.post(self.url('admin_account_edit', account.pk), {**data, **overrides})

    def edit_setup(self, resource, obj, data):
        url = self.url('school_setup_edit', resource, obj.pk)
        token = self.client.get(url).context['form']['edit_version'].value()
        return self.client.post(url, {**data, 'edit_version': token})

    def test_dashboard_preserves_controls_and_reflects_saved_counts(self):
        response = self.client.get(self.url('dashboard'))
        self.assertTemplateUsed(response, 'eduguard/ict_dashboard.html')
        self.assertEqual(dict(response.context['statistics'])['School accounts'], get_user_model().objects.count())
        for resource in RESOURCES:
            self.assertContains(response, self.url('school_setup', resource))
        for name in ['admin_reports', 'admin_account_create', 'admin_accounts', 'admin_login_security']:
            self.assertContains(response, self.url(name))
        self.assertNotContains(response, 'Attendance and academic monitoring')
        self.assertNotContains(response, 'principal_dashboard.css')
        row = next(row for row in response.context['ict_setup_rows'] if row['key'] == 'students')
        self.assertEqual(row['count'], RESOURCES['students'][0].objects.count())

    def test_ict_styles_do_not_load_for_other_roles_or_login(self):
        self.assertContains(self.client.get(self.url('dashboard')), 'ict_workspace.css')
        for actor in [self.principal, self.teacher, self.guidance]:
            self.client.force_login(actor)
            response = self.client.get(self.url('dashboard'))
            self.assertNotContains(response, 'ict_workspace.css')
        self.client.logout()
        self.assertNotContains(self.client.get(self.url('login')), 'ict_workspace.css')

    def test_teacher_account_lifecycle_retains_assignments_and_invalidates_old_sessions(self):
        response = self.client.post(self.url('admin_account_create'), dict(username='ict_review_teacher', first_name='Mika', last_name='Reyes',
            email='mika@example.test', role='TEACHER', is_active='on', password1='WorkflowAccess!2026', password2='WorkflowAccess!2026'))
        self.assertEqual(response.status_code, 302)
        account = get_user_model().objects.get(username='ict_review_teacher')
        assignment = TeachingAssignment.objects.create(teacher=account, section=self.section, subject=self.subject)
        browser = Client(); browser.force_login(account)
        self.assertEqual(browser.get(self.url('dashboard')).status_code, 200)
        self.assertEqual(self.edit_account(account, is_active='').status_code, 302)
        self.assertEqual(browser.get(self.url('dashboard')).status_code, 302)
        self.assertTrue(TeachingAssignment.objects.filter(pk=assignment.pk).exists())
        account.refresh_from_db()
        self.assertEqual(self.edit_account(account).status_code, 302)
        account.refresh_from_db(); self.assertTrue(account.is_active)
        browser.force_login(account)
        passwords = dict(new_password1='ReviewedPassword!2026', new_password2='ReviewedPassword!2026')
        self.assertEqual(self.client.post(self.url('admin_account_password', account.pk), passwords).status_code, 302)
        account.refresh_from_db(); self.assertTrue(account.check_password(passwords['new_password1']))
        self.assertEqual(browser.get(self.url('dashboard')).status_code, 302)
        self.assertFalse(account.is_superuser or account.is_staff)

    def test_password_audit_failure_returns_form_error_and_retains_password_for_both_administrators(self):
        before = self.teacher.password
        for actor in [self.ict, self.principal]:
            self.client.force_login(actor)
            with patch('apps.academic.account_views._log', side_effect=IntegrityError('audit failure')):
                response = self.client.post(self.url('admin_account_password', self.teacher.pk),
                    dict(new_password1='RejectedPassword!2026', new_password2='RejectedPassword!2026'))
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].non_field_errors())
            self.teacher.refresh_from_db(); self.assertEqual(self.teacher.password, before)
            self.assertEqual(self.client.get(self.url('dashboard')).status_code, 200)

    def test_setup_assignment_and_year_activation_preserve_saved_grades(self):
        before_scores = list(GradeScore.objects.values_list('pk', 'raw_score'))
        response = self.edit_setup('sections', self.other, dict(name=self.other.name, grade_level=self.other.grade_level_id,
            school_year=self.year.pk, adviser=self.teacher.pk))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.client.post(self.url('school_setup_add', 'teaching-assignments'),
            dict(teacher=self.teacher.pk, subject=self.subject.pk, section=self.other.pk, is_active='on')).status_code, 302)
        self.other.refresh_from_db(); self.assertEqual(self.other.adviser_id, self.teacher.pk)
        self.assertTrue(TeachingAssignment.objects.filter(teacher=self.teacher, section=self.other, subject=self.subject).exists())
        next_year = SchoolYear.objects.create(name='Next ICT review year')
        self.assertEqual(self.client.post(self.url('activate_school_year', next_year.pk)).status_code, 302)
        self.assertEqual(list(SchoolYear.objects.filter(is_active=True).values_list('pk', flat=True)), [next_year.pk])
        self.assertEqual(list(GradeScore.objects.values_list('pk', 'raw_score')), before_scores)
        self.assertTrue(GradeEnrollment.objects.filter(gradebook=self.book, student=self.student).exists())

    def test_period_start_cannot_exclude_a_legacy_assessment_due_date(self):
        day = timezone.localdate()
        GradeAssessment.objects.filter(gradebook=self.book).update(assessment_date=day+timedelta(days=20), due_date=day+timedelta(days=20))
        assessment = self.book.assessments.first()
        GradeAssessment.objects.filter(pk=assessment.pk).update(due_date=day-timedelta(days=20))
        response = self.edit_setup('grading-periods', self.period, dict(name=self.period.name, school_year=self.year.pk,
            order=self.period.order, start_date=str(day-timedelta(days=10)), end_date=str(day+timedelta(days=30))))
        self.assertIn('start_date', response.context['form'].errors)
        self.period.refresh_from_db(); self.assertIsNone(self.period.start_date)

    def test_period_end_cannot_exclude_a_legacy_assessment_date(self):
        day = timezone.localdate()
        GradeAssessment.objects.filter(gradebook=self.book).update(assessment_date=day-timedelta(days=20), due_date=day-timedelta(days=20))
        assessment = self.book.assessments.first()
        GradeAssessment.objects.filter(pk=assessment.pk).update(assessment_date=day+timedelta(days=20))
        response = self.edit_setup('grading-periods', self.period, dict(name=self.period.name, school_year=self.year.pk,
            order=self.period.order, start_date=str(day-timedelta(days=30)), end_date=str(day+timedelta(days=10))))
        self.assertIn('end_date', response.context['form'].errors)
        self.period.refresh_from_db(); self.assertIsNone(self.period.end_date)

    def test_setup_history_is_readable_escaped_and_keeps_original_evidence(self):
        response = self.edit_setup('students', self.student, dict(lrn=self.student.lrn, first_name='<script>name</script>',
            last_name=self.student.last_name, status='ACTIVE', section=self.section.pk))
        self.assertEqual(response.status_code, 302)
        entry = LogEntry.objects.latest('pk'); original = entry.change_message
        for name in ['dashboard', 'admin_activity']:
            response = self.client.get(self.url(name))
            self.assertContains(response, 'Updated student record.')
            self.assertContains(response, '&lt;script&gt;name&lt;/script&gt;')
            self.assertNotContains(response, '<script>name</script>')
            self.assertNotContains(response, 'school_setup_changed')
        entry.refresh_from_db(); self.assertEqual(entry.change_message, original)

    def test_malformed_legacy_audit_values_do_not_crash_or_expose_academic_entries(self):
        content_type = ContentType.objects.get_for_model(self.student)
        for message in ['{broken', json.dumps(dict(action='school_setup_changed', resource=[], current={})),
                        json.dumps(dict(action='school_setup_changed', resource='students', current=[], previous='invalid'))]:
            LogEntry.objects.create(user=self.ict, content_type=content_type, object_id=str(self.student.pk),
                object_repr=str(self.student), action_flag=CHANGE, change_message=message)
        LogEntry.objects.create(user=self.principal, content_type=ContentType.objects.get_for_model(self.book),
            object_id=str(self.book.pk), object_repr='Private gradebook detail', action_flag=CHANGE, change_message='Private academic note')
        for name in ['dashboard', 'admin_activity']:
            response = self.client.get(self.url(name))
            self.assertEqual(response.status_code, 200)
            self.assertNotContains(response, 'Private academic note')

    def test_security_distinguishes_expired_missing_and_aggregated_active_entries(self):
        now = timezone.now()
        def attempt(username, failures, minutes=None, agent='a'):
            item = AccessAttempt.objects.create(username=username, ip_address='127.0.0.1', user_agent=agent, failures_since_start=failures)
            if minutes is not None:
                AccessAttemptExpiration.objects.create(access_attempt=item, expires_at=now+timedelta(minutes=minutes))
            return item
        first = attempt('split_staff', 2, 5)
        second = attempt('split_staff', 3, 5, agent='b')
        expired = attempt('expired_staff', 10, -1)
        below = attempt('below_staff', 1, 5)
        missing = attempt('missing_expiry', 5)
        response = self.client.get(self.url('admin_login_security'))
        rows = {row.pk: row for row, allowed in response.context['attempt_rows']}
        self.assertEqual(rows[first.pk].console_status, 'Locked')
        self.assertEqual(rows[second.pk].console_status, 'Locked')
        self.assertEqual(rows[expired.pk].console_status, 'Expired')
        self.assertEqual(rows[below.pk].console_status, 'Below lockout limit')
        self.assertEqual(rows[missing.pk].console_status, 'Expiry not recorded')
        self.assertEqual(AccessAttempt.objects.count(), 5)

    def test_csv_reports_match_saved_setup_rows_and_preserve_literal_identifiers(self):
        for key, config in RESOURCES.items():
            response = self.client.get(self.url('admin_export', key))
            self.assertEqual(response.status_code, 200)
            exported = list(csv.reader(StringIO(response.content.decode('utf-8-sig'))))
            self.assertEqual(exported[0], config[3])
            self.assertEqual(len(exported)-1, _resource_queryset(key).count())
            if key == 'students':
                self.assertIn(self.student.lrn, [row[0] for row in exported[1:]])
        self.subject.name = '=2+2'; self.subject.save(update_fields=['name'])
        rows = list(csv.reader(StringIO(self.client.get(self.url('admin_export', 'subjects')).content.decode('utf-8-sig'))))
        self.assertIn("'=2+2", [row[0] for row in rows[1:]])
        summary = self.client.get(self.url('admin_export', 'summary'))
        self.assertContains(summary, 'School accounts')
        self.assertNotContains(summary, 'Quarterly Grade')

    def test_ict_overview_activity_security_and_reports_are_read_only(self):
        with CaptureQueriesContext(connection) as queries:
            for name in ['dashboard', 'admin_activity', 'admin_login_security', 'admin_reports']:
                self.assertEqual(self.client.get(self.url(name)).status_code, 200)
        writes = [q['sql'] for q in queries if q['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))]
        self.assertEqual(writes, [])
