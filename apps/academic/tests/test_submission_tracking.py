import json
from datetime import timedelta
from decimal import Decimal
from django.contrib.admin.models import LogEntry
from django.test import TestCase, override_settings
from django.utils import timezone
from . import test_grade_workspace as fixtures
from ..models import GradeScore, GradeResult
from ..submission_tracking import SubmissionForm


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class SubmissionTrackingTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixtures.UnifiedRecordTests.setUpTestData.__func__(cls)
        cls.book.assessments.update(assessment_date=timezone.localdate()-timedelta(days=10), due_date=timezone.localdate()-timedelta(days=5))
    setUp=fixtures.UnifiedRecordTests.setUp
    url=fixtures.UnifiedRecordTests.url
    save=fixtures.UnifiedRecordTests.save
    all_scores=fixtures.UnifiedRecordTests.all_scores

    def tracking(self,status='SUBMITTED',date=None,asof=''):
        return {'submission_status':status,'submitted_on':date if date is not None else timezone.localdate().isoformat(),'submission_as_of':asof}

    def test_score_does_not_infer_submission_or_erase_confirmation(self):
        score=self.all_scores()[0]
        self.assertEqual(self.save([{'id':score.pk,'value':'0'}]).status_code,200)
        score.refresh_from_db()
        self.assertEqual(score.submission_status,'UNKNOWN');self.assertIsNone(score.submitted_on)
        self.assertEqual(self.save([{'id':score.pk,**self.tracking('NOT_SUBMITTED','',timezone.localdate().isoformat())}]).status_code,200)
        self.assertEqual(self.save([{'id':score.pk,'value':'18'}]).status_code,200)
        score.refresh_from_db();self.assertEqual(score.submission_status,'NOT_SUBMITTED')

    def test_metadata_only_save_preserves_raw_timestamp_and_computation(self):
        scores=self.all_scores()
        self.assertEqual(self.save([{'id':s.pk,'value':v} for s,v in zip(scores,['18','45','40'])]).status_code,200)
        score=scores[0];score.refresh_from_db();encoded_at=score.recorded_at
        initial=GradeResult.objects.get(enrollment=self.enrollment).initial_grade
        self.assertEqual(self.save([{'id':score.pk,**self.tracking()}]).status_code,200)
        score.refresh_from_db()
        self.assertEqual(score.raw_score,18);self.assertEqual(score.recorded_at,encoded_at)
        self.assertEqual(score.submission_recorded_by,self.teacher)
        self.assertIsNotNone(score.submission_recorded_at)
        self.assertEqual(GradeResult.objects.get(enrollment=self.enrollment).initial_grade,initial)
        self.assertTrue(LogEntry.objects.filter(change_message__contains='previous_submission').exists())

    def test_late_submission_without_score_is_saved_as_actual_date(self):
        score=self.all_scores()[0]
        self.assertEqual(self.save([{'id':score.pk,**self.tracking()}]).status_code,200)
        score.refresh_from_db()
        self.assertEqual(score.submitted_on,timezone.localdate());self.assertIsNone(score.raw_score)
        self.assertGreater(score.submitted_on,score.assessment.due_date)
        self.assertIsNone(score.recorded_at)

    def test_missing_future_and_conflicting_dates_are_rejected_atomically(self):
        scores=self.all_scores()
        invalid=[self.tracking(date=''),self.tracking(date=(timezone.localdate()+timedelta(days=1)).isoformat()),
                 self.tracking(date=(timezone.localdate()-timedelta(days=11)).isoformat()),
                 self.tracking('NOT_SUBMITTED',''),self.tracking('UNKNOWN'),self.tracking(asof=timezone.localdate().isoformat())]
        for payload in invalid:
            with self.subTest(payload=payload):
                response=self.save([{'id':scores[0].pk,'value':'18'},{'id':scores[1].pk,**payload}])
                self.assertEqual(response.status_code,400,response.content)
        self.assertFalse(GradeScore.objects.exclude(raw_score=None).exists())
        self.assertFalse(GradeScore.objects.exclude(submission_status='UNKNOWN').exists())
        self.book.refresh_from_db();self.assertEqual(self.book.version,1)

    def test_partial_payload_cannot_clear_submission(self):
        s=self.all_scores()[0]
        self.assertEqual(self.save([{'id':s.pk,**self.tracking()}]).status_code,200)
        self.assertEqual(self.save([{'id':s.pk,'submission_status':'UNKNOWN'}]).status_code,400)
        s.refresh_from_db();self.assertEqual(s.submission_status,'SUBMITTED')
        self.assertEqual(self.save([{'id':s.pk,**self.tracking('UNKNOWN','')}]).status_code,200)
        s.refresh_from_db();self.assertIsNone(s.submitted_on)

    def test_malformed_json_date_types_return_validation_error(self):
        s=self.all_scores()[0]
        for value in [['2026-11-13'], {'date':'2026-11-13'}, True, 123]:
            response=self.save([{'id':s.pk,**self.tracking(date=value)}])
            self.assertEqual(response.status_code,400,response.content)
        s.refresh_from_db();self.assertEqual(s.submission_status,'UNKNOWN')

    def test_noop_does_not_increment_version_or_review_timestamp(self):
        s=self.all_scores()[0];self.save([{'id':s.pk,**self.tracking()}]);s.refresh_from_db();stamp=s.submission_recorded_at
        self.book.refresh_from_db();version=self.book.version
        response=self.save([{'id':s.pk,**self.tracking()}]);self.assertEqual(response.json()['saved'],0)
        s.refresh_from_db();self.book.refresh_from_db()
        self.assertEqual(s.submission_recorded_at,stamp);self.assertEqual(self.book.version,version)

    def test_principal_readonly_other_teacher_and_finalized_guard(self):
        s=self.all_scores()[0]
        self.client.force_login(self.principal)
        page=self.client.get(self.url('gradebook_detail',self.book.pk))
        self.assertContains(page,'Unknown / not reviewed');self.assertNotContains(page,'data-submission-status')
        self.assertEqual(self.save([{'id':s.pk,**self.tracking()}]).status_code,403)
        self.client.force_login(self.other);self.assertEqual(self.save([{'id':s.pk,**self.tracking()}]).status_code,404)
        self.client.force_login(self.teacher);self.book.is_finalized=True;self.book.save()
        self.assertEqual(self.save([{'id':s.pk,**self.tracking()}]).status_code,403)

    def test_both_entry_points_share_saved_submission_and_stale_guard(self):
        s=self.all_scores()[0];self.book.refresh_from_db()
        url=self.url('grade_score_entry',self.book.pk,s.assessment_id)
        payload={'version':self.book.version,'reason':'Checked actual submission',f'score_{s.pk}':'18',
                 f'status_{s.pk}':'SUBMITTED',f'submitted_{s.pk}':timezone.localdate().isoformat(),f'asof_{s.pk}':''}
        self.assertEqual(self.client.post(url,payload).status_code,302)
        self.assertContains(self.client.get(self.url('gradebook_detail',self.book.pk)),'Submitted')
        self.assertEqual(self.save([{'id':s.pk,**self.tracking('UNKNOWN','')}],version=1).status_code,409)
        s.refresh_from_db();self.assertEqual(s.submission_status,'SUBMITTED')
        # Legacy score-only form clients must retain explicit submission dates.
        self.book.refresh_from_db();payload['version']=self.book.version
        del payload[f'status_{s.pk}'];del payload[f'asof_{s.pk}'];payload[f'score_{s.pk}']='19'
        self.assertEqual(self.client.post(url,payload).status_code,302)
        s.refresh_from_db();self.assertEqual(s.submission_status,'SUBMITTED');self.assertEqual(s.raw_score,19)

    def test_form_missing_dates_and_assessment_date_edit_cannot_break_history(self):
        s=self.all_scores()[0]
        url=self.url('grade_score_entry',self.book.pk,s.assessment_id)
        response=self.client.post(url,{'version':1,'reason':'Missing actual date',f'score_{s.pk}':'18',f'status_{s.pk}':'SUBMITTED',f'submitted_{s.pk}':'',f'asof_{s.pk}':''})
        self.assertEqual(response.status_code,200);self.assertContains(response,'Enter the actual submission date.')
        recorded=(timezone.localdate()-timedelta(days=2)).isoformat()
        self.assertEqual(self.save([{'id':s.pk,**self.tracking(date=recorded)}]).status_code,200)
        self.book.refresh_from_db();a=s.assessment
        response=self.client.post(self.url('grade_assessment_edit',self.book.pk,a.pk),{'version':self.book.version,'title':a.title,'category':a.category,'max_score':a.max_score,
            'assessment_date':timezone.localdate(),'due_date':timezone.localdate(),'reason':'Change date'})
        self.assertEqual(response.status_code,200);self.assertContains(response,'existing submission or confirmation date')
