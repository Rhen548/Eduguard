"""Gate permission, data separation and email failures. No real email or SMS."""
import json
from datetime import timedelta
from smtplib import SMTPDataError
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..gate_services import send_gate_email
from ..models import (AttendanceRecord, ClassSection, GateAttendance, GateEmail, GateEmailBudget,
                      GateOperator, GradeLevel, SchoolYear, SmsNotification, Student,
                      StudentAttendanceQR, StudentGuardianContact)


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
                   EMAIL_HOST='smtp-relay.brevo.com', GATE_EMAIL_ENABLED=True, GATE_EMAIL_DAILY_LIMIT=200)
class GateTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        user = get_user_model()
        cls.principal = user.objects.create_user(username='gate_principal', role='ADMIN')
        cls.teacher = user.objects.create_user(username='gate_teacher', role='TEACHER')
        cls.ordinary = user.objects.create_user(username='gate_ordinary', role='TEACHER')
        cls.ict = user.objects.create_user(username='gate_ict', role='ICT')
        cls.guidance = user.objects.create_user(username='gate_guidance', role='GUIDANCE')
        cls.year = SchoolYear.objects.create(name='2030-2031', is_active=True)
        cls.grade = GradeLevel.objects.create(name='Kindergarten', level_order=0, department='KINDER')
        cls.upper = GradeLevel.objects.create(name='Grade 7', level_order=7, department='JHS')
        cls.section = ClassSection.objects.create(name='Gate Kinder', school_year=cls.year, grade_level=cls.grade, adviser=cls.ordinary)
        cls.other_section = ClassSection.objects.create(name='Upper', school_year=cls.year, grade_level=cls.upper)
        cls.student = Student.objects.create(lrn='120000000001', first_name='Gate', last_name='Learner', section=cls.section)
        cls.upper_student = Student.objects.create(lrn='120000000002', first_name='Upper', last_name='Learner', section=cls.other_section)
        cls.qr = StudentAttendanceQR.objects.create(student=cls.student, created_by=cls.ordinary)
        cls.upper_qr = StudentAttendanceQR.objects.create(student=cls.upper_student, created_by=cls.ordinary)
        cls.operator = GateOperator.objects.create(teacher=cls.teacher, assigned_by=cls.principal)
        cls.contact = StudentGuardianContact.objects.create(student=cls.student, guardian_name='Parent', mobile='',
            email='parent@example.test', email_consent=True, updated_by=cls.principal)

    def setUp(self):
        self.client.force_login(self.teacher)

    def scan(self, kind='time_in', route='gate_scan', **overrides):
        data = {'section': self.section.pk, 'qr': 'EDUGUARD-STUDENT:' + str(self.qr.token),
                'date': timezone.localdate().isoformat(), 'action': kind}
        data.update(overrides)
        return self.client.post(reverse('academic:' + route), json.dumps(data), content_type='application/json')

    def test_unassigned_teacher_cannot_scan_even_own_kinder_class_or_legacy_url(self):
        self.client.force_login(self.ordinary)
        for route in ['gate_scan', 'attendance_scan']:
            self.assertEqual(self.scan(route=route).status_code, 403)
        self.assertEqual(self.client.get(reverse('academic:gate_attendance')).status_code, 403)
        self.assertFalse(GateAttendance.objects.exists())

    def test_only_principal_can_assign_or_revoke_operators(self):
        url = reverse('academic:gate_operators')
        for actor in [self.ict, self.teacher, self.guidance]:
            self.client.force_login(actor)
            self.assertEqual(self.client.post(url, {'teacher': self.ordinary.pk, 'is_active': 'on'}).status_code, 403)
            self.assertEqual(self.client.post(reverse('academic:gate_operator_revoke', args=[self.operator.pk])).status_code, 403)
        self.client.force_login(self.principal)
        self.assertEqual(self.client.post(url, {'teacher': self.ordinary.pk, 'is_active': 'on'}).status_code, 302)
        self.assertTrue(GateOperator.objects.filter(teacher=self.ordinary, is_active=True).exists())
        self.assertEqual(self.client.post(url, {'teacher': self.guidance.pk, 'is_active': 'on'}).status_code, 200)
        self.assertFalse(GateOperator.objects.filter(teacher=self.guidance).exists())
        self.client.post(reverse('academic:gate_operator_revoke', args=[self.operator.pk]))
        self.client.force_login(self.teacher)
        self.assertEqual(self.scan().status_code, 403)

    def test_upper_grades_inactive_students_old_dates_and_out_before_in_are_rejected(self):
        self.assertEqual(self.scan('time_out').status_code, 409)
        self.assertEqual(self.scan(section=self.other_section.pk, qr='EDUGUARD-STUDENT:' + str(self.upper_qr.token)).status_code, 400)
        self.assertEqual(self.scan(qr='EDUGUARD-STUDENT:' + str(self.upper_qr.token)).status_code, 404)
        self.assertEqual(self.scan(date=(timezone.localdate()-timedelta(days=1)).isoformat()).status_code, 409)
        Student.objects.filter(pk=self.student.pk).update(status='INACTIVE')
        self.assertEqual(self.scan().status_code, 404)
        self.assertFalse(GateAttendance.objects.exists())

    def test_two_emails_after_commit_no_sms_or_class_attendance_writes_and_rescans_are_idempotent(self):
        with patch('apps.academic.gate_services.send_mail', return_value=1) as mail:
            with self.captureOnCommitCallbacks(execute=True):
                arrival = self.scan()
                self.assertEqual(mail.call_count, 0)
            self.assertEqual(arrival.status_code, 200)
            original = GateAttendance.objects.get().time_in
            with self.captureOnCommitCallbacks(execute=True):
                repeated = self.scan()
            self.assertTrue(repeated.json()['duplicate'])
            self.assertEqual(GateAttendance.objects.get().time_in, original)
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.scan('time_out').status_code, 200)
            with self.captureOnCommitCallbacks(execute=True):
                self.scan('time_out')
            self.assertEqual(mail.call_count, 2)
            self.assertIn('pumasok sa gate', mail.call_args_list[0].args[1])
            self.assertIn('lumabas sa gate', mail.call_args_list[1].args[1])
            self.assertEqual(mail.call_args_list[0].args[3], ['parent@example.test'])
        self.assertEqual(GateEmail.objects.filter(status='ACCEPTED').count(), 2)
        self.assertEqual(GateEmailBudget.objects.get().reserved, 2)
        self.assertFalse(AttendanceRecord.objects.exists())
        self.assertFalse(SmsNotification.objects.exists())

    def test_smtp_failure_retains_attendance_and_unknown_is_never_resent(self):
        with patch('apps.academic.gate_services.send_mail', side_effect=TimeoutError) as mail:
            with self.captureOnCommitCallbacks(execute=True):
                response = self.scan()
            self.assertEqual(response.status_code, 200)
            email = GateEmail.objects.get()
            self.assertEqual(email.status, 'UNKNOWN')
            send_gate_email(email.pk)
            self.assertEqual(mail.call_count, 1)
        self.assertEqual(GateAttendance.objects.count(), 1)

    def test_provider_rejection_and_no_consent_are_distinct(self):
        with patch('apps.academic.gate_services.send_mail', side_effect=SMTPDataError(550, b'rejected')):
            with self.captureOnCommitCallbacks(execute=True):
                self.scan()
        self.assertEqual(GateEmail.objects.get().status, 'FAILED')
        StudentGuardianContact.objects.filter(pk=self.contact.pk).update(email_consent=False)
        with patch('apps.academic.gate_services.send_mail') as mail:
            with self.captureOnCommitCallbacks(execute=True):
                self.scan('time_out')
            mail.assert_not_called()
        self.assertEqual(GateEmail.objects.get(kind='time_out').error_code, 'GUARDIAN_EMAIL_NOT_AUTHORIZED')

    @override_settings(GATE_EMAIL_DAILY_LIMIT=0)
    def test_gate_budget_exhaustion_does_not_block_scan_or_send_email(self):
        with patch('apps.academic.gate_services.send_mail') as mail:
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.scan().status_code, 200)
            mail.assert_not_called()
        self.assertEqual(GateEmail.objects.get().error_code, 'GATE_EMAIL_DAILY_LIMIT')

    def test_csrf_role_and_method_boundaries(self):
        url = reverse('academic:gate_scan')
        self.assertEqual(self.client.get(url).status_code, 405)
        secured = Client(enforce_csrf_checks=True)
        secured.force_login(self.teacher)
        self.assertEqual(secured.post(url, '{}', content_type='application/json').status_code, 403)
        for actor in [self.principal, self.ict, self.guidance]:
            self.client.force_login(actor)
            self.assertEqual(self.scan().status_code, 403)
        self.client.force_login(self.teacher)
        for raw in ['[]', '{bad', 'null']:
            self.assertEqual(self.client.post(url, raw, content_type='application/json').status_code, 400)

    def test_live_views_roster_scope_refresh_and_no_academic_permissions_granted(self):
        response = self.client.get(reverse('academic:gate_attendance'))
        self.assertContains(response, 'id="teacher-scanner"')
        self.assertNotContains(response, 'Upper Learner')
        self.assertEqual(self.client.get(reverse('academic:gate_operators')).status_code, 403)
        self.scan()
        response = self.client.get(reverse('academic:gate_live'), {'section': self.section.pk})
        self.assertIn('Gate', response.json()['records_html'])
        self.assertEqual(self.client.get(reverse('academic:gate_live'), {'section': self.other_section.pk}).status_code, 400)
        SchoolYear.objects.filter(pk=self.year.pk).update(is_active=False)
        self.assertFalse(self.client.get(reverse('academic:gate_attendance')).context['can_scan'])
        self.assertEqual(self.scan().status_code, 400)

    def test_ict_email_monitoring_has_masked_contact_no_student_name_or_email_body(self):
        with patch('apps.academic.gate_services.send_mail', return_value=1), self.captureOnCommitCallbacks(execute=True):
            self.scan()
        self.client.force_login(self.ict)
        response = self.client.get(reverse('academic:sms_notifications'))
        self.assertContains(response, 'p***@example.test')
        self.assertNotContains(response, 'parent@example.test')
        self.assertNotContains(response, 'Gate Learner')
        self.assertContains(response, 'Accepted by email server')

    def test_guardian_consent_validation_and_sms_contact_preserved(self):
        self.client.force_login(self.principal)
        url = reverse('academic:gate_contact', args=[self.student.pk])
        self.assertEqual(self.client.post(url, {'guardian_name': 'Parent', 'email': '', 'email_consent': 'on'}).status_code, 200)
        response = self.client.post(url, {'guardian_name': 'Parent', 'email': 'new@example.test', 'email_consent': 'on'})
        self.assertEqual(response.status_code, 302)
        self.contact.refresh_from_db()
        self.assertEqual(self.contact.email, 'new@example.test')
        self.assertEqual(self.contact.mobile, '')
        self.assertFalse(self.contact.sms_consent)

    def test_gate_history_survives_transfer_and_section_relabel_is_rejected(self):
        self.scan()
        Student.objects.filter(pk=self.student.pk).update(section=self.other_section)
        self.assertEqual(GateAttendance.objects.get().section, self.section)
        from ..school_admin_forms import SectionForm
        year = SchoolYear.objects.create(name='2031-2032')
        form = SectionForm(instance=self.section, data={'name': self.section.name, 'grade_level': self.grade.pk, 'school_year': year.pk})
        self.assertFalse(form.is_valid())
        self.assertIn('school_year', form.errors)

    def test_database_constraints_preserve_unique_email_and_valid_times(self):
        self.scan()
        record = GateAttendance.objects.get()
        with self.assertRaises(IntegrityError), transaction.atomic():
            GateAttendance.objects.filter(pk=record.pk).update(time_out=record.time_in-timedelta(seconds=1))
        with self.assertRaises(IntegrityError), transaction.atomic():
            GateEmail.objects.create(attendance=record, kind='time_in')

    def test_rollback_does_not_send_email(self):
        with patch('apps.academic.gate_services.send_mail') as mail:
            with self.captureOnCommitCallbacks(execute=True):
                try:
                    with transaction.atomic():
                        self.scan()
                        raise ValueError('rollback')
                except ValueError:
                    pass
            mail.assert_not_called()
        self.assertFalse(GateAttendance.objects.exists())
        self.assertFalse(GateEmail.objects.exists())
