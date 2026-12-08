import csv
import io
import json
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.utils import timezone
from . import test_grade_workspace as fixtures
from ..models import GradeEnrollment, GradeAssessment, GradeScore, GradeResult, Student, Subject, TeachingAssignment, Gradebook


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class TeacherGradeReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):fixtures.UnifiedRecordTests.setUpTestData.__func__(cls)
    setUp=fixtures.UnifiedRecordTests.setUp
    url=fixtures.UnifiedRecordTests.url
    save=fixtures.UnifiedRecordTests.save
    all_scores=fixtures.UnifiedRecordTests.all_scores

    def test_tabs_and_filter_load_preserve_second_roster_page(self):
        for i in range(31):
            student=Student.objects.create(lrn=f'887777777{i:03}',first_name=f'Student{i:02}',last_name='Roster',section=self.section)
            enrollment=GradeEnrollment.objects.create(gradebook=self.book,student=student)
            GradeScore.objects.bulk_create([GradeScore(assessment=a,enrollment=enrollment) for a in self.book.assessments.all()])
        expected=None
        for tab in ['recording','computation','reports']:
            response=self.client.get(self.url('gradebook_detail',self.book.pk),{'page':2,'tab':tab})
            self.assertEqual(response.status_code,200)
            ids=[row['student'].pk for row in response.context['rows']]
            if expected is None:expected=ids
            self.assertEqual(ids,expected)
            self.assertEqual(response.context['metadata']['page'],2)
            for item in response.context['tabs']:self.assertIn('page=2',item['url'])
            self.assertContains(response,'data-grade-navigation')
        filters={'load':1,'school_year':self.year.pk,'grade':self.grade.pk,'section':self.section.pk,'subject':self.subject.pk,'period':self.period.pk,'page':2,'tab':'computation'}
        response=self.client.get(self.url('grades'),filters,follow=True)
        self.assertEqual(response.context['rows'].number,2)
        self.assertEqual(response.context['tab'],'computation')

    def test_legacy_period_does_not_offer_new_record_creation(self):
        self.year.grading_scheme='TERM';self.year.save()
        other=Subject.objects.create(code='ENG',name='English')
        TeachingAssignment.objects.create(teacher=self.teacher,section=self.section,subject=other)
        response=self.client.get(self.url('grades'),{'load':1,'school_year':self.year.pk,'grade':self.grade.pk,'section':self.section.pk,'subject':other.pk,'period':self.period.pk})
        self.assertIsNone(response.context['assignment'])
        self.assertContains(response,'This is a legacy period.')
        self.assertNotContains(response,'Create &amp; Save Record')
        self.assertEqual(Gradebook.objects.count(),1)

    def test_changed_or_cleared_filters_do_not_show_the_old_roster(self):
        response=self.client.get(self.url('gradebook_detail',self.book.pk),{'period':'','tab':'reports'})
        self.assertIsNone(response.context['book'])
        self.assertEqual(response.context['filters']['period'].value(),'')
        self.assertNotContains(response,'data-score=')
        self.assertContains(response,'Choose a school year, grade, section, subject and grading period above.')

    def test_removing_submission_only_assessment_warns_and_restores_metadata(self):
        score=self.all_scores()[0]
        response=self.save([{'id':score.pk,'submission_status':'SUBMITTED','submitted_on':timezone.localdate().isoformat(),'submission_as_of':''}])
        self.assertEqual(response.status_code,200)
        remove=self.url('grade_remove',self.book.pk,'assessment',score.assessment_id)
        self.assertContains(self.client.get(remove),'contains saved submission tracking')
        self.book.refresh_from_db()
        self.assertEqual(self.client.post(remove,{'version':self.book.version,'reason':'Check archive safety','confirm':'on'}).status_code,302)
        self.book.refresh_from_db()
        restore=self.url('grade_restore',self.book.pk,'assessment',score.assessment_id)
        self.assertEqual(self.client.post(restore,{'version':self.book.version,'reason':'Restore checked entry','confirm':'on'}).status_code,302)
        score.refresh_from_db();self.assertEqual(score.submission_status,'SUBMITTED');self.assertIsNone(score.raw_score)
        self.assertEqual(score.submitted_on,timezone.localdate())

    def test_kindergarten_submission_payload_cannot_be_silently_ignored(self):
        self.book.profile='KINDER';self.book.save()
        self.book.assessments.update(is_active=False)
        assessment=GradeAssessment.objects.create(gradebook=self.book,title='Shapes',category='KD',max_score=None,assessment_date=timezone.localdate(),due_date=timezone.localdate())
        score=GradeScore.objects.create(assessment=assessment,enrollment=self.enrollment)
        response=self.save([{'id':score.pk,'rating':'Developing','observation':'Observed','submission_status':'SUBMITTED','submitted_on':timezone.localdate().isoformat(),'submission_as_of':''}])
        self.assertEqual(response.status_code,400)
        score.refresh_from_db();self.assertEqual(score.descriptive_rating,'')

    def test_individual_score_form_uses_the_configured_examination_label(self):
        from ..grade_services import scoped_policy
        self.book.policy=scoped_policy(self.policy);self.book.save()
        assessment=self.book.assessments.get(category='QA')
        response=self.client.get(self.url('grade_score_entry',self.book.pk,assessment.pk))
        self.assertEqual(response.context['assessment_label'],'Examination')
        self.assertContains(response,'data-grade-form')

    @patch('django.utils.timezone.localdate',return_value=date(2026,11,15))
    def test_teacher_term_workflow_recomputes_exports_and_preserves_archived_scores(self,_date):
        from django.core.management import call_command
        call_command('configure_deped_calendar',apply=True,stdout=io.StringIO())
        period=self.year.grading_periods.get(grading_scheme='TERM',order=2)
        response=self.client.post(self.url('gradebook_create'),{'assignment':self.assignment.pk,'period':period.pk})
        self.assertEqual(response.status_code,302,response.content)
        book=Gradebook.objects.get(period=period)
        self.assertEqual(list(book.enrollments.values_list('student_id',flat=True)),[self.student.pk])
        for category,maximum in [('WW',20),('PT',50),('QA',50)]:
            book.refresh_from_db()
            response=self.client.post(self.url('grade_assessment_create',book.pk),{'version':book.version,'title':category+' checked assessment','category':category,'max_score':maximum,'assessment_date':'2026-11-13','due_date':'2026-11-13'})
            self.assertEqual(response.status_code,302,response.content)
        book.refresh_from_db()
        scores=list(GradeScore.objects.filter(assessment__gradebook=book).select_related('assessment').order_by('assessment_id'))
        response=self.client.post(self.url('grade_record_save',book.pk),json.dumps({'version':book.version,'reason':'Teacher workflow check','changes':[{'id':s.pk,'value':value,'submission_status':'SUBMITTED','submitted_on':'2026-11-15','submission_as_of':''} for s,value in zip(scores,['18','45','40'])]}),content_type='application/json')
        self.assertEqual(response.status_code,200,response.content)
        result=GradeResult.objects.get(enrollment__gradebook=book)
        self.assertEqual(result.initial_grade,Decimal('87'));self.assertIsNone(result.quarterly_grade)
        for tab in ['recording','computation','reports']:
            response=self.client.get(self.url('gradebook_detail',book.pk),{'tab':tab})
            self.assertEqual(response.status_code,200)
            self.assertContains(response,'87.00')
        # Changing highest possible score updates calculations without editing raw scores.
        book.refresh_from_db();assessment=scores[0].assessment
        response=self.client.post(self.url('grade_assessment_edit',book.pk,assessment.pk),{'version':book.version,'title':assessment.title,'category':'WW','max_score':40,'assessment_date':'2026-11-13','due_date':'2026-11-13','reason':'Correct maximum'})
        self.assertEqual(response.status_code,302)
        result.refresh_from_db();self.assertEqual(result.initial_grade,78)
        book.refresh_from_db()
        response=self.client.post(self.url('grade_remove',book.pk,'assessment',scores[1].assessment_id),{'version':book.version,'reason':'Archive duplicate task','confirm':'on'})
        self.assertEqual(response.status_code,302)
        result.refresh_from_db();self.assertIsNone(result.initial_grade)
        book.refresh_from_db()
        self.assertEqual(self.client.post(self.url('grade_restore',book.pk,'assessment',scores[1].assessment_id),{'version':book.version,'reason':'Restore original task','confirm':'on'}).status_code,302)
        result.refresh_from_db();self.assertEqual(result.initial_grade,78)
        scores[1].refresh_from_db();self.assertEqual(scores[1].raw_score,45)
        csv_response=self.client.get(self.url('grade_export',book.pk),{'report':'history'})
        rows=list(csv.reader(io.StringIO(csv_response.content.decode('utf-8-sig'))))
        self.assertEqual(rows[2][0],str(self.student.pk));self.assertIn('78.00',rows[2]);self.assertIn('Term 2 Term Grade',rows[1])
        self.assertContains(self.client.get(self.url('grade_print',book.pk),{'report':'history'}),'Academic Term Report')
        self.client.force_login(self.principal)
        self.assertContains(self.client.get(self.url('gradebook_detail',book.pk),{'tab':'computation'}),'78.00')
        book.refresh_from_db()
        denied=self.client.post(self.url('grade_record_save',book.pk),json.dumps({'version':book.version,'reason':'Not allowed','changes':[]}),content_type='application/json')
        self.assertEqual(denied.status_code,403)
