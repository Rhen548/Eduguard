"""Research integration acceptance; isolated data and mocked SMS transport."""
from datetime import timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.db import transaction
from django.test import TestCase,override_settings
from django.urls import reverse
from django.utils import timezone
from ..models import (GradeLevel,SchoolYear,Gradebook,GradeScore,AttendanceDayReview,EarlyWarningFeatureSnapshot,
    EarlyWarningModelPrediction,InterventionCase,SmsNotification,StudentGuardianContact,GradePolicy)
from ..early_warning.research_services import prepare,readiness,analyze
from ..early_warning.research_contract import contract,MODEL_SHA,CONTRACT_SHA,PREFIX
from ..grade_services import save_results,transmute,book_weights,default_policy_for
from ..sms_services import GatewayReceipt,dispatch
from ..intervention_services import update_case
from ..deped_2026_policy import activate,TABLE


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,EARLY_WARNING_INTEGRATION_ENABLED=True,
    SMS_MODE='test',SMS_TEST_NUMBER='+639170000001',SMS_AUTO_SEND=False,SMS_EARLY_WARNING_AUTO_SEND=False)
class ResearchPresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        cls.principal=users.objects.create_user(username='principal_research',role='ADMIN')
        cls.teacher=users.objects.create_user(username='juan01',role='TEACHER')
        cls.other=users.objects.create_user(username='other_research',role='TEACHER')
        cls.guidance=users.objects.create_user(username='guidance_research',role='GUIDANCE')
        cls.ict=users.objects.create_user(username='ict_research',role='ICT')
        cls.active=SchoolYear.objects.create(name='2026-2027',is_active=True)
        GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.book=prepare(cls.principal,cls.teacher)
    def setUp(self):self.client.force_login(self.principal)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def fake_score(self,features):
        spec=contract();value=.1 if features['current_grade_percent']>=80 else .9
        return {'status':'scored','training_dataset':'UCI Student Performance','model_version':spec['model_version'],
            'uncalibrated_model_score':value,'research_threshold':spec['threshold'],
            'research_prediction':'non_success' if value>=spec['threshold'] else 'success',
            'research_only':True,'school_validated':False,'automatic_school_action':False}
    def analyze(self):
        with patch('apps.academic.early_warning.research_services.score',side_effect=self.fake_score):
            return analyze(self.principal,self.book.pk)
    def test_preparation_has_real_relations_without_consuming_first_prediction_or_sms(self):
        self.assertEqual(self.book.enrollments.count(),3)
        self.assertEqual(readiness(self.book)['ready_count'],3)
        self.assertTrue(AttendanceDayReview.objects.filter(section=self.book.section).exists())
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertFalse(SmsNotification.objects.exists())
        self.assertTrue(SchoolYear.objects.get(pk=self.active.pk).is_active)
    def test_inputs_come_from_assessment_scores_and_reviewed_absence_counts(self):
        rows=readiness(self.book)['rows'];row=next(r for r in rows if r['student'].first_name=='Basil')
        self.assertEqual(row['features'],{'absence_count':6,'previous_grade_percent':65,'current_grade_percent':60})
        GradeScore.objects.filter(enrollment=row['enrollment']).update(raw_score=85)
        self.book.version+=1;self.book.save();save_results(self.book,actor=self.teacher)
        self.assertEqual(next(r for r in readiness(self.book)['rows'] if r['student'].first_name=='Basil')['features']['current_grade_percent'],85)
    def test_unknown_attendance_does_not_become_an_absence_or_ready_input(self):
        row=readiness(self.book)['rows'][0];review=AttendanceDayReview.objects.filter(section=self.book.section,is_school_day=True).first()
        states=dict(review.statuses);states[str(row['student'].pk)]='UNKNOWN'
        AttendanceDayReview.objects.create(section=self.book.section,school_date=review.school_date,version=2,is_school_day=True,
            roster=review.roster,statuses=states,reason='Review needed',reviewed_by=self.principal,reviewed_at=timezone.now())
        self.assertEqual(readiness(self.book)['ready_count'],2)
    def test_saved_inference_cases_and_outbox_are_idempotent(self):
        self.analyze();self.analyze()
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3)
        self.assertEqual(InterventionCase.objects.count(),2);self.assertEqual(SmsNotification.objects.count(),2)
        for item in EarlyWarningFeatureSnapshot.objects.all():
            self.assertEqual(item.model_sha256,MODEL_SHA);self.assertTrue(item.verify_integrity());item.clean()
    def test_new_inputs_produce_new_result_without_rewriting_previous_result(self):
        self.analyze();old=EarlyWarningModelPrediction.objects.get(snapshot__enrollment__student__first_name='Basil')
        GradeScore.objects.filter(enrollment=old.snapshot.enrollment).update(raw_score=90)
        self.book.version+=1;self.book.save();save_results(self.book,actor=self.teacher)
        self.analyze();old.refresh_from_db()
        self.assertTrue(old.flagged);self.assertTrue(old.verify_integrity())
        self.assertEqual(EarlyWarningModelPrediction.objects.filter(snapshot__enrollment=old.snapshot.enrollment).count(),2)
    def test_live_context_cannot_use_research_snapshot(self):
        self.analyze();snapshot=EarlyWarningFeatureSnapshot.objects.first()
        snapshot.evaluation_context='LIVE'
        with self.assertRaises(ValidationError):snapshot.clean()
    def test_tampered_input_is_rejected(self):
        self.analyze();snapshot=EarlyWarningFeatureSnapshot.objects.first()
        snapshot.features={**snapshot.features,'current_grade_percent':80}
        with self.assertRaises(ValidationError):snapshot.clean()
    def test_ordinary_school_record_cannot_use_research_analysis(self):
        from ..early_warning.demo import prepare_demo
        legacy=prepare_demo(self.principal,self.teacher)
        with self.assertRaises(ValidationError):analyze(self.principal,legacy.pk)
    def test_roles_and_confirmation(self):
        url=self.url('early_warning_analyze',self.book.pk)
        self.client.post(url,{})
        self.assertFalse(EarlyWarningModelPrediction.objects.exists())
        for user in [self.other,self.guidance,self.ict]:
            self.client.force_login(user)
            self.assertIn(self.client.post(url,{'confirm':'on'}).status_code,[403,404])
        self.client.force_login(self.teacher)
        with patch('apps.academic.early_warning.research_services.score',side_effect=self.fake_score):
            self.assertEqual(self.client.post(url,{'confirm':'on'}).status_code,302)
    def test_view_shows_actual_input_scope_and_saved_results_export(self):
        self.analyze()
        response=self.client.get(self.url('early_warning'),{'book':self.book.pk})
        self.assertContains(response,'Recorded research inputs');self.assertContains(response,'Not school-validated')
        self.assertContains(response,'Attendance and grade inputs')
        exported=self.client.get(self.url('early_warning_export'),{'book':self.book.pk})
        self.assertEqual(exported.status_code,200);self.assertIn(contract()['model_version'].encode(),exported.content)
    def test_unavailable_package_shows_actionable_error_without_losing_saved_records(self):
        self.analyze()
        with patch('apps.academic.early_warning.research_services.readiness',side_effect=ValueError('Package unavailable')):
            response=self.client.get(self.url('early_warning'),{'book':self.book.pk})
        self.assertContains(response,'could not be verified')
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3)
    def test_automatic_sms_uses_same_cases_after_commit_and_never_guardians(self):
        class Gateway:
            name='Test';supports_status_tracking=False
            def configuration_errors(self):return []
            def send(self,recipient,body):return GatewayReceipt('',recipient,'ACCEPTED','PhoneAccepted',False)
        with override_settings(SMS_GATEWAY=Gateway(),SMS_EARLY_WARNING_AUTO_SEND=True):
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
            self.assertEqual(SmsNotification.objects.filter(status='ACCEPTED',attempts=1,recipient='+639170000001').count(),2)
            with self.captureOnCommitCallbacks(execute=True):self.analyze()
            self.assertEqual(sum(SmsNotification.objects.values_list('attempts',flat=True)),2)
    def test_guidance_sees_assigned_case_and_can_save_resolution(self):
        self.analyze();case=InterventionCase.objects.first()
        self.client.force_login(self.guidance)
        self.assertEqual(self.client.get(self.url('intervention_detail',case.pk)).status_code,404)
        update_case(self.principal,case.pk,{'version':case.version,'status':'IN_PROGRESS','assigned_to':self.guidance,
            'follow_up_on':timezone.localdate()+timedelta(days=1),'note':'Research exercise: review recorded tasks.','resolution':''})
        case.refresh_from_db()
        update_case(self.guidance,case.pk,{'version':case.version,'status':'RESOLVED','follow_up_on':None,
            'note':'Research exercise: support outcome recorded.','resolution':'Presentation exercise complete.'})
        case.refresh_from_db();self.assertEqual(case.status,'RESOLVED')
    def test_disabled_integration_preserves_inputs_without_prediction(self):
        with override_settings(EARLY_WARNING_INTEGRATION_ENABLED=False):
            with self.assertRaises(ValidationError):analyze(self.principal,self.book.pk)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists())
    def test_new_presentation_preserves_existing_results(self):
        self.analyze();second=prepare(self.principal,self.teacher)
        self.assertNotEqual(second.pk,self.book.pk)
        self.assertEqual(EarlyWarningModelPrediction.objects.count(),3)
        self.assertFalse(EarlyWarningModelPrediction.objects.filter(snapshot__enrollment__gradebook=second).exists())
    def test_prepare_route_confirms_then_redirects_to_fresh_research_record(self):
        url=self.url('research_presentation_prepare')
        before=Gradebook.objects.count()
        self.assertRedirects(self.client.post(url,{}),self.url('early_warning'),fetch_redirect_response=False)
        self.assertEqual(Gradebook.objects.count(),before)
        response=self.client.post(url,{'confirm':'on'})
        second=Gradebook.objects.order_by('-pk').first()
        self.assertRedirects(response,self.url('early_warning')+'?book='+str(second.pk),fetch_redirect_response=False)
        self.assertEqual(readiness(second)['ready_count'],3)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertFalse(SmsNotification.objects.exists())
        for user in [self.teacher,self.guidance,self.ict]:
            self.client.force_login(user)
            self.assertEqual(self.client.post(url,{'confirm':'on'}).status_code,403)


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False)
class DepEd2026PolicyTests(TestCase):
    def test_verified_boundaries_and_old_policy_retained(self):
        actor=get_user_model().objects.create_user(username='policy_principal',role='ADMIN')
        old=GradePolicy.objects.filter(is_default=True).first()
        old_table=list(old.transmutation)
        policy,_=activate(actor)
        for initial,expected in [('0',60),('69.99',74),('70',75),('85.80',88),('99.49',99),('99.50',100),('100',100)]:
            self.assertEqual(transmute(Decimal(initial),policy),expected)
        old.refresh_from_db();self.assertEqual(old.transmutation,old_table)
        self.assertEqual(activate(actor)[0].pk,policy.pk)
    def test_policy_scope_and_kindergarten_remain_separate(self):
        from types import SimpleNamespace
        from ..grade_services import policy_applies
        actor=get_user_model().objects.create_user(username='policy_scope_principal',role='ADMIN')
        policy,_=activate(actor)
        def section(year,level,department='JHS'):
            return SimpleNamespace(school_year=SimpleNamespace(name=year),grade_level=SimpleNamespace(level_order=level,department=department))
        self.assertEqual(default_policy_for(section('2026-2027',7)),policy)
        self.assertIsNone(default_policy_for(section('2026-2027',0,'KINDER')))
        self.assertFalse(policy_applies(policy,section('2027-2028',7)))
        with self.assertRaises(ValidationError):default_policy_for(section('2027-2028',7))
