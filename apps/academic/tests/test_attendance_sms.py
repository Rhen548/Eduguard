"""Saved QR events trigger a single authorized SMS after commit, not before."""
from datetime import datetime, timedelta, timezone as dt_timezone
from io import StringIO
import json
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.db import transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ..models import (AttendanceRecord, ClassSection, GradeLevel, SchoolYear,
                      SmsNotification, Student, StudentAttendanceQR, StudentGuardianContact)
from ..sms_services import configuration, dispatch, enqueue, queue_attendance
from ..traccar_gateway import TraccarLocal
from .test_traccar_gateway import LOCAL, NUMBER


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   SESSION_ENGINE='django.contrib.sessions.backends.signed_cookies',
                   SMS_ATTENDANCE_AUTO_SEND=True, **LOCAL)
class AttendanceSmsTests(TestCase):
    """Historical SMS transport coverage; new gate scans use email exclusively."""
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        cls.teacher=users.objects.create_user(username='attendance_sms_teacher',role='TEACHER')
        cls.principal=users.objects.create_user(username='attendance_sms_principal',role='ADMIN')
        cls.other=users.objects.create_user(username='attendance_sms_other',role='TEACHER')
        cls.year=SchoolYear.objects.create(name='2030-2031',is_active=True)
        cls.grade=GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.section=ClassSection.objects.create(name='Attendance SMS Test',school_year=cls.year,
                                               grade_level=cls.grade,adviser=cls.teacher)
        cls.student=Student.objects.create(first_name='Juan',last_name='Dela Cruz',
                                           lrn='123456780012',section=cls.section)
        cls.qr=StudentAttendanceQR.objects.create(student=cls.student,created_by=cls.teacher)

    def setUp(self):
        self.client.force_login(self.teacher)
        from ..attendance_views import legacy_attendance_scan
        legacy = patch('apps.academic.gate_views.scan', side_effect=legacy_attendance_scan)
        legacy.start()
        self.addCleanup(legacy.stop)
        self.arrival=datetime(2030,11,10,0,30,15,tzinfo=dt_timezone.utc)

    def scan(self, action='time_in', moment=None, **overrides):
        moment=moment or self.arrival
        data={'qr':'EDUGUARD-STUDENT:'+str(self.qr.token),'section':self.section.pk,
              'date':timezone.localdate(moment).isoformat(),'action':action}
        data.update(overrides)
        with patch('django.utils.timezone.now',return_value=moment):
            return self.client.post(reverse('academic:attendance_scan'),json.dumps(data),content_type='application/json')

    def test_real_scan_views_save_arrival_and_exit_and_automatically_send_the_right_personal_messages(self):
        old=SmsNotification.objects.create(event_key='old-academic',kind='EARLY_WARNING',
            recipient=NUMBER,body='Previous academic follow-up.',is_test=True,status='WAITING')
        before=SmsNotification.objects.values().get(pk=old.pk)
        exit_time=self.arrival+timedelta(hours=8,minutes=15)
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):
                arrival=self.scan()
            with self.captureOnCommitCallbacks(execute=True):
                departure=self.scan('time_out',moment=exit_time)
        self.assertEqual(arrival.status_code,200);self.assertEqual(departure.status_code,200)
        record=AttendanceRecord.objects.get()
        self.assertEqual((record.time_in,record.time_out),(self.arrival,exit_time))
        self.assertEqual(phone.call_count,2)
        messages=[call.args[1] for call in phone.call_args_list]
        self.assertEqual([item['to'] for item in messages],[NUMBER,NUMBER])
        self.assertEqual([item['slot'] for item in messages],[0,0])
        self.assertIn('EduGuard TEST: Si Juan Dela Cruz ay nakapasok na sa paaralan.',messages[0]['message'])
        self.assertIn('Time-in: Nov 10, 2030 at 08:30:15 AM PHT.',messages[0]['message'])
        self.assertIn('Si Juan Dela Cruz ay nakalabas na ng paaralan.',messages[1]['message'])
        self.assertIn('Time-out: Nov 10, 2030 at 04:45:15 PM PHT.',messages[1]['message'])
        self.assertEqual(SmsNotification.objects.filter(kind='ATTENDANCE',status='ACCEPTED',provider_status='PhoneAccepted',attempts=1).count(),2)
        self.assertEqual(before,SmsNotification.objects.values().get(pk=old.pk))

    def test_callback_waits_for_commit_and_rollback_never_sends_a_school_arrival_message(self):
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):
                try:
                    with transaction.atomic():
                        self.assertEqual(self.scan().status_code,200)
                        phone.assert_not_called()
                        raise RuntimeError('Simulated database rollback')
                except RuntimeError:
                    pass
            phone.assert_not_called()
        self.assertFalse(AttendanceRecord.objects.exists());self.assertFalse(SmsNotification.objects.exists())

    def test_sms_timeout_keeps_valid_attendance_and_does_not_resend_the_uncertain_message(self):
        with patch.object(TraccarLocal,'_request',side_effect=TimeoutError) as phone:
            with self.captureOnCommitCallbacks(execute=True):
                response=self.scan()
            item=SmsNotification.objects.get()
            dispatch(item.pk)
        self.assertEqual(response.status_code,200)
        self.assertEqual(AttendanceRecord.objects.get().time_in,self.arrival)
        self.assertEqual((item.status,item.attempts,item.provider_id),('UNKNOWN',1,''))
        self.assertEqual(phone.call_count,1)

    def test_repeated_processing_of_one_saved_event_does_not_duplicate_or_resend_it(self):
        record=AttendanceRecord.objects.create(student=self.student,section=self.section,
            attendance_date=timezone.localdate(self.arrival),time_in=self.arrival,recorded_by=self.teacher)
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):
                first=queue_attendance(record,'time_in',self.arrival)
                second=queue_attendance(record,'time_in',self.arrival)
            with self.captureOnCommitCallbacks(execute=True):
                third=queue_attendance(record,'time_in',self.arrival)
        self.assertEqual([first.pk,second.pk,third.pk],[first.pk]*3)
        self.assertEqual(SmsNotification.objects.count(),1);self.assertEqual(phone.call_count,1)

    def test_intentional_new_scan_keeps_current_time_behavior_and_a_new_event_notification(self):
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):self.scan()
            with self.captureOnCommitCallbacks(execute=True):result=self.scan(moment=self.arrival+timedelta(minutes=20))
        self.assertTrue(result.json()['updated'])
        self.assertEqual(AttendanceRecord.objects.count(),1)
        self.assertEqual(AttendanceRecord.objects.get().time_in,self.arrival+timedelta(minutes=20))
        self.assertEqual(phone.call_count,2)
        self.assertIn('08:50:15 AM',phone.call_args.args[1]['message'])

    def test_invalid_scan_time_out_without_time_in_and_unauthorized_teacher_send_nothing(self):
        with patch.object(TraccarLocal,'_request') as phone:
            with self.captureOnCommitCallbacks(execute=True):
                self.assertEqual(self.scan('time_out').status_code,409)
                self.assertEqual(self.scan(qr='not-an-eduguard-code').status_code,400)
                self.client.force_login(self.other)
                self.assertEqual(self.scan().status_code,400)
                self.client.force_login(self.principal)
                self.assertEqual(self.scan().status_code,403)
            phone.assert_not_called()
        self.assertFalse(AttendanceRecord.objects.exists());self.assertFalse(SmsNotification.objects.exists())

    @override_settings(SMS_TEST_NUMBER='')
    def test_missing_authorized_recipient_queues_safely_without_discarding_attendance(self):
        with patch.object(TraccarLocal,'_request') as phone:
            with self.captureOnCommitCallbacks(execute=True):result=self.scan()
            phone.assert_not_called()
        self.assertEqual(result.status_code,200)
        self.assertEqual(SmsNotification.objects.get().status,'WAITING')
        self.assertEqual(AttendanceRecord.objects.count(),1)

    def test_personal_test_routing_does_not_notify_a_saved_guardian_number(self):
        StudentGuardianContact.objects.create(student=self.student,guardian_name='Test Guardian',
            mobile='+639180000002',sms_consent=True,updated_by=self.principal)
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):self.scan()
            self.assertEqual(phone.call_args.args[1]['to'],NUMBER)

    @override_settings(SMS_MODE='live')
    def test_future_live_mode_still_requires_explicit_guardian_consent(self):
        StudentGuardianContact.objects.create(student=self.student,guardian_name='Test Guardian',
            mobile='+639180000002',sms_consent=False,updated_by=self.principal)
        with patch.object(TraccarLocal,'_request') as phone:
            with self.captureOnCommitCallbacks(execute=True):self.scan()
            phone.assert_not_called()
        self.assertEqual(SmsNotification.objects.get().status,'SKIPPED')

    def test_attendance_only_worker_does_not_drain_waiting_academic_messages(self):
        attendance=SmsNotification.objects.create(event_key='waiting-arrival',kind='ATTENDANCE',
            recipient=NUMBER,body='Test arrival.',is_test=True,status='READY')
        academic=SmsNotification.objects.create(event_key='waiting-warning',kind='EARLY_WARNING',
            recipient=NUMBER,body='Test academic follow-up.',is_test=True,status='READY')
        with patch('apps.academic.management.commands.run_early_warning_worker.accessible_books') as books,\
                patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            books.return_value.filter.return_value=[]
            call_command('run_early_warning_worker',user=self.principal.username,stdout=StringIO())
        attendance.refresh_from_db();academic.refresh_from_db()
        self.assertEqual(attendance.status,'ACCEPTED');self.assertEqual(academic.attempts,0)
        self.assertEqual(phone.call_count,1)

    def test_independent_attendance_setting_is_shown_correctly_and_academic_auto_stays_off(self):
        config=configuration()
        self.assertTrue(config['attendance_automatic']);self.assertFalse(config['automatic'])
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            enqueue(event_key='new-warning',kind='EARLY_WARNING',body='Academic follow-up.')
        self.assertEqual(callbacks,[])
        self.client.force_login(self.principal)
        response=self.client.get(reverse('academic:sms_notifications'))
        self.assertContains(response,'Automatic attendance SMS: <strong>On</strong>',html=False)
        self.assertContains(response,'Automatic academic SMS: <strong>Off</strong>',html=False)
