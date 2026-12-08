"""Regressions for bugs found in the cross-role QA audit; no external delivery."""
import csv,io
from datetime import timedelta
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import TestCase,override_settings
from django.urls import reverse
from django.utils import timezone
from ..models import GradeLevel,EarlyWarningModelPrediction,InterventionCase,AttendanceRecord,GradeResult,Gradebook,GradeScore,SmsNotification
from ..early_warning.research_services import prepare,analyze
from ..early_warning.research_contract import contract


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,EARLY_WARNING_INTEGRATION_ENABLED=True)
class SystemQARegressionTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        for role,name in [('ADMIN','principal'),('TEACHER','teacher'),('TEACHER','other'),('GUIDANCE','guidance'),('GUIDANCE','foreign_guidance'),('ICT','ict')]:
            setattr(cls,name,users.objects.create_user(username='system_qa_'+name,role=role))
        GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.book=prepare(cls.principal,cls.teacher);cls.foreign=prepare(cls.principal,cls.other)
        def score(features):
            spec=contract();value=.1 if features['current_grade_percent']>=80 else .9
            return {'status':'scored','training_dataset':'UCI Student Performance','model_version':spec['model_version'],
                'uncalibrated_model_score':value,'research_threshold':spec['threshold'],'research_prediction':'non_success' if value>=spec['threshold'] else 'success',
                'research_only':True,'school_validated':False,'automatic_school_action':False}
        with patch('apps.academic.early_warning.research_services.score',side_effect=score):
            analyze(cls.principal,cls.book.pk);analyze(cls.principal,cls.foreign.pk)
        cls.case=InterventionCase.objects.filter(prediction__snapshot__enrollment__gradebook=cls.book).first()
        InterventionCase.objects.filter(pk=cls.case.pk).update(assigned_to=cls.guidance)
        InterventionCase.objects.exclude(pk=cls.case.pk).update(assigned_to=cls.foreign_guidance)
        cls.student=cls.case.prediction.snapshot.enrollment.student
        cls.student.first_name='Assigned learner';cls.student.save()
        cls.private=cls.foreign.enrollments.first().student
        cls.private.first_name='PRIVATE OTHER LEARNER';cls.private.save()
        cls.today=timezone.localdate()
        cls.scan=AttendanceRecord.objects.create(student=cls.student,section=cls.book.section,attendance_date=cls.today,time_in=timezone.now(),recorded_by=cls.teacher)
        AttendanceRecord.objects.create(student=cls.private,section=cls.foreign.section,attendance_date=cls.today,time_in=timezone.now(),recorded_by=cls.other)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def rows(self,response):return list(csv.reader(io.StringIO(response.content.decode('utf-8-sig'))))
    def test_teacher_reports_use_saved_own_books_and_csv(self):
        self.client.force_login(self.teacher)
        page=self.client.get(self.url('reports'))
        self.assertContains(page,self.book.subject.name);self.assertNotContains(page,self.foreign.subject.name)
        self.assertNotContains(page,'Export sample CSV')
        exported=self.client.get(self.url('reports'),{'export':'csv'})
        self.assertEqual(len(self.rows(exported)),3) # Two saved periods plus headers.
        self.assertIn('Class record reports',page.content.decode())
    def test_guidance_report_includes_assigned_cases_only(self):
        self.client.force_login(self.guidance)
        page=self.client.get(self.url('reports'));self.assertContains(page,'Assigned learner')
        self.assertNotContains(page,'PRIVATE OTHER LEARNER')
        rows=self.rows(self.client.get(self.url('reports'),{'export':'csv'}))
        self.assertEqual(len(rows),2);self.assertEqual(rows[1][1],str(self.student.pk))
    def test_guidance_attendance_is_real_scoped_and_csv_matches(self):
        self.client.force_login(self.guidance)
        page=self.client.get(self.url('attendance'))
        self.assertContains(page,'Assigned learner');self.assertNotContains(page,'PRIVATE OTHER LEARNER')
        self.assertEqual(page.context['time_in_count'],1);self.assertEqual(page.context['time_out_count'],0)
        rows=self.rows(self.client.get(self.url('attendance'),{'export':'csv'}))
        self.assertEqual(len(rows),2);self.assertEqual(rows[1][0],str(self.student.pk))
        self.assertEqual(rows[1][-1],'Time-in recorded');self.assertIn('+08:00',rows[1][-3])
        self.assertNotContains(page,'simulateScan');self.assertNotContains(page,'Export sample CSV')
    def test_unrecorded_is_never_automatically_absent(self):
        self.client.force_login(self.guidance)
        page=self.client.get(self.url('attendance'),{'date':str(self.today-timedelta(days=1))})
        self.assertEqual(page.context['time_in_count'],0)
        self.assertEqual(list(page.context['record_page'])[0]['status'],'Not recorded')
    def test_foreign_section_and_future_or_invalid_date_export_rejected(self):
        self.client.force_login(self.guidance)
        for data in [{'section':self.foreign.section_id},{'date':'invalid'},{'date':str(self.today+timedelta(days=1))}]:
            page=self.client.get(self.url('attendance'),data)
            self.assertNotContains(page,'PRIVATE OTHER LEARNER')
            self.assertEqual(self.client.get(self.url('attendance'),{**data,'export':'csv'}).status_code,400)
    def test_reports_and_attendance_are_read_only(self):
        self.client.force_login(self.guidance)
        before=(AttendanceRecord.objects.count(),SmsNotification.objects.count(),self.case.version)
        for name in ['reports','attendance']:
            self.assertEqual(self.client.post(self.url(name),{}).status_code,405)
            self.assertEqual(self.client.get(self.url(name)).status_code,200)
        self.case.refresh_from_db()
        self.assertEqual(before,(AttendanceRecord.objects.count(),SmsNotification.objects.count(),self.case.version))
    def test_unassigned_guidance_has_no_invented_data(self):
        user=get_user_model().objects.create_user(username='unassigned_qa',role='GUIDANCE')
        self.client.force_login(user)
        self.assertEqual(self.client.get(self.url('attendance')).context['assigned_count'],0)
        self.assertEqual(len(self.rows(self.client.get(self.url('reports'),{'export':'csv'}))),1)
    def test_teacher_report_does_not_count_stale_results_as_complete(self):
        GradeResult.objects.filter(enrollment__gradebook=self.book).update(book_version=0)
        self.client.force_login(self.teacher)
        rows=self.rows(self.client.get(self.url('reports'),{'export':'csv'}))
        row=next(row for row in rows[1:] if row[0]==str(self.book.pk))
        self.assertEqual(row[-2],'3');self.assertEqual(row[-1],'Provisional')
    def test_report_csv_escapes_spreadsheet_formulas(self):
        self.book.subject.name='=SUM(1,1)';self.book.subject.save()
        self.client.force_login(self.teacher)
        rows=self.rows(self.client.get(self.url('reports'),{'export':'csv'}))
        # Subject display starts with its code, so also exercise a leading formula code.
        self.book.subject.code='=TEST';self.book.subject.save()
        rows=self.rows(self.client.get(self.url('reports'),{'export':'csv'}))
        self.assertTrue(rows[1][1].startswith("'="))
    def test_unavailable_research_package_returns_actionable_json_error(self):
        self.client.force_login(self.teacher)
        with patch('apps.academic.early_warning.research_services.readiness',side_effect=ValueError('Model unavailable')):
            response=self.client.get(self.url('early_warning_input_export',self.book.pk))
        self.assertEqual(response.status_code,503);self.assertIn('saved records were retained',response.json()['error'])
    def test_invalid_grade_changes_do_not_partially_write_scores(self):
        self.client.force_login(self.teacher)
        scores=list(GradeScore.objects.filter(enrollment__gradebook=self.book))
        old_values=list(GradeScore.objects.filter(pk__in=[score.pk for score in scores]).values_list('pk','raw_score'))
        values=[{'id':scores[0].pk,'value':'75'},{'id':scores[1].pk,'value':'101'}]
        response=self.client.post(self.url('grade_record_save',self.book.pk),{'version':self.book.version,'reason':'QA invalid batch','changes':values},content_type='application/json')
        self.assertEqual(response.status_code,400)
        self.assertEqual(old_values,list(GradeScore.objects.filter(pk__in=[score.pk for score in scores]).values_list('pk','raw_score')))
        self.book.refresh_from_db();self.assertEqual(self.book.version,1)
