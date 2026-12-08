import json
from datetime import timedelta
from unittest.mock import patch
from decimal import Decimal
from django.contrib.admin.models import LogEntry
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from django.contrib.auth import get_user_model
from django.db import connection
from django.test.utils import CaptureQueriesContext
from ..models import SchoolYear, GradeLevel, ClassSection, Subject, TeachingAssignment, GradingPeriod, Student, Gradebook, GradeEnrollment, GradeAssessment, GradeScore, GradePolicy, GradeResult, GradeSubjectRule
from ..grade_services import grade_rows, academic_history, subject_profile
from ..grade_forms import PolicyForm


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class UnifiedRecordTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User=get_user_model()
        cls.teacher=User.objects.create_user(username='record_teacher',role='TEACHER')
        cls.principal=User.objects.create_user(username='record_principal',role='ADMIN')
        cls.other=User.objects.create_user(username='record_other',role='TEACHER')
        cls.ict=User.objects.create_user(username='record_ict',role='ICT')
        cls.year=SchoolYear.objects.create(name='2026-2027',is_active=True)
        cls.grade=GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.section=ClassSection.objects.create(name='A',grade_level=cls.grade,school_year=cls.year)
        cls.subject=Subject.objects.create(code='MATH',name='Mathematics')
        cls.assignment=TeachingAssignment.objects.create(teacher=cls.teacher,section=cls.section,subject=cls.subject)
        cls.period=GradingPeriod.objects.create(name='Quarter 1',order=1,school_year=cls.year)
        cls.student=Student.objects.create(lrn='999999999001',first_name='Juan',last_name='Demo',section=cls.section)
        cls.policy=GradePolicy.objects.filter(is_default=True).first()
        cls.book=Gradebook.objects.create(teacher=cls.teacher,subject=cls.subject,section=cls.section,period=cls.period,profile='MATH_SCIENCE',policy=cls.policy)
        cls.enrollment=GradeEnrollment.objects.create(gradebook=cls.book,student=cls.student)
        for code,maximum in [('WW',20),('PT',50),('QA',50)]:
            a=GradeAssessment.objects.create(gradebook=cls.book,title=code+' test',category=code,max_score=maximum,assessment_date=timezone.localdate(),due_date=timezone.localdate())
            GradeScore.objects.create(assessment=a,enrollment=cls.enrollment)

    def setUp(self):self.client.force_login(self.teacher)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def save(self,changes,**overrides):
        self.book.refresh_from_db()
        return self.client.post(self.url('grade_record_save',self.book.pk),json.dumps({'version':self.book.version,'reason':'Checked papers','changes':changes,**overrides}),content_type='application/json')
    def all_scores(self):return list(GradeScore.objects.filter(enrollment=self.enrollment).select_related('assessment').order_by('assessment_id'))

    def test_workspace_has_unified_table_tabs_and_no_summary(self):
        response=self.client.get(self.url('gradebook_detail',self.book.pk))
        for label in ['Grade Recording','Grade Computation','Grade Reports','WW1','PT1','QA1','Save Record','Print Class Record','Export Grades']:self.assertContains(response,label)
        self.assertNotContains(response,'Class Average')
        self.assertNotContains(response,'Grade Summary')
        self.assertContains(response,'gw-table',count=1)

    def test_atomic_save_persists_initial_and_history(self):
        changes=[{'id':s.pk,'value':v} for s,v in zip(self.all_scores(),['18','45','40'])]
        response=self.save(changes);self.assertEqual(response.status_code,200,response.content)
        result=GradeResult.objects.get(enrollment=self.enrollment)
        self.assertEqual(result.initial_grade,Decimal('88'))
        self.assertIsNone(result.quarterly_grade)
        self.assertEqual(result.remarks,'Policy pending')
        self.assertEqual(len(academic_history(self.teacher,self.student.pk)),1)
        self.assertEqual(academic_history(self.other,self.student.pk),[])
        self.assertTrue(LogEntry.objects.filter(change_message__contains='Checked papers').exists())

    def test_invalid_second_cell_preserves_first_and_version(self):
        scores=self.all_scores()
        self.assertEqual(self.save([{'id':scores[0].pk,'value':'18'},{'id':scores[1].pk,'value':'51'}]).status_code,400)
        self.assertFalse(GradeScore.objects.exclude(raw_score=None).exists())
        self.book.refresh_from_db();self.assertEqual(self.book.version,1)

    def test_stale_and_duplicate_payloads_rejected(self):
        s=self.all_scores()[0]
        self.assertEqual(self.save([{'id':s.pk,'value':'18'}],version=0).status_code,409)
        self.assertEqual(self.save([{'id':s.pk,'value':'18'},{'id':s.pk,'value':'19'}]).status_code,400)

    def test_negative_nan_excess_precision_rejected(self):
        s=self.all_scores()[0]
        for value in ['-1','NaN','Infinity','1.001']:
            self.assertEqual(self.save([{'id':s.pk,'value':value}]).status_code,400)

    def test_missing_value_cannot_clear_recorded_score(self):
        score=self.all_scores()[0]
        self.assertEqual(self.save([{'id':score.pk,'value':'18'}]).status_code,200)
        self.book.refresh_from_db();version=self.book.version
        response=self.save([{'id':score.pk}])
        self.assertEqual(response.status_code,400)
        score.refresh_from_db();self.book.refresh_from_db()
        self.assertEqual(score.raw_score,18);self.assertEqual(self.book.version,version)
        self.assertEqual(self.save([{'id':score.pk,'value':''}]).status_code,200)
        score.refresh_from_db();self.assertIsNone(score.raw_score)

    def test_result_failure_rolls_back_scores_audit_and_version(self):
        score=self.all_scores()[0];logs=LogEntry.objects.count()
        with patch('apps.academic.grade_workspace.save_results',side_effect=ValueError('Calculation failed')):
            with self.assertRaises(ValueError):self.save([{'id':score.pk,'value':'18'}])
        score.refresh_from_db();self.book.refresh_from_db()
        self.assertIsNone(score.raw_score);self.assertEqual(self.book.version,1)
        self.assertEqual(LogEntry.objects.count(),logs)

    def test_teacher_filter_options_preserve_history_and_exclude_unassigned(self):
        foreign=Subject.objects.create(code='OTHER',name='Other Subject')
        response=self.client.get(self.url('grades'))
        subjects=list(response.context['filters'].fields['subject'].queryset)
        self.assertIn(self.subject,subjects);self.assertNotIn(foreign,subjects)
        self.assignment.is_active=False;self.assignment.save()
        response=self.client.get(self.url('grades'))
        self.assertIn(self.subject,response.context['filters'].fields['subject'].queryset)

    def test_bulk_save_reads_scores_in_batches(self):
        a=self.book.assessments.get(category='WW')
        for i in range(10):
            student=Student.objects.create(lrn=f'888888888{i:03}',first_name=f'Learner{i}',last_name='Bulk',section=self.section)
            enrollment=GradeEnrollment.objects.create(gradebook=self.book,student=student)
            GradeScore.objects.create(assessment=a,enrollment=enrollment)
        changes=[{'id':s.pk,'value':'18'} for s in a.scores.all()]
        with CaptureQueriesContext(connection) as queries:response=self.save(changes)
        self.assertEqual(response.status_code,200)
        reads=[q for q in queries if q['sql'].lstrip().upper().startswith('SELECT') and 'FROM "academic_gradescore"' in q['sql']]
        self.assertLessEqual(len(reads),2)
        self.assertEqual(a.scores.filter(raw_score=18).count(),11)

    def test_principal_readonly_and_other_teacher_isolation(self):
        self.client.force_login(self.principal)
        self.assertEqual(self.save([]).status_code,403)
        self.assertContains(self.client.get(self.url('gradebook_detail',self.book.pk)),'read-only')
        self.client.force_login(self.other)
        self.assertEqual(self.save([]).status_code,404)
        self.assertEqual(self.client.get(self.url('grade_print',self.book.pk)).status_code,404)
        self.client.force_login(self.ict)
        self.assertEqual(self.client.get(self.url('grade_settings')).status_code,403)

    def test_archive_restore_assessment_retains_scores(self):
        s=self.all_scores()[0];self.save([{'id':s.pk,'value':'18'}]);self.book.refresh_from_db()
        remove=self.url('grade_remove',self.book.pk,'assessment',s.assessment_id)
        self.assertContains(self.client.get(remove),'contains recorded scores')
        self.assertEqual(self.client.post(remove,{'version':self.book.version,'reason':'Duplicate column','confirm':'on'}).status_code,302)
        s.refresh_from_db();self.assertEqual(s.raw_score,18)
        self.assertEqual(len(grade_rows(self.book)[0]),2)
        self.assertEqual(self.save([{'id':s.pk,'value':'19'}]).status_code,400)
        self.book.refresh_from_db()
        self.assertEqual(self.client.post(self.url('grade_restore',self.book.pk,'assessment',s.assessment_id),{'version':self.book.version,'reason':'Restore column','confirm':'on'}).status_code,302)
        self.assertEqual(len(grade_rows(self.book)[0]),3)
        s.refresh_from_db();self.assertEqual(s.raw_score,18)

    def test_archive_restore_student_prevents_duplicates(self):
        self.save([{'id':self.all_scores()[0].pk,'value':'18'}]);self.book.refresh_from_db()
        self.assertEqual(self.client.post(self.url('grade_remove',self.book.pk,'student',self.enrollment.pk),{'version':self.book.version,'reason':'Moved class','confirm':'on'}).status_code,302)
        self.assertEqual(len(grade_rows(self.book)[1]),0)
        self.book.refresh_from_db()
        self.assertEqual(self.client.post(self.url('grade_student_add',self.book.pk),{'version':self.book.version,'student':self.student.pk}).status_code,302)
        self.assertEqual(GradeEnrollment.objects.filter(student=self.student).count(),1)
        self.assertEqual(GradeScore.objects.get(pk=self.all_scores()[0].pk).raw_score,18)

    def test_policy_pending_and_confirmed_versions(self):
        self.client.force_login(self.principal)
        payload={'name':'School confirmed test policy','weights':json.dumps({'LANGUAGE':[30,50,20],'MATH_SCIENCE':[40,40,20],'SKILLS':[20,60,20]}),'transmutation':json.dumps([{'minimum':0,'grade':60},{'minimum':80,'grade':90}]),'passing_grade':75,'reference':'Isolated test fixture only','activate':'on'}
        self.assertEqual(self.client.post(self.url('grade_settings'),payload).status_code,302)
        policy=GradePolicy.objects.get(name=payload['name'])
        self.book.refresh_from_db();self.assertNotEqual(self.book.policy_id,policy.pk)
        self.client.force_login(self.teacher)
        self.assertEqual(self.client.post(self.url('grade_policy',self.book.pk),{'version':self.book.version,'policy':policy.pk,'reason':'Confirmed school policy'}).status_code,302)
        self.save([{'id':s.pk,'value':v} for s,v in zip(self.all_scores(),['18','45','40'])])
        result=GradeResult.objects.get(enrollment=self.enrollment)
        self.assertEqual(result.quarterly_grade,90);self.assertEqual(result.remarks,'Passed')

    def test_invalid_policy_rejected(self):
        weights={'LANGUAGE':[30,50,20],'MATH_SCIENCE':[40,40,20],'SKILLS':[20,60,20]}
        payload={'name':'Invalid','weights':weights,'transmutation':[{'minimum':1,'grade':80}],'passing_grade':75}
        self.assertFalse(PolicyForm(payload).is_valid())
        payload['transmutation']=[];payload['weights']={**weights,'LANGUAGE':[30,50,30]}
        self.assertFalse(PolicyForm(payload).is_valid())
        payload['weights']=weights;self.assertTrue(PolicyForm(payload).is_valid())

    def test_custom_subject_needs_mapping_not_guessed(self):
        subject=Subject.objects.create(code='CUSTOM',name='Research Methods')
        self.assertIsNone(subject_profile(subject,self.section))
        GradeSubjectRule.objects.create(subject=subject,profile='LANGUAGE',updated_by=self.principal)
        self.assertEqual(subject_profile(subject,self.section),'LANGUAGE')

    def test_kindergarten_separate_descriptive_flow(self):
        kinder=GradeLevel.objects.create(name='Kindergarten',level_order=0,department='KINDER')
        self.section.grade_level=kinder;self.section.save()
        self.assertEqual(subject_profile(self.subject,self.section),'KINDER')
        self.book.profile='KINDER';self.book.save()
        self.book.assessments.all().update(is_active=False)
        response=self.client.post(self.url('grade_assessment_create',self.book.pk),{'title':'Recognizes shapes','assessment_date':str(timezone.localdate()),'due_date':str(timezone.localdate()),'version':1})
        self.assertEqual(response.status_code,302)
        a=self.book.assessments.get(is_active=True);self.assertEqual(a.category,'KD');self.assertIsNone(a.max_score)
        s=a.scores.get();response=self.save([{'id':s.pk,'rating':'Developing','observation':'Names circles independently.'}])
        self.assertEqual(response.status_code,200,response.content)
        result=GradeResult.objects.get(enrollment=self.enrollment)
        self.assertIsNone(result.initial_grade);self.assertIsNone(result.quarterly_grade)
        self.assertEqual(result.remarks,'Descriptive assessment')

    def test_filters_print_export_and_tabs(self):
        response=self.client.get(self.url('grades'),{'load':1,'school_year':self.year.pk,'grade':self.grade.pk,'section':self.section.pk,'subject':self.subject.pk,'period':self.period.pk})
        self.assertRedirects(response,self.url('gradebook_detail',self.book.pk))
        for tab in ['computation','reports']:self.assertEqual(self.client.get(self.url('gradebook_detail',self.book.pk),{'tab':tab}).status_code,200)
        self.assertContains(self.client.get(self.url('grade_print',self.book.pk)),'Class Record')
        self.assertIn('Quarterly Grade',self.client.get(self.url('grade_export',self.book.pk)).content.decode('utf-8-sig'))

    def test_all_tabs_work_without_loaded_record_and_keep_partial_filters(self):
        for tab in ['recording','computation','reports']:
            response=self.client.get(self.url('grades'),{'tab':tab,'school_year':self.year.pk,'grade':self.grade.pk})
            self.assertEqual(response.context['tab'],tab)
            self.assertEqual(str(response.context['filters']['school_year'].value()),str(self.year.pk))
            self.assertContains(response,'data-grade-tab',count=4)
            self.assertEqual(sum(t['active'] for t in response.context['tabs']),1)

    def test_load_record_preserves_computation_or_reports_tab(self):
        for tab in ['computation','reports']:
            response=self.client.get(self.url('grades'),{'load':1,'tab':tab,'school_year':self.year.pk,'grade':self.grade.pk,'section':self.section.pk,'subject':self.subject.pk,'period':self.period.pk})
            self.assertRedirects(response,self.url('gradebook_detail',self.book.pk)+'?tab='+tab)

    def test_reports_match_saved_computation_and_show_missing_quarter(self):
        self.save([{'id':s.pk,'value':v} for s,v in zip(self.all_scores(),['18','45','40'])])
        GradingPeriod.objects.create(name='Quarter 2',order=2,school_year=self.year)
        response=self.client.get(self.url('gradebook_detail',self.book.pk),{'tab':'reports'})
        row=response.context['report_rows'][0]
        self.assertEqual(row['student'].pk,self.student.pk)
        self.assertEqual(row['cells'][0]['initial'],Decimal('88'))
        self.assertEqual(row['cells'][0]['status'],'Policy pending')
        self.assertIsNone(row['cells'][1]['grade'])
        self.assertEqual(row['cells'][1]['status'],'No saved result')
        exported=self.client.get(self.url('grade_export',self.book.pk),{'report':'history'}).content.decode('utf-8-sig')
        self.assertIn('88.00',exported);self.assertIn('Quarter 2 Status',exported)
        self.assertContains(self.client.get(self.url('grade_print',self.book.pk),{'report':'history'}),'88.00')

    def test_finalization_requires_complete_confirmed_results_and_can_reopen(self):
        target=self.url('grade_finalize',self.book.pk)
        response=self.client.post(target,{'version':1,'reason':'Reviewed papers','confirm':'on'})
        self.assertContains(response,'Cannot finalize')
        policy=GradePolicy.objects.create(name='Test fixture policy',weights=self.policy.weights,transmutation=[{'minimum':0,'grade':60},{'minimum':80,'grade':90}])
        self.book.policy=policy;self.book.save()
        self.save([{'id':s.pk,'value':v} for s,v in zip(self.all_scores(),['18','45','40'])])
        self.book.refresh_from_db()
        self.assertEqual(self.client.post(target,{'version':self.book.version,'reason':'Reviewed all results','confirm':'on'}).status_code,302)
        self.book.refresh_from_db();self.assertTrue(self.book.is_finalized)
        self.assertEqual(self.save([]).status_code,403)
        self.assertEqual(self.client.post(self.url('grade_assessment_create',self.book.pk),{}).status_code,403)
        records=self.client.get(self.url('grade_finalized_history',self.student.pk)).json()['records']
        self.assertEqual(len(records),1);self.assertTrue(records[0]['finalized'])
        self.assertEqual(records[0]['student_id'],self.student.pk)
        response=self.client.get(self.url('gradebook_detail',self.book.pk),{'tab':'reports'})
        self.assertEqual(response.context['report_rows'][0]['cells'][0]['status'],'Finalized')
        self.assertEqual(self.client.post(target,{'version':self.book.version,'reason':'Correct checked score','confirm':'on'}).status_code,302)
        self.book.refresh_from_db();self.assertFalse(self.book.is_finalized)
        self.assertEqual(self.client.get(self.url('grade_finalized_history',self.student.pk)).json()['records'],[])

    def test_finalization_and_history_permissions(self):
        self.client.force_login(self.principal)
        self.assertEqual(self.client.post(self.url('grade_finalize',self.book.pk),{}).status_code,403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url('grade_finalized_history',self.student.pk)).status_code,404)
        self.assertEqual(self.client.get(self.url('grade_finalize',self.book.pk)).status_code,404)

    def test_edit_keeps_existing_assessment_category(self):
        a=self.book.assessments.get(category='PT')
        response=self.client.get(self.url('grade_assessment_edit',self.book.pk,a.pk))
        self.assertEqual(response.context['form']['category'].value(),'PT')

    def test_assessment_respects_year_dates_when_quarter_dates_are_blank(self):
        today=timezone.localdate()
        self.year.start_date=today-timedelta(days=5);self.year.end_date=today+timedelta(days=5);self.year.save()
        response=self.client.post(self.url('grade_assessment_create',self.book.pk),{'title':'Outside year','category':'WW','max_score':20,'assessment_date':str(today-timedelta(days=6)),'due_date':str(today),'version':1})
        self.assertEqual(response.status_code,200)
        self.assertIn('assessment_date',response.context['form'].errors)
        self.assertEqual(self.book.assessments.count(),3)

    def test_adjacent_previous_period_is_scoped_and_versioned(self):
        from ..grade_services import save_results
        GradeScore.objects.filter(enrollment=self.enrollment).update(raw_score=10)
        save_results(self.book)
        original=GradeResult.objects.get(enrollment=self.enrollment)
        original.quarterly_grade=80;original.save()
        period=GradingPeriod.objects.create(name='Quarter 2',order=2,school_year=self.year)
        book=Gradebook.objects.create(teacher=self.teacher,subject=self.subject,section=self.section,period=period,profile='MATH_SCIENCE',policy=self.policy)
        e=GradeEnrollment.objects.create(gradebook=book,student=self.student)
        GradeResult.objects.create(enrollment=e,book_version=book.version,initial_grade=90,quarterly_grade=90,remarks='Passed',components=[])
        history=academic_history(self.teacher,self.student.pk)
        self.assertEqual(history[-1]['previous_quarterly_grade'],80)
        self.assertEqual(history[-1]['change_from_previous'],10)
        self.book.version+=1;self.book.save()
        history=academic_history(self.teacher,self.student.pk)
        self.assertIsNone(history[-1]['previous_quarterly_grade'])
