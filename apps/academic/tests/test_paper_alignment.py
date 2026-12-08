"""Preparation acceptance tests. No training, real SMS or school-data writes."""
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from django.test import TestCase,override_settings
from django.urls import reverse
from django.utils import timezone
from . import test_grade_workspace as workspace_fixtures
from ..models import AttendanceRecord,AttendanceDayReview,AcademicObservation,GradingPeriod,GradeScore,SmsNotification,EarlyWarningModelPrediction
from ..grade_services import save_results
from ..early_warning.attendance_review import DayReviewForm,save_review
from ..early_warning.academic_observations import capture_observation
from ..early_warning.academic_readiness import report_for
from ml_training.grade_attendance.data_contract import validate_row


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False)
class PaperAlignmentTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        workspace_fixtures.UnifiedRecordTests.setUpTestData.__func__(cls)
        cls.guidance=get_user_model().objects.create_user(username='alignment_guidance',role='GUIDANCE')
        cls.today=timezone.localdate();cls.start=cls.today-timedelta(days=3)
        cls.period.start_date=cls.start;cls.period.end_date=cls.today-timedelta(days=1);cls.period.save()
        cls.next=GradingPeriod.objects.create(name='Next quarter',order=2,school_year=cls.year,
            start_date=cls.today+timedelta(days=1),end_date=cls.today+timedelta(days=50))

    def setUp(self):self.client.force_login(self.teacher)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def review(self,status='UNKNOWN',day=None,version=0,school=True,user=None):
        return save_review(user or self.teacher,self.section,day or self.start,{'version':version,
            'is_school_day':'yes' if school else 'no','reason':'Unit-test attendance evidence',
            'student_'+str(self.student.pk):status})
    def complete(self):
        self.policy.transmutation=[{'minimum':0,'grade':80}];self.policy.save()
        for score in GradeScore.objects.filter(enrollment=self.enrollment):
            score.raw_score=score.assessment.max_score;score.save()
        self.book.is_finalized=True;self.book.finalized_at=timezone.now();self.book.save()
        save_results(self.book,actor=self.teacher)
        self.review('PRESENT');self.review('ABSENT',day=self.start+timedelta(days=1))
        self.review(day=self.start+timedelta(days=2),school=False)

    def test_missing_scan_remains_unknown(self):
        form=DayReviewForm(section=self.section,day=self.start)
        self.assertEqual(form.fields['student_'+str(self.student.pk)].initial,'UNKNOWN')
        review=self.review();self.assertEqual(review.statuses[str(self.student.pk)],'UNKNOWN')
        self.assertEqual(AttendanceRecord.objects.count(),0);self.assertEqual(SmsNotification.objects.count(),0)

    def test_review_immutable_and_revision_preserves_old_evidence(self):
        first=self.review('PRESENT');self.assertTrue(first.verify_integrity())
        second=self.review('ABSENT',version=1)
        first.refresh_from_db();self.assertEqual(first.statuses[str(self.student.pk)],'PRESENT')
        self.assertEqual(second.version,2)
        with self.assertRaises(ValidationError):AttendanceDayReview.objects.filter(pk=first.pk).update(reason='changed')
        with self.assertRaises(ValidationError):first.delete()

    def test_stale_revision_is_rejected(self):
        self.review()
        with self.assertRaises(ValidationError):self.review('ABSENT',version=0)
        self.assertEqual(AttendanceDayReview.objects.count(),1)

    def test_qr_conflict_cannot_mark_absent(self):
        AttendanceRecord.objects.create(student=self.student,section=self.section,attendance_date=self.today,
            time_in=timezone.now(),recorded_by=self.teacher)
        with self.assertRaises(ValidationError):self.review('ABSENT',day=self.today)
        self.assertFalse(AttendanceDayReview.objects.exists())

    def test_non_school_day_has_no_absence(self):
        review=self.review('ABSENT',school=False)
        self.assertEqual(review.statuses[str(self.student.pk)],'UNKNOWN')

    def test_future_date_and_empty_reason_rejected(self):
        with self.assertRaises(ValidationError):self.review(day=self.today+timedelta(days=1))
        with self.assertRaises(ValidationError):save_review(self.teacher,self.section,self.start,{
            'version':0,'is_school_day':'yes','reason':' ','student_'+str(self.student.pk):'PRESENT'})

    def test_only_authorized_principal_and_teacher_review(self):
        for user in [self.other,self.guidance,self.ict]:
            with self.assertRaises(PermissionDenied):self.review(user=user)
        self.review(user=self.principal)

    def test_review_post_requires_confirmation_and_preserves_qr(self):
        data={'section':self.section.pk,'date':self.start.isoformat(),'version':0,'is_school_day':'yes',
            'reason':'Checked attendance register','student_'+str(self.student.pk):'PRESENT'}
        url=self.url('attendance_review')
        self.assertEqual(self.client.post(url,data).status_code,200)
        self.assertFalse(AttendanceDayReview.objects.exists())
        response=self.client.post(url,{**data,'confirm':'on'})
        self.assertEqual(response.status_code,302)
        self.assertEqual(AttendanceDayReview.objects.count(),1)
        self.assertFalse(AttendanceRecord.objects.exists());self.assertFalse(SmsNotification.objects.exists())

    def test_new_views_block_guidance_ict_and_other_teacher(self):
        for user in [self.guidance,self.ict,self.other]:
            self.client.force_login(user)
            self.assertIn(self.client.get(self.url('academic_readiness_export',self.book.pk)).status_code,[403,404])
        self.client.force_login(self.guidance)
        self.assertEqual(self.client.get(self.url('attendance_review')).status_code,403)

    def test_capture_requires_post_scope_and_confirmation(self):
        url=self.url('academic_observation_capture',self.book.pk)
        self.assertEqual(self.client.get(url).status_code,405)
        self.client.post(url,{});self.assertFalse(AcademicObservation.objects.exists())
        self.client.post(url,{'confirm':'on'});self.assertEqual(AcademicObservation.objects.count(),1)
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertFalse(SmsNotification.objects.exists())

    def test_numeric_observation_deduplicates_and_retains_grade_history(self):
        first=capture_observation(self.book,actor=self.teacher)
        self.assertEqual(capture_observation(self.book).pk,first.pk)
        score=GradeScore.objects.filter(enrollment=self.enrollment).first();score.raw_score=score.assessment.max_score;score.save()
        self.book.version+=1;self.book.save();second=capture_observation(self.book)
        self.assertNotEqual(first.pk,second.pk);self.assertTrue(first.verify_integrity())
        with self.assertRaises(ValidationError):first.delete()

    def test_grade_and_attendance_data_can_be_complete_without_claiming_model_ready(self):
        self.complete();report=report_for(self.book)
        self.assertEqual(report['messages'],[])
        self.assertEqual(report['data_ready_count'],1)
        self.assertEqual(report['rows'][0]['features'],{'attendance_rate':.5,'current_subject_grade':80})
        self.assertFalse(report['model_ready']);self.assertFalse(report['prediction_ready'])
        self.assertFalse(EarlyWarningModelPrediction.objects.exists());self.assertFalse(SmsNotification.objects.exists())

    def test_unknown_attendance_blocks_inputs(self):
        self.complete();self.review('UNKNOWN',version=1)
        report=report_for(self.book)
        self.assertEqual(report['data_ready_count'],0)
        self.assertIsNone(report['rows'][0]['features']['attendance_rate'])

    def test_missing_day_classification_blocks_complete_denominator(self):
        self.complete()
        self.period.start_date=self.start-timedelta(days=1);self.period.save()
        report=report_for(self.book)
        self.assertEqual(report['data_ready_count'],0);self.assertEqual(report['unclassified_dates'],1)

    def test_late_review_cannot_create_past_attendance_knowledge(self):
        earlier=timezone.now()-timedelta(seconds=3)
        self.review('PRESENT')
        report=report_for(self.book,at=earlier)
        self.assertEqual(report['unclassified_dates'],3)

    def test_unconfirmed_transmutation_never_substitutes_initial_grade(self):
        capture_observation(self.book)
        report=report_for(self.book)
        self.assertTrue(any('transmutation' in message for message in report['messages']))
        self.assertIsNone(report['rows'][0]['features']['current_subject_grade'])

    def test_target_period_must_be_future_and_consecutive(self):
        self.next.start_date=self.today;self.next.save()
        self.assertTrue(any('after the observation' in message for message in report_for(self.book)['messages']))

    def test_preparation_page_and_export_show_actual_scope_without_inference(self):
        self.complete()
        response=self.client.get(self.url('academic_readiness'),{'book':self.book.pk})
        self.assertContains(response,'No verified model package')
        data=self.client.get(self.url('academic_readiness_export',self.book.pk)).json()
        self.assertEqual(data['target'],'next_subject_grade_below_75')
        self.assertFalse(data['prediction_generated']);self.assertFalse(data['model_ready'])


class TrainingDataContractTests(TestCase):
    def row(self):
        return dict(student_key='anonymized-1',subject_key='MATH',source_period='2025-Q1',source_period_order='1',
            source_start='2025-01-01',source_end='2025-03-01',cutoff_at='2025-03-03T12:00:00+08:00',
            school_days='40',days_present='36',days_absent='4',attendance_observed_at='2025-03-02T10:00:00+08:00',
            current_subject_grade='82',grade_observed_at='2025-03-02T10:00:00+08:00',target_period='2025-Q2',
            target_period_order='2',target_start='2025-03-04',target_end='2025-05-20',target_subject_grade='74',
            target_observed_at='2025-05-21T10:00:00+08:00')

    def test_exact_target_and_features_exclude_future_grade(self):
        result=validate_row(self.row())
        self.assertEqual(result['features'],{'attendance_rate':.9,'current_subject_grade':82})
        self.assertEqual(result['label'],1)
        self.assertEqual(validate_row({**self.row(),'target_subject_grade':'75'})['label'],0)

    def test_future_predictor_or_same_period_outcome_is_rejected(self):
        for change in [{'grade_observed_at':'2025-03-05T10:00:00+08:00'},
                {'attendance_observed_at':'2025-03-05T10:00:00+08:00'},
                {'target_start':'2025-02-01'},{'target_period_order':'3'}]:
            with self.assertRaises(ValueError):validate_row({**self.row(),**change})

    def test_missing_unknown_negative_and_nonfinite_values_rejected(self):
        for change in [{'days_absent':'0'},{'school_days':'-1'},{'current_subject_grade':'NaN'},
                {'current_subject_grade':''},{'cutoff_at':'2025-03-03T12:00:00'}]:
            with self.assertRaises(ValueError):validate_row({**self.row(),**change})
