"""Academic SMS from saved, verified model signals; no real SMS or training."""
from io import StringIO
import json
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection, transaction
from django.test import TestCase, override_settings
from django.urls import reverse

from ..early_warning.contract import load_contract
from ..early_warning.demo import prepare_demo
from ..early_warning.services import freeze_inputs, predict_frozen_input
from ..early_warning.automation import apply_prediction
from ..early_warning.notification_rules import notification_issue
from ..intervention_services import update_case
from ..models import (SchoolYear, GradeLevel, GradeScore, EarlyWarningModelPrediction,
                      InterventionCase, SmsNotification, StudentGuardianContact)
from ..sms_services import configuration, dispatch, enqueue, queue_prediction
from ..traccar_gateway import TraccarLocal

NUMBER='+639170000001'
LOCAL=dict(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,EARLY_WARNING_INTEGRATION_ENABLED=True,
    SESSION_ENGINE='django.contrib.sessions.backends.signed_cookies',SMS_GATEWAY=None,
    SMS_GATEWAY_BACKEND='traccar_local',TRACCAR_LOCAL_URL='http://192.168.1.9:8082',
    TRACCAR_LOCAL_TOKEN='b9f6ee42-392a-4d80-804d-90bd0ef119e7',TRACCAR_SIM_NUMBER='1',
    SMS_MODE='test',SMS_TEST_NUMBER=NUMBER,SMS_AUTO_SEND=False,
    SMS_ATTENDANCE_AUTO_SEND=True,SMS_EARLY_WARNING_AUTO_SEND=True)


@override_settings(**LOCAL)
class EarlyWarningSmsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        cls.principal=users.objects.create_user(username='ew_sms_principal',role='ADMIN')
        cls.teacher=users.objects.create_user(username='ew_sms_teacher',role='TEACHER')
        cls.guidance=users.objects.create_user(username='ew_sms_guidance',role='GUIDANCE')
        cls.ict=users.objects.create_user(username='ew_sms_ict',role='ICT')
        SchoolYear.objects.create(name='2026-2027',is_active=True)
        GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.book=prepare_demo(cls.principal,cls.teacher)

    def setUp(self):
        self.client.force_login(self.principal)

    def output(self,features):
        contract=load_contract();score=.1 if features['early_completion_rate']==1 else .8
        return dict(status='scored',training_dataset='OULAD',cutoff_day=56,model_version=contract['model_version'],
            research_only=True,school_validated=False,automatic_school_action=False,
            research_prediction='non_success' if score>=contract['threshold'] else 'success',
            uncalibrated_model_score=score,research_threshold=contract['threshold'],reference_range_warnings=[])

    def analyze(self,**data):
        with patch('apps.academic.early_warning.worker.score_features',side_effect=self.output):
            return self.client.post(reverse('academic:early_warning_analyze',args=[self.book.pk]),{'confirm':'on',**data})

    def pending_alert(self):
        with override_settings(SMS_EARLY_WARNING_AUTO_SEND=False):self.analyze()
        return SmsNotification.objects.filter(kind='EARLY_WARNING').order_by('pk').first()

    def test_verified_analysis_creates_cases_and_two_automatic_alerts_after_commit_without_reentering_grades(self):
        before=list(GradeScore.objects.values('id','raw_score','submission_status','submitted_on'))
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):
                response=self.analyze()
                phone.assert_not_called()
        self.assertEqual(response.status_code,302)
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3)
        self.assertEqual(InterventionCase.objects.count(),2)
        self.assertEqual(SmsNotification.objects.filter(status='ACCEPTED',attempts=1).count(),2)
        self.assertEqual(phone.call_count,2)
        for call in phone.call_args_list:
            message=call.args[1]
            self.assertEqual(message['to'],NUMBER);self.assertEqual(message['slot'],0)
            self.assertTrue(message['message'].startswith('EduGuard TEST: Si '))
            self.assertIn('academic follow-up sa Mathematics',message['message'])
            self.assertIn('school adviser',message['message']);self.assertIn('Ref EW-',message['message'])
            self.assertLessEqual(len(message['message']),480)
        self.assertEqual(before,list(GradeScore.objects.values('id','raw_score','submission_status','submitted_on')))

    def test_repeat_analysis_reuses_saved_results_and_never_resends_the_same_alert(self):
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
            before=list(EarlyWarningModelPrediction.objects.values('id','content_signature','model_score'))
            for _ in range(2):
                with self.captureOnCommitCallbacks(execute=True):self.analyze()
        self.assertEqual(phone.call_count,2);self.assertEqual(SmsNotification.objects.count(),2)
        self.assertEqual(before,list(EarlyWarningModelPrediction.objects.values('id','content_signature','model_score')))
        self.assertTrue(all(item.attempts==1 for item in SmsNotification.objects.all()))

    def test_nonflagged_result_cannot_queue_or_send_an_academic_alert(self):
        self.pending_alert()
        result=EarlyWarningModelPrediction.objects.get(flagged=False)
        with patch.object(TraccarLocal,'_request') as phone:
            with self.captureOnCommitCallbacks(execute=True):self.assertIsNone(queue_prediction(result))
            item=SmsNotification.objects.create(event_key='invalid-nonflagged',kind='EARLY_WARNING',prediction=result,
                recipient=NUMBER,body='Invalid notification.',is_test=True,status='READY')
            outcome=dispatch(item.pk);phone.assert_not_called()
        self.assertEqual((outcome.status,outcome.error_code,outcome.attempts),('SKIPPED','EARLY_WARNING_NOT_FLAGGED',0))

    def test_message_without_saved_prediction_is_not_sent(self):
        item=SmsNotification.objects.create(event_key='missing-result',kind='EARLY_WARNING',recipient=NUMBER,
            body='No result.',is_test=True,status='READY')
        with patch.object(TraccarLocal,'_request') as phone:
            outcome=dispatch(item.pk);phone.assert_not_called()
        self.assertEqual((outcome.status,outcome.error_code,outcome.attempts),('SKIPPED','EARLY_WARNING_RESULT_MISSING',0))

    def test_resolved_case_blocks_a_pending_sms_and_requeue(self):
        item=self.pending_alert();case=InterventionCase.objects.get(prediction=item.prediction)
        update_case(self.principal,case.pk,dict(version=case.version,assigned_to=self.guidance,status='RESOLVED',
            follow_up_on=None,resolution='Reviewed and resolved for this test.',note='Completed academic follow-up.'))
        with patch.object(TraccarLocal,'_request') as phone:
            outcome=dispatch(item.pk)
            with self.captureOnCommitCallbacks(execute=True):self.assertIsNone(queue_prediction(item.prediction))
            phone.assert_not_called()
        self.assertEqual((outcome.status,outcome.error_code,outcome.attempts),('SKIPPED','EARLY_WARNING_REVIEW_RESOLVED',0))

    def test_source_evidence_changed_after_queue_is_rejected_without_changing_school_scores(self):
        item=self.pending_alert();source=item.prediction.snapshot.source_state
        before=list(GradeScore.objects.values('id','raw_score'))
        payload=dict(source.payload);payload['book_version']+=1
        with connection.cursor() as cursor:
            cursor.execute('UPDATE '+connection.ops.quote_name(source._meta.db_table)+' SET payload=%s WHERE id=%s',
                           [json.dumps(payload),source.pk])
        with patch.object(TraccarLocal,'_request') as phone:
            outcome=dispatch(item.pk);phone.assert_not_called()
        self.assertEqual((outcome.status,outcome.error_code,outcome.attempts),('SKIPPED','EARLY_WARNING_EVIDENCE_INVALID',0))
        self.assertEqual(before,list(GradeScore.objects.values('id','raw_score')))

    def test_prediction_changed_after_queue_is_not_a_valid_alert(self):
        item=self.pending_alert();prediction=item.prediction
        with connection.cursor() as cursor:
            cursor.execute('UPDATE '+connection.ops.quote_name(prediction._meta.db_table)+' SET model_score=%s WHERE id=%s',
                           [.99,prediction.pk])
        with patch.object(TraccarLocal,'_request') as phone:
            outcome=dispatch(item.pk);phone.assert_not_called()
        self.assertEqual((outcome.status,outcome.error_code,outcome.attempts),('SKIPPED','EARLY_WARNING_EVIDENCE_INVALID',0))

    def test_real_saved_result_still_requires_a_followup_case_before_notification(self):
        with patch('apps.academic.early_warning.worker.score_features',side_effect=self.output):
            snapshots=freeze_inputs(self.principal,self.book.pk,replay=True)
            prediction=next(p for p in [predict_frozen_input(self.principal,s.pk) for s in snapshots] if p.flagged)
        self.assertEqual(notification_issue(prediction),'EARLY_WARNING_REVIEW_MISSING')
        self.assertIsNone(queue_prediction(prediction));self.assertFalse(SmsNotification.objects.exists())

    def test_phone_timeout_keeps_results_and_cases_and_does_not_resend_on_reanalysis(self):
        with patch.object(TraccarLocal,'_request',side_effect=TimeoutError) as phone:
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
        self.assertEqual(phone.call_count,2)
        self.assertEqual(SmsNotification.objects.filter(status='UNKNOWN',attempts=1).count(),2)
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3);self.assertEqual(InterventionCase.objects.count(),2)

    def test_pending_text_is_prepared_from_verified_student_and_subject_but_sent_history_is_preserved(self):
        item=self.pending_alert();item.body='Old learner ID text.';item.save(update_fields=['body'])
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            sent=dispatch(item.pk)
            self.assertEqual(sent.body,phone.call_args.args[1]['message'])
            self.assertIn(item.prediction.snapshot.enrollment.student.first_name,sent.body)
            self.assertNotIn('Old learner ID',sent.body)
            before=SmsNotification.objects.values().get(pk=sent.pk)
            with self.captureOnCommitCallbacks(execute=True):queue_prediction(item.prediction)
            dispatch(item.pk)
            self.assertEqual(phone.call_count,1)
        self.assertEqual(before,SmsNotification.objects.values().get(pk=item.pk))

    def test_test_analysis_cannot_be_relabelled_to_send_to_a_real_guardian(self):
        item=self.pending_alert();student=item.prediction.snapshot.enrollment.student
        StudentGuardianContact.objects.create(student=student,guardian_name='Test Guardian',mobile='+639180000002',
            sms_consent=True,updated_by=self.principal)
        item.is_test=False;item.recipient='+639180000002';item.save(update_fields=['is_test','recipient'])
        with override_settings(SMS_MODE='live'),patch.object(TraccarLocal,'_request') as phone:
            outcome=dispatch(item.pk);phone.assert_not_called()
        self.assertEqual((outcome.status,outcome.error_code,outcome.attempts),('SKIPPED','EARLY_WARNING_TEST_ONLY',0))

    def test_existing_guardian_contact_does_not_override_personal_test_routing(self):
        student=self.book.enrollments.order_by('pk')[1].student
        StudentGuardianContact.objects.create(student=student,guardian_name='Test Guardian',mobile='+639180000002',
            sms_consent=True,updated_by=self.principal)
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
        self.assertTrue(all(call.args[1]['to']==NUMBER for call in phone.call_args_list))

    def test_rollback_does_not_send_an_alert_for_uncommitted_results(self):
        with patch.object(TraccarLocal,'_request') as phone:
            with self.captureOnCommitCallbacks(execute=True):
                try:
                    with transaction.atomic():
                        self.analyze();phone.assert_not_called()
                        raise RuntimeError('Test rollback')
                except RuntimeError:pass
            phone.assert_not_called()
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertFalse(SmsNotification.objects.exists())

    def test_worker_sends_only_verified_pending_alert_and_skips_accepted_alert(self):
        self.pending_alert()
        sent=SmsNotification.objects.order_by('pk').first()
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')):dispatch(sent.pk)
        with patch('apps.academic.management.commands.run_early_warning_worker.accessible_books') as books,\
                patch.object(TraccarLocal,'_request',return_value=(200,b'')) as phone:
            books.return_value.filter.return_value=[]
            call_command('run_early_warning_worker',user=self.principal.username,stdout=StringIO())
        self.assertEqual(phone.call_count,1)
        self.assertEqual(SmsNotification.objects.filter(status='ACCEPTED',attempts=1).count(),2)

    def test_connection_tests_are_manual_while_both_event_automations_are_on(self):
        config=configuration()
        self.assertTrue(config['early_warning_automatic']);self.assertTrue(config['attendance_automatic'])
        self.assertFalse(config['automatic'])
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            item=enqueue(event_key='manual-connection',kind='CONNECTION_TEST',body='Connection test.')
        self.assertEqual(callbacks,[]);self.assertEqual(item.attempts,0)
        response=self.client.get(reverse('academic:sms_notifications'))
        self.assertContains(response,'Automatic attendance SMS: <strong>On</strong>',html=False)
        self.assertContains(response,'Automatic academic SMS: <strong>On</strong>',html=False)
