import io
import json
import subprocess
import os
from pathlib import Path
from datetime import datetime,time,timedelta
from unittest.mock import patch
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import connection
from django.http import Http404
from django.test import TestCase,Client,override_settings
from django.utils import timezone
from . import test_grade_workspace as fixtures
from ..models import Gradebook,GradeEnrollment,GradeAssessment,GradeScore,Student,GradingPeriod,EarlyWarningSourceState,EarlyWarningFeatureSnapshot,EarlyWarningModelPrediction
from ..grade_services import save_results
from ..early_warning.sources import capture_state,capture_baseline
from ..early_warning.features import build_readiness
from ..early_warning.services import freeze_inputs,predict_frozen_input
from ..early_warning.contract import CUTOFF_DAY,FEATURE_NAMES,MAPPING_VERSION,MODEL_SHA256,PHT,load_contract
from ..early_warning.integrity import digest


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class EarlyWarningPreparationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.start=timezone.localdate()-timedelta(days=80)
        cls.cutoff=cls.start+timedelta(days=56)
        cls.known_at=datetime.combine(cls.cutoff,time(12),tzinfo=PHT)
        began=datetime.combine(cls.start,time(8),tzinfo=PHT)
        with patch('django.utils.timezone.now',return_value=began):fixtures.UnifiedRecordTests.setUpTestData.__func__(cls)
        cls.period.start_date=cls.start;cls.period.end_date=cls.start+timedelta(days=100);cls.period.save()
        for category,assigned,due in [('WW',5,10),('PT',8,15),('QA',10,20)]:
            cls.book.assessments.filter(category=category).update(assessment_date=cls.start+timedelta(days=assigned),due_date=cls.start+timedelta(days=due))
        for category,day in [('WW',9),('PT',14)]:
            GradeScore.objects.filter(assessment__gradebook=cls.book,assessment__category=category).update(submission_status='SUBMITTED',submitted_on=cls.start+timedelta(days=day),submission_recorded_at=cls.known_at,submission_recorded_by=cls.teacher)
        with patch('django.utils.timezone.now',return_value=cls.known_at):save_results(cls.book,actor=cls.teacher)

    def setUp(self):self.client.force_login(self.teacher)
    url=fixtures.UnifiedRecordTests.url
    def fresh(self):return Gradebook.objects.select_related('period','section__grade_level','policy').get(pk=self.book.pk)
    def report(self,**kwargs):return build_readiness(self.fresh(),**kwargs)
    def capture(self,seconds=1):
        with patch('django.utils.timezone.now',return_value=self.known_at+timedelta(seconds=seconds)):
            return capture_state(self.fresh(),actor=self.teacher)
    def status(self,category,status,submitted=None,asof=None):
        GradeScore.objects.filter(assessment__gradebook=self.book,assessment__category=category).update(submission_status=status,submitted_on=submitted,
              submission_as_of=asof,submission_recorded_at=self.known_at,submission_recorded_by=self.teacher)

    def test_exact_seven_inputs_and_no_exam_grade_or_attendance_inputs(self):
        report=self.report();row=report['rows'][0]
        self.assertEqual(row['status'],'READY')
        self.assertEqual(row['features'],{'early_assessments_due':2,'early_submissions_completed':2,'early_completion_rate':1,
            'days_since_last_submission':42,'early_on_time_completion_rate':1,'early_mean_submission_delay':-1,'early_submission_day_span':5})
        self.assertEqual(set(row['features']),set(FEATURE_NAMES))
        before=row['features'];GradeScore.objects.filter(enrollment=self.enrollment).update(raw_score=0)
        self.assertEqual(self.report()['rows'][0]['features'],before)
        payload=self.fresh().early_warning_sources.first().payload
        self.assertNotIn('raw_score',json.dumps(payload));self.assertNotIn('lrn',json.dumps(payload))

    def test_unknown_is_not_zero_or_confirmed_missing(self):
        self.status('PT','UNKNOWN');self.capture()
        row=self.report()['rows'][0]
        self.assertEqual(row['status'],'UNKNOWN_SUBMISSIONS');self.assertIsNone(row['features'])
        with self.assertRaises(ValidationError):freeze_inputs(self.teacher,self.book.pk)
        self.assertFalse(EarlyWarningFeatureSnapshot.objects.exists())

    def test_confirmed_no_submissions_has_null_timing(self):
        for category in ['WW','PT']:self.status(category,'NOT_SUBMITTED',asof=self.cutoff)
        self.capture();row=self.report()['rows'][0]
        self.assertEqual(row['status'],'READY');f=row['features']
        self.assertEqual(f['early_submissions_completed'],0);self.assertEqual(f['early_completion_rate'],0)
        self.assertEqual(f['early_on_time_completion_rate'],0)
        for name in ['days_since_last_submission','early_mean_submission_delay','early_submission_day_span']:self.assertIsNone(f[name])

    def test_old_non_submission_confirmation_does_not_prove_cutoff_absence(self):
        self.status('PT','NOT_SUBMITTED',asof=self.cutoff-timedelta(days=1));self.capture()
        self.assertEqual(self.report()['rows'][0]['status'],'UNKNOWN_SUBMISSIONS')

    def test_late_submitted_work_counts_with_positive_delay(self):
        self.status('PT','SUBMITTED',submitted=self.start+timedelta(days=18));self.capture()
        row=self.report()['rows'][0]
        self.assertEqual(row['status'],'READY');self.assertEqual(row['features']['early_on_time_completion_rate'],.5)
        self.assertEqual(row['features']['early_mean_submission_delay'],1)

    def test_one_submission_span_is_undefined_not_zero(self):
        self.status('PT','NOT_SUBMITTED',asof=self.cutoff);self.capture()
        f=self.report()['rows'][0]['features'];self.assertEqual(f['early_submissions_completed'],1)
        self.assertIsNone(f['early_submission_day_span']);self.assertEqual(f['early_completion_rate'],.5)

    def test_same_day_submissions_have_a_real_zero_span(self):
        self.status('PT','SUBMITTED',submitted=self.start+timedelta(days=9));self.capture()
        self.assertEqual(self.report()['rows'][0]['features']['early_submission_day_span'],0)

    def test_post_cutoff_edits_and_archival_do_not_rewrite_inputs(self):
        original=self.report()['rows'][0]['features']
        self.status('PT','SUBMITTED',submitted=self.cutoff+timedelta(days=2))
        self.fresh().assessments.filter(category='WW').update(is_active=False)
        book=self.fresh();book.version+=1;book.save();save_results(book,actor=self.teacher)
        row=self.report()['rows'][0]
        self.assertEqual(row['status'],'READY');self.assertEqual(row['features'],original)

    def test_future_due_work_and_exams_are_excluded_without_capping(self):
        assessment=GradeAssessment.objects.create(gradebook=self.book,title='Future task',category='WW',max_score=20,assessment_date=self.start+timedelta(days=50),due_date=self.start+timedelta(days=65))
        GradeScore.objects.create(assessment=assessment,enrollment=self.enrollment)
        self.capture();row=self.report()['rows'][0]
        self.assertEqual(row['status'],'READY');self.assertEqual(row['features']['early_assessments_due'],2)

    def test_more_than_four_due_assessments_are_not_silently_capped(self):
        for i in range(3):
            a=GradeAssessment.objects.create(gradebook=self.book,title=f'Additional {i}',category='WW',max_score=10,assessment_date=self.start+timedelta(days=5),due_date=self.start+timedelta(days=10))
            GradeScore.objects.create(assessment=a,enrollment=self.enrollment,submission_status='SUBMITTED',submitted_on=self.start+timedelta(days=9),submission_recorded_at=self.known_at)
        self.capture();row=self.report()['rows'][0]
        self.assertEqual(row['status'],'OUTSIDE_REFERENCE');self.assertEqual(row['features']['early_assessments_due'],5)
        with self.assertRaises(ValidationError):freeze_inputs(self.teacher,self.book.pk)

    def test_no_due_assessments_produces_no_signal(self):
        self.fresh().assessments.filter(category__in=['WW','PT']).update(is_active=False);self.capture()
        row=self.report()['rows'][0];self.assertEqual(row['status'],'NO_ASSESSMENTS_DUE')
        self.assertIsNone(row['features']['early_completion_rate'])
        with self.assertRaises(ValidationError):freeze_inputs(self.teacher,self.book.pk)

    def test_missing_dates_short_window_and_full_philippine_day_boundary(self):
        boundary=datetime.combine(self.cutoff,time(23,59,59,999999),tzinfo=PHT)
        self.assertEqual(self.report(now=boundary)['status'],'OBSERVATION_NOT_COMPLETE')
        self.assertEqual(self.report(now=boundary+timedelta(microseconds=1))['status'],'READY')
        self.period.end_date=self.start+timedelta(days=55);self.period.save()
        self.assertEqual(self.report()['status'],'UNSUPPORTED_WINDOW')
        self.period.start_date=None;self.period.save()
        self.assertEqual(self.report()['status'],'MISSING_PERIOD_DATES')

    def test_missing_historical_evidence_is_not_backfilled_from_today(self):
        period=GradingPeriod.objects.create(name='Other period',order=2,school_year=self.year,start_date=self.start,end_date=self.start+timedelta(days=100))
        book=Gradebook.objects.create(teacher=self.teacher,subject=self.subject,section=self.section,period=period,profile=self.book.profile,policy=self.policy)
        GradeEnrollment.objects.create(gradebook=book,student=self.student)
        capture_baseline(book.pk,actor=self.principal)
        self.assertEqual(build_readiness(book)['status'],'HISTORICAL_UNVERIFIED')

    def test_new_roster_member_after_cutoff_is_not_missing_work(self):
        student=Student.objects.create(lrn='887777777012',first_name='Later',last_name='Member',section=self.section)
        member=GradeEnrollment.objects.create(gradebook=self.book,student=student)
        for a in self.book.assessments.all():GradeScore.objects.create(assessment=a,enrollment=member)
        save_results(self.fresh(),actor=self.teacher)
        rows=self.report()['rows'];self.assertEqual(len(rows),2)
        self.assertEqual(next(row for row in rows if row['student_id']==student.pk)['status'],'NOT_IN_CUTOFF_ROSTER')
        self.assertEqual(next(row for row in rows if row['student_id']==self.student.pk)['status'],'READY')

    def test_transfer_after_cutoff_preserves_historical_cohort(self):
        Student.objects.filter(pk=self.student.pk).update(section=None,status='TRANSFERRED')
        save_results(self.fresh(),actor=self.teacher)
        self.assertEqual(self.report()['rows'][0]['status'],'READY')

    def test_inactive_at_cutoff_is_not_given_a_missing_work_signal(self):
        Student.objects.filter(pk=self.student.pk).update(section=None,status='TRANSFERRED');self.capture()
        self.assertEqual(self.report()['rows'][0]['status'],'NOT_ENROLLED_AT_CUTOFF')

    def test_period_changes_preserve_old_evidence_and_block_new_window_guessing(self):
        frozen=freeze_inputs(self.teacher,self.book.pk)[0]
        self.period.end_date+=timedelta(days=1);self.period.save()
        save_results(self.fresh(),actor=self.teacher)
        self.assertEqual(self.report()['status'],'WINDOW_CHANGED')
        frozen.refresh_from_db();self.assertTrue(frozen.verify_integrity())

    def test_unjournaled_submission_changes_are_reported(self):
        self.status('PT','NOT_SUBMITTED',asof=self.cutoff)
        self.assertEqual(self.report()['status'],'SOURCE_NOT_CAPTURED')

    def test_evidence_is_append_only_sealed_and_cannot_be_backdated(self):
        source=self.fresh().early_warning_sources.first()
        with self.assertRaises(ValidationError):source.save()
        with self.assertRaises(ValidationError):EarlyWarningSourceState.objects.filter(pk=source.pk).update(action='Changed')
        with self.assertRaises(ValidationError):source.delete()
        with self.assertRaisesMessage(ValidationError,'never backdated'):
            EarlyWarningSourceState.objects.create(gradebook=self.book,book_version=self.book.version,payload=source.payload,payload_hash=source.payload_hash,observed_at=self.known_at)
        with connection.cursor() as c:c.execute('UPDATE academic_earlywarningsourcestate SET action=%s WHERE id=%s',['tampered',source.pk])
        self.assertEqual(self.report()['status'],'SOURCE_INTEGRITY_FAILED')

    def test_frozen_inputs_are_idempotent_and_survive_later_corrections(self):
        first=freeze_inputs(self.teacher,self.book.pk)[0]
        self.assertEqual(freeze_inputs(self.principal,self.book.pk)[0].pk,first.pk)
        self.status('PT','NOT_SUBMITTED',asof=timezone.localdate());save_results(self.fresh(),actor=self.teacher)
        self.assertEqual(freeze_inputs(self.teacher,self.book.pk)[0].pk,first.pk)
        first.refresh_from_db();self.assertTrue(first.verify_integrity())
        self.assertEqual(first.features['early_submissions_completed'],2)
        with self.assertRaises(ValidationError):EarlyWarningFeatureSnapshot.objects.filter(pk=first.pk).delete()

    def test_preparation_permissions_scope_csrf_and_readonly_get(self):
        url=self.url('early_warning_preparation')
        before=(EarlyWarningSourceState.objects.count(),EarlyWarningFeatureSnapshot.objects.count(),EarlyWarningModelPrediction.objects.count())
        self.assertContains(self.client.get(url,{'book':self.book.pk}),'Inputs ready')
        self.assertEqual(before,(EarlyWarningSourceState.objects.count(),EarlyWarningFeatureSnapshot.objects.count(),EarlyWarningModelPrediction.objects.count()))
        data=self.client.get(self.url('early_warning_input_export',self.book.pk)).json()
        self.assertEqual(set(data['students'][0]['features']),set(FEATURE_NAMES));self.assertFalse(data['live_integration_enabled'])
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url('early_warning_input_export',self.book.pk)).status_code,404)
        self.assertEqual(self.client.post(self.url('early_warning_input_freeze',self.book.pk),{'confirm':'on'}).status_code,404)
        self.client.force_login(self.ict);self.assertEqual(self.client.get(url).status_code,403)
        from django.contrib.auth import get_user_model
        guidance=get_user_model().objects.create_user(username='prep_guidance',role='GUIDANCE')
        self.client.force_login(guidance);self.assertEqual(self.client.get(url).status_code,403)
        secure=Client(enforce_csrf_checks=True);secure.force_login(self.teacher)
        self.assertEqual(secure.post(self.url('early_warning_input_freeze',self.book.pk),{'confirm':'on'}).status_code,403)
        self.assertEqual(self.client.get(self.url('early_warning_input_freeze',self.book.pk)).status_code,405)

    def test_readiness_ignores_client_clock_and_feature_injection(self):
        future=self.cutoff+timedelta(days=200)
        response=self.client.get(self.url('early_warning_preparation'),{'book':self.book.pk,'now':future.isoformat(),'features':'forged'})
        self.assertEqual(response.context['report']['cutoff_date'],self.cutoff)
        self.assertEqual(response.context['report']['rows'][0]['features']['early_assessments_due'],2)

    def test_revoked_subject_assignment_blocks_preparation(self):
        self.assignment.is_active=False;self.assignment.save()
        self.assertEqual(self.client.get(self.url('early_warning_input_export',self.book.pk)).status_code,404)

    def test_prediction_is_disabled_even_with_valid_frozen_inputs(self):
        snapshot=freeze_inputs(self.teacher,self.book.pk)[0]
        with patch('apps.academic.early_warning.worker.score_features') as scorer:
            with self.assertRaisesMessage(ValidationError,'integration is disabled'):predict_frozen_input(self.teacher,snapshot.pk)
            scorer.assert_not_called()
        self.assertFalse(EarlyWarningModelPrediction.objects.exists())

    @override_settings(EARLY_WARNING_INTEGRATION_ENABLED=True)
    def test_future_prediction_storage_is_scoped_validated_and_immutable(self):
        snapshot=freeze_inputs(self.teacher,self.book.pk)[0]
        contract=load_contract();output={'status':'scored','training_dataset':'OULAD','research_only':True,'school_validated':False,'automatic_school_action':False,
            'cutoff_day':56,'model_version':contract['model_version'],'research_prediction':'success','uncalibrated_model_score':.2,
            'research_threshold':contract['threshold'],'reference_range_warnings':[]}
        with patch('apps.academic.early_warning.worker.score_features',return_value=output) as scorer:
            result=predict_frozen_input(self.teacher,snapshot.pk)
            self.assertEqual(predict_frozen_input(self.principal,snapshot.pk).pk,result.pk)
            self.assertEqual(scorer.call_count,1)
        self.assertFalse(result.flagged);self.assertTrue(result.verify_integrity())
        with self.assertRaises(ValidationError):result.save()
        with self.assertRaises(Http404):predict_frozen_input(self.other,snapshot.pk)

    @override_settings(EARLY_WARNING_INTEGRATION_ENABLED=True)
    def test_model_failure_does_not_lose_inputs_or_write_a_prediction(self):
        snapshot=freeze_inputs(self.teacher,self.book.pk)[0]
        with patch('apps.academic.early_warning.worker.score_features',side_effect=ValueError('unavailable')):
            with self.assertRaises(ValueError):predict_frozen_input(self.teacher,snapshot.pk)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists())
        snapshot.refresh_from_db();self.assertTrue(snapshot.verify_integrity())

    def test_package_corruption_is_fail_closed(self):
        with patch('apps.academic.early_warning.contract.MODEL_SHA256','0'*64):self.assertEqual(self.report()['status'],'MODEL_UNAVAILABLE')

    def test_baseline_command_is_idempotent_and_does_not_run_predictions(self):
        output=io.StringIO();count=EarlyWarningSourceState.objects.count()
        call_command('prepare_early_warning',user=self.principal.username,capture_baseline=True,stdout=output)
        self.assertEqual(EarlyWarningSourceState.objects.count(),count)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertIn('integration remains disabled',output.getvalue())

    def test_features_match_original_training_code_in_the_isolated_environment(self):
        root=Path(settings.BASE_DIR)/'ml_training'
        python=root/('.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python')
        if not python.exists():self.skipTest('Isolated ML environment is not installed.')
        result=subprocess.run([str(python),'-I','-B',str(root/'verify_feature_mapping.py')],capture_output=True,text=True,timeout=60,
                              env={**os.environ,'OMP_NUM_THREADS':'1','OPENBLAS_NUM_THREADS':'1','MKL_NUM_THREADS':'1'})
        self.assertEqual(result.returncode,0,result.stderr[-1000:]);expected=json.loads(result.stdout)
        self.assertEqual(self.report()['rows'][0]['features'],expected['1'])
        for category in ['WW','PT']:self.status(category,'NOT_SUBMITTED',asof=self.cutoff)
        self.capture();self.assertEqual(self.report()['rows'][0]['features'],expected['2'])
        self.status('WW','SUBMITTED',submitted=self.start+timedelta(days=9));self.capture(seconds=2)
        self.assertEqual(self.report()['rows'][0]['features'],expected['3'])


    @override_settings(EARLY_WARNING_INTEGRATION_ENABLED=True)
    def test_real_isolated_model_roundtrip_uses_the_frozen_inputs_without_grade_changes(self):
        root=Path(settings.BASE_DIR)/'ml_training'
        python=root/('.venv/Scripts/python.exe' if os.name=='nt' else '.venv/bin/python')
        if not python.exists():self.skipTest('Isolated ML environment is not installed.')
        before=list(GradeScore.objects.filter(enrollment=self.enrollment).values('id','raw_score','submission_status','submitted_on'))
        snapshot=freeze_inputs(self.teacher,self.book.pk)[0]
        result=predict_frozen_input(self.teacher,snapshot.pk)
        self.assertEqual(result.model_sha256,MODEL_SHA256);self.assertTrue(result.output['research_only'])
        self.assertEqual(result.threshold,load_contract()['threshold']);self.assertTrue(result.verify_integrity())
        self.assertEqual(list(GradeScore.objects.filter(enrollment=self.enrollment).values('id','raw_score','submission_status','submitted_on')),before)
