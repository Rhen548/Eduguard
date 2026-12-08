from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.http import Http404
from django.test import TestCase,Client,override_settings
from django.urls import reverse
from django.utils import timezone
from ..models import (GradeLevel,SchoolYear,Gradebook,GradeScore,EarlyWarningSourceState,EarlyWarningFeatureSnapshot,
    EarlyWarningModelPrediction,EarlyWarningDemoScenario,InterventionCase,InterventionFollowUp,SmsNotification,StudentGuardianContact,Student)
from ..early_warning.demo import prepare_demo
from ..early_warning.automation import run_book
from ..early_warning.features import build_readiness
from ..early_warning.services import freeze_inputs
from ..early_warning.contract import load_contract
from ..intervention_services import update_case
from ..sms_services import GatewayReceipt,normalize_mobile,dispatch,refresh_delivery,queue_attendance
from . import test_sms_transport as sms_fixtures
from ..grade_services import can_encode


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,EARLY_WARNING_INTEGRATION_ENABLED=True,SMS_AUTO_SEND=False,
    SMS_TEST_NUMBER='+639170000001',SMS_MODE='test',SMS_GATEWAY=None)
class ModelIntegrationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model();cls.principal=users.objects.create_user(username='integrate_principal',role='ADMIN')
        cls.teacher=users.objects.create_user(username='integrate_teacher',role='TEACHER')
        cls.other=users.objects.create_user(username='integrate_other',role='TEACHER')
        cls.guidance=users.objects.create_user(username='integrate_guidance',role='GUIDANCE')
        cls.ict=users.objects.create_user(username='integrate_ict',role='ICT')
        cls.year=SchoolYear.objects.create(name='2026-2027',is_active=True)
        GradeLevel.objects.create(name='Grade 7',department='JHS',level_order=7)
        cls.book=prepare_demo(cls.principal,cls.teacher)

    def setUp(self):self.client.force_login(self.principal)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def fake_score(self,features):
        contract=load_contract();score=.1 if features['early_completion_rate']==1 else .8
        return {'status':'scored','training_dataset':'OULAD','cutoff_day':56,'model_version':contract['model_version'],
            'research_only':True,'school_validated':False,'automatic_school_action':False,'research_prediction':'non_success' if score>=contract['threshold'] else 'success',
            'uncalibrated_model_score':score,'research_threshold':contract['threshold'],'reference_range_warnings':[]}
    def analyze(self):
        with patch('apps.academic.early_warning.worker.score_features',side_effect=self.fake_score):return run_book(self.principal,self.book.pk,replay=True)

    def test_demo_has_real_grade_relations_and_does_not_change_the_active_calendar(self):
        self.assertTrue(SchoolYear.objects.get(pk=self.year.pk).is_active)
        self.assertFalse(self.book.section.school_year.is_active)
        self.assertEqual(self.book.enrollments.count(),3);self.assertEqual(self.book.assessments.count(),3)
        self.assertEqual(prepare_demo(self.principal,self.teacher).pk,self.book.pk)
        self.assertEqual(EarlyWarningDemoScenario.objects.count(),1)
        self.assertTrue(can_encode(self.teacher,self.book));self.assertFalse(can_encode(self.other,self.book))

    def test_replay_does_not_backdate_evidence_or_make_live_history_verified(self):
        self.assertEqual(build_readiness(self.book)['status'],'HISTORICAL_UNVERIFIED')
        report=build_readiness(self.book,replay=True)
        self.assertEqual(report['ready_count'],3)
        self.assertEqual(report['evaluation_context'],'DEMO_REPLAY')
        self.assertGreater(self.book.early_warning_sources.first().observed_at.date(),report['cutoff_date'])
        with self.assertRaises(ValidationError):freeze_inputs(self.principal,self.book.pk)

    def test_real_school_record_cannot_use_demo_replay(self):
        EarlyWarningDemoScenario.objects.get(gradebook=self.book).delete()
        self.assertEqual(build_readiness(self.book,replay=True)['status'],'DATA_REVIEW')
        with self.assertRaises(ValidationError):freeze_inputs(self.principal,self.book.pk,replay=True)

    def test_prediction_case_and_sms_are_persistent_and_idempotent(self):
        before=list(GradeScore.objects.values('id','raw_score','submitted_on','submission_status'))
        self.analyze();self.analyze()
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3);self.assertEqual(InterventionCase.objects.count(),2)
        self.assertEqual(SmsNotification.objects.count(),2);self.assertEqual(InterventionFollowUp.objects.count(),4)
        self.assertEqual(EarlyWarningFeatureSnapshot.objects.filter(evaluation_context='DEMO_REPLAY').count(),3)
        for p in EarlyWarningModelPrediction.objects.all():self.assertTrue(p.verify_integrity())
        self.assertEqual(before,list(GradeScore.objects.values('id','raw_score','submitted_on','submission_status')))

    def test_roles_cannot_borrow_another_teachers_inputs_or_counseling_notes(self):
        self.analyze();case=InterventionCase.objects.first()
        for user in [self.other,self.ict,self.guidance]:
            self.client.force_login(user)
            self.assertIn(self.client.post(self.url('early_warning_analyze',self.book.pk),{'confirm':'on'}).status_code,[403,404])
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.url('intervention_detail',case.pk),{}).status_code,403)
        InterventionFollowUp.objects.create(case=case,status='OPEN',note='private-review-note',recorded_by=self.principal)
        self.assertNotContains(self.client.get(self.url('intervention_detail',case.pk)),'private-review-note')

    def test_principal_assigns_guidance_and_guidance_records_followup_with_history(self):
        self.analyze();case=InterventionCase.objects.first()
        update_case(self.principal,case.pk,{'version':case.version,'status':'IN_PROGRESS','assigned_to':self.guidance,'follow_up_on':timezone.localdate()+timedelta(days=1),'note':'Contact adviser and review missing tasks.','resolution':''})
        case.refresh_from_db();self.client.force_login(self.guidance)
        self.assertContains(self.client.get(self.url('intervention_detail',case.pk)),'Contact adviser')
        update_case(self.guidance,case.pk,{'version':case.version,'status':'RESOLVED','note':'Learner completed the reviewed support plan.','resolution':'Reviewed with school staff.','follow_up_on':None})
        case.refresh_from_db();self.assertEqual(case.status,'RESOLVED');self.assertEqual(case.follow_ups.count(),4)
        with self.assertRaises(ValidationError):update_case(self.principal,case.pk,{'version':1})

    def test_unassigned_guidance_cannot_view_case(self):
        self.analyze();case=InterventionCase.objects.first()
        unassigned=get_user_model().objects.create_user(username='unassigned_guidance',role='GUIDANCE');self.client.force_login(unassigned)
        self.assertEqual(self.client.get(self.url('intervention_detail',case.pk)).status_code,404)

    def test_case_resolution_and_future_date_validation(self):
        from ..intervention_forms import CaseUpdateForm
        self.analyze();case=InterventionCase.objects.first()
        form=CaseUpdateForm({'version':1,'status':'RESOLVED','note':'Reviewed.','resolution':'','follow_up_on':str(timezone.localdate()-timedelta(days=1))},case=case,principal=True)
        self.assertFalse(form.is_valid());self.assertIn('resolution',form.errors);self.assertIn('follow_up_on',form.errors)

    def test_missing_gateway_never_claims_sent_and_never_calls_network(self):
        self.analyze();item=SmsNotification.objects.first()
        with patch('urllib.request.urlopen') as provider:
            result=dispatch(item.pk);provider.assert_not_called()
        self.assertEqual(result.status,'WAITING');self.assertEqual(result.provider_id,'')

    @override_settings(SMS_GATEWAY=sms_fixtures.gateway_fixture)
    def test_accepted_sms_is_deduplicated_and_status_poll_does_not_resend(self):
        self.analyze();item=SmsNotification.objects.first()
        with patch.object(sms_fixtures.gateway_fixture,'send',return_value=GatewayReceipt('123',settings_test_number(),'ACCEPTED','Queued')) as provider:
            self.assertEqual(dispatch(item.pk).status,'ACCEPTED');dispatch(item.pk);self.assertEqual(provider.call_count,1)
        with patch.object(sms_fixtures.gateway_fixture,'status',return_value=GatewayReceipt('123',settings_test_number(),'SENT','Sent')) as provider:
            self.assertEqual(refresh_delivery(item.pk).status,'SENT');self.assertEqual(provider.call_args.args,('123',settings_test_number()))

    @override_settings(SMS_GATEWAY=sms_fixtures.gateway_fixture)
    def test_timeout_is_uncertain_and_never_automatically_retried(self):
        self.analyze();item=SmsNotification.objects.first()
        with patch.object(sms_fixtures.gateway_fixture,'send',side_effect=TimeoutError) as provider:
            self.assertEqual(dispatch(item.pk).status,'UNKNOWN');dispatch(item.pk);self.assertEqual(provider.call_count,1)

    @override_settings(SMS_GATEWAY=sms_fixtures.gateway_fixture)
    def test_provider_wrong_recipient_is_not_success(self):
        self.analyze();item=SmsNotification.objects.first()
        with patch.object(sms_fixtures.gateway_fixture,'send',return_value=GatewayReceipt('12','+639180000002','SENT','Sent')):
            self.assertEqual(dispatch(item.pk).status,'UNKNOWN')

    def test_normalizes_only_one_philippine_number(self):
        self.assertEqual(normalize_mobile('0917 000 0001'),'+639170000001')
        for value in ['09170000001,09180000002','https://example.com','123','+12025550123']:
            with self.assertRaises(ValidationError):normalize_mobile(value)

    def test_test_routing_never_uses_guardian_number(self):
        student=self.book.enrollments.first().student
        StudentGuardianContact.objects.create(student=student,guardian_name='Demo guardian',mobile='+639180000002',sms_consent=True,updated_by=self.principal)
        self.analyze()
        self.assertEqual(set(SmsNotification.objects.values_list('recipient',flat=True)),{settings_test_number()})

    def test_mutating_endpoints_require_csrf_and_post(self):
        secure=Client(enforce_csrf_checks=True);secure.force_login(self.principal)
        for name,args in [('early_warning_analyze',[self.book.pk]),('early_warning_demo',[]),('sms_connection_test',[])]:
            self.assertEqual(secure.post(self.url(name,*args),{}).status_code,403)
            self.assertEqual(secure.get(self.url(name,*args)).status_code,405)

    def test_refresh_export_and_other_tabs_keep_saved_results(self):
        self.analyze();count=EarlyWarningModelPrediction.objects.count()
        for url in [self.url('early_warning')+'?book='+str(self.book.pk),self.url('early_warning_export')+'?book='+str(self.book.pk),self.url('interventions'),self.url('sms_notifications')]:
            self.assertEqual(self.client.get(url).status_code,200)
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),count)
        self.assertContains(self.client.get(self.url('early_warning'),{'book':self.book.pk}),'data-record-context="test"')

    def test_model_failure_keeps_school_scores_and_creates_no_fake_output(self):
        before=list(GradeScore.objects.values('id','raw_score'))
        with patch('apps.academic.early_warning.worker.score_features',side_effect=ValueError('Unavailable')):
            with self.assertRaises(ValueError):run_book(self.principal,self.book.pk,replay=True)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertFalse(InterventionCase.objects.exists());self.assertFalse(SmsNotification.objects.exists())
        self.assertEqual(before,list(GradeScore.objects.values('id','raw_score')))

    def test_attendance_outbox_uses_saved_server_time_and_deduplicates_same_event(self):
        from ..models import AttendanceRecord
        now=timezone.now();student=self.book.enrollments.first().student
        record=AttendanceRecord.objects.create(student=student,section=self.book.section,attendance_date=timezone.localdate(),time_in=now,recorded_by=self.teacher)
        first=queue_attendance(record,'time_in',now)
        self.assertEqual(queue_attendance(record,'time_in',now).pk,first.pk)
        second=queue_attendance(record,'time_out',now+timedelta(minutes=30))
        self.assertNotEqual(second.pk,first.pk);self.assertEqual(SmsNotification.objects.count(),2)
        self.assertIn(timezone.localtime(now).strftime('%I:%M:%S %p'),first.body)

    @override_settings(SMS_MODE='live',SMS_GATEWAY=sms_fixtures.gateway_fixture)
    def test_demo_never_sends_to_guardian_when_live_mode_is_selected(self):
        student=self.book.enrollments.first().student
        StudentGuardianContact.objects.create(student=student,guardian_name='Demo',mobile='+639180000002',sms_consent=True,updated_by=self.principal)
        self.analyze()
        with patch.object(sms_fixtures.gateway_fixture,'send') as provider:
            for item in SmsNotification.objects.all():self.assertEqual(dispatch(item.pk).status,'SKIPPED')
            provider.assert_not_called()

    @override_settings(SMS_AUTO_SEND=True,SMS_GATEWAY=sms_fixtures.gateway_fixture)
    def test_automatic_sms_runs_after_commit_and_repeated_analysis_does_not_resend(self):
        with patch.object(sms_fixtures.gateway_fixture,'send',return_value=GatewayReceipt('123',settings_test_number(),'ACCEPTED','Queued')) as provider:
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
            self.assertEqual(provider.call_count,2)
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
            self.assertEqual(provider.call_count,2)
        self.assertEqual(SmsNotification.objects.filter(status='ACCEPTED').count(),2)


def settings_test_number():return '+639170000001'
