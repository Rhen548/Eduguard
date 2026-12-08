from datetime import timedelta
from io import StringIO
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.admin.models import LogEntry
from django.core.management import call_command
from django.db import IntegrityError
from django.test import TestCase,override_settings
from django.urls import reverse
from django.utils import timezone
from ..models import SchoolYear,GradeLevel,ClassSection,Subject,Student,GradingPeriod,TeachingAssignment,Gradebook,GradeEnrollment,GradeAssessment,GradeScore,AttendanceRecord,LearningRequirement,RequirementRecord
from ..grade_services import save_results


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class StudentDirectoryTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        U=get_user_model()
        cls.principal=U.objects.create_user(username='directory_principal',role='ADMIN')
        cls.ict=U.objects.create_user(username='directory_ict',role='ICT')
        cls.teacher=U.objects.create_user(username='directory_teacher',role='TEACHER')
        cls.guidance=U.objects.create_user(username='directory_guidance',role='GUIDANCE')
        cls.year=SchoolYear.objects.create(name='2026-2027',is_active=True)
        cls.old_year=SchoolYear.objects.create(name='2025-2026')
        cls.grade=GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.section=ClassSection.objects.create(name='One',grade_level=cls.grade,school_year=cls.year,adviser=cls.teacher)
        cls.other=ClassSection.objects.create(name='Two',grade_level=cls.grade,school_year=cls.year)
        cls.old=ClassSection.objects.create(name='Old',grade_level=cls.grade,school_year=cls.old_year)
        cls.student=Student.objects.create(lrn='012345678901',first_name='Ariana',last_name='Learner',section=cls.section)
        cls.unassigned=Student.objects.create(lrn='012345678902',first_name='Unassigned',last_name='Learner')
        cls.subject=Subject.objects.create(code='MATH',name='Mathematics')
        cls.subject.grade_levels.add(cls.grade)
        cls.assignment=TeachingAssignment.objects.create(teacher=cls.teacher,subject=cls.subject,section=cls.section)
        cls.period=GradingPeriod.objects.create(name='Quarter 1',order=1,school_year=cls.year)
        cls.book=Gradebook.objects.create(teacher=cls.teacher,subject=cls.subject,section=cls.section,period=cls.period,profile='MATH_SCIENCE')
        cls.enrollment=GradeEnrollment.objects.create(gradebook=cls.book,student=cls.student)
        for code,maximum,value in [('WW',20,19),('PT',50,45),('QA',50,40)]:
            task=GradeAssessment.objects.create(gradebook=cls.book,title=code,category=code,max_score=maximum,assessment_date=timezone.localdate(),due_date=timezone.localdate())
            GradeScore.objects.create(assessment=task,enrollment=cls.enrollment,raw_score=value)
        save_results(cls.book)
        cls.attendance=AttendanceRecord.objects.create(student=cls.student,section=cls.section,attendance_date=timezone.localdate(),time_in=timezone.now(),recorded_by=cls.teacher)
        cls.requirement=LearningRequirement.objects.create(section=cls.section,title='Practice',subject='Math',due_date=timezone.localdate(),created_by=cls.teacher)
        RequirementRecord.objects.create(requirement=cls.requirement,student=cls.student)

    def setUp(self):self.client.force_login(self.principal)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def edit(self,resource,obj,data,token=None):
        url=self.url('school_setup_edit',resource,obj.pk)
        if token is None:token=self.client.get(url).context['form']['edit_version'].value()
        return self.client.post(url,{**data,'edit_version':token})
    def student_data(self,**overrides):
        return {'lrn':self.student.lrn,'first_name':self.student.first_name,'last_name':self.student.last_name,'status':'ACTIVE','section':self.student.section_id,**overrides}

    def test_directory_profile_show_saved_records_not_invented_averages(self):
        response=self.client.get(self.url('students'),{'q':'Ariana','section':self.section.pk})
        self.assertEqual(response.context['student_page'].paginator.count,1)
        self.assertEqual(response.context['rows'][0]['initials'],1)
        self.assertEqual(response.context['rows'][0]['attendance'],1)
        profile=self.client.get(self.url('student_profile',self.student.pk))
        self.assertContains(profile,'90.00');self.assertContains(profile,'Quarter 1')
        self.assertContains(profile,'012345678901')
        self.assertContains(profile,'Saved attendance history')
        self.assertNotContains(profile,'data-average="Not available"')

    def test_unassigned_records_can_be_found_and_assigned(self):
        response=self.client.get(self.url('students'),{'assignment':'unassigned','school_year':''})
        self.assertEqual([r['student'].pk for r in response.context['rows']],[self.unassigned.pk])
        data={'lrn':self.unassigned.lrn,'first_name':'Unassigned','last_name':'Learner','status':'ACTIVE','section':self.section.pk}
        self.assertEqual(self.edit('students',self.unassigned,data).status_code,302)
        self.unassigned.refresh_from_db();self.assertEqual(self.unassigned.section_id,self.section.pk)
        self.assertContains(self.client.get(self.url('student_profile',self.unassigned.pk)),'Unassigned')

    def test_transfer_preserves_grade_attendance_requirement_links_and_history(self):
        self.assertEqual(self.edit('students',self.student,self.student_data(section=self.other.pk)).status_code,302)
        self.student.refresh_from_db();self.assertEqual(self.student.section_id,self.other.pk)
        self.book.refresh_from_db();self.attendance.refresh_from_db();self.requirement.refresh_from_db()
        for obj in [self.book,self.attendance,self.requirement]:self.assertEqual(obj.section_id,self.section.pk)
        response=self.client.get(self.url('student_profile',self.student.pk))
        self.assertContains(response,'90.00');self.assertContains(response,'Section assignment')
        self.assertContains(response,str(self.section));self.assertContains(response,str(self.other))

    def test_stale_missing_or_cross_record_token_cannot_overwrite_student(self):
        url=self.url('school_setup_edit','students',self.student.pk)
        token=self.client.get(url).context['form']['edit_version'].value()
        self.assertEqual(self.edit('students',self.student,self.student_data(first_name='Updated'),token).status_code,302)
        response=self.edit('students',self.student,self.student_data(first_name='Old tab'),token)
        self.assertTrue(response.context['form'].non_field_errors())
        response=self.client.post(url,self.student_data(first_name='Missing token'))
        self.assertTrue(response.context['form'].errors)
        self.student.refresh_from_db();self.assertEqual(self.student.first_name,'Updated')

    def test_student_duplicate_lrn_and_future_birth_date_are_rejected(self):
        response=self.edit('students',self.student,self.student_data(lrn=self.unassigned.lrn,birth_date=str(timezone.localdate()+timedelta(days=1))))
        self.assertIn('lrn',response.context['form'].errors);self.assertIn('birth_date',response.context['form'].errors)

    def test_grade_classification_and_period_history_guards(self):
        response=self.edit('grade-levels',self.grade,{'name':'Grade 7','department':'KINDER','level_order':0})
        self.assertIn('department',response.context['form'].errors)
        response=self.edit('grading-periods',self.period,{'name':'Quarter 1','order':2,'school_year':self.year.pk})
        self.assertIn('order',response.context['form'].errors)
        response=self.client.post(self.url('school_setup_add','grading-periods'),{'name':'Quarter 5','order':5,'school_year':self.year.pk})
        self.assertIn('order',response.context['form'].errors)

    def test_period_overlap_and_year_excluding_saved_assessment_rejected(self):
        today=timezone.localdate()
        self.period.start_date=today-timedelta(days=2);self.period.end_date=today+timedelta(days=2);self.period.save()
        response=self.client.post(self.url('school_setup_add','grading-periods'),{'name':'Quarter 2','order':2,'school_year':self.year.pk,'start_date':str(today),'end_date':str(today+timedelta(days=5))})
        self.assertIn('start_date',response.context['form'].errors)
        self.period.start_date=None;self.period.end_date=None;self.period.save()
        response=self.edit('school-years',self.year,{'name':self.year.name,'start_date':str(today+timedelta(days=1))})
        self.assertIn('start_date',response.context['form'].errors)

    def test_assignment_with_grades_is_deactivated_instead_of_repurposed(self):
        response=self.edit('teaching-assignments',self.assignment,{'teacher':self.teacher.pk,'subject':self.subject.pk,'section':self.other.pk,'is_active':'on'})
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertEqual(self.edit('teaching-assignments',self.assignment,{'teacher':self.teacher.pk,'subject':self.subject.pk,'section':self.section.pk}).status_code,302)

    def test_role_scoping_and_historical_profile_visibility(self):
        self.client.force_login(self.ict)
        response=self.client.get(self.url('student_profile',self.student.pk))
        self.assertContains(response,'Identity and section assignment history')
        self.assertNotContains(response,'Saved academic records');self.assertNotContains(response,'90.00')
        for user in [self.teacher,self.guidance]:
            self.client.force_login(user)
            self.assertEqual(self.client.get(self.url('student_profile',self.student.pk)).status_code,403)
            self.assertEqual(self.client.post(self.url('school_setup_add','students'),{}).status_code,403)
        self.client.force_login(self.principal)
        self.student.section=self.old;self.student.save()
        self.assertContains(self.client.get(self.url('student_profile',self.student.pk)),'90.00')

    def test_directory_filters_validate_scope_and_paginate(self):
        response=self.client.get(self.url('students'),{'section':self.section.pk,'school_year':self.old_year.pk})
        self.assertFalse(response.context['selection_valid'])
        Student.objects.bulk_create([Student(lrn=f'22222222{i:04}',first_name=f'Learner{i}',last_name='Page',section=self.section) for i in range(31)])
        response=self.client.get(self.url('students'),{'page':2})
        self.assertEqual(len(response.context['rows']),2)
        self.assertEqual(response.context['student_page'].paginator.count,32)

    def test_audit_failure_rolls_back_student_update(self):
        with patch('apps.academic.school_admin_views._log',side_effect=IntegrityError('audit failed')):
            response=self.edit('students',self.student,self.student_data(first_name='Do not keep'))
        self.assertEqual(response.status_code,200)
        self.student.refresh_from_db();self.assertEqual(self.student.first_name,'Ariana')

    def test_setup_export_matches_multiword_search(self):
        response=self.client.get(self.url('school_setup','students'),{'q':'Ariana Learner'})
        self.assertEqual(response.context['record_page'].paginator.count,1)
        exported=self.client.get(self.url('admin_export','students'),{'q':'Ariana Learner'}).content.decode('utf-8-sig')
        self.assertIn(self.student.lrn,exported);self.assertNotIn(self.unassigned.lrn,exported)

    def test_part2_seed_adds_demonstration_records_without_resetting_edits(self):
        ClassSection.objects.create(name='DEMO - Principal Walkthrough',grade_level=self.grade,school_year=self.year,adviser=self.teacher)
        call_command('seed_student_directory_demo',stdout=StringIO())
        student=Student.objects.get(lrn='999999980004')
        self.assertIsNone(student.section_id)
        practice=ClassSection.objects.get(name='DEMO - Assignment Practice')
        student.section=practice;student.save()
        count=Student.objects.count()
        call_command('seed_student_directory_demo',stdout=StringIO())
        student.refresh_from_db();self.assertEqual(student.section_id,practice.pk)
        self.assertEqual(Student.objects.count(),count)
        self.assertEqual(self.enrollment.computed_result.initial_grade,Decimal('90'))

    def test_unchanged_student_save_does_not_create_false_history_or_timestamp(self):
        stamp=self.student.updated_at;count=LogEntry.objects.count()
        response=self.edit('students',self.student,self.student_data())
        self.assertEqual(response.status_code,302)
        self.student.refresh_from_db()
        self.assertEqual(self.student.updated_at,stamp)
        self.assertEqual(LogEntry.objects.count(),count)

    def test_kindergarten_profile_does_not_show_pending_numeric_quarter_grade(self):
        grade=GradeLevel.objects.create(name='Kindergarten',level_order=0,department='KINDER')
        section=ClassSection.objects.create(name='Kinder',grade_level=grade,school_year=self.old_year)
        period=GradingPeriod.objects.create(name='Quarter 1',order=1,school_year=self.old_year)
        book=Gradebook.objects.create(teacher=self.teacher,subject=self.subject,section=section,period=period,profile='KINDER')
        enrollment=GradeEnrollment.objects.create(gradebook=book,student=self.student)
        task=GradeAssessment.objects.create(gradebook=book,title='Shapes observation',category='KD',assessment_date=timezone.localdate(),due_date=timezone.localdate())
        GradeScore.objects.create(assessment=task,enrollment=enrollment,descriptive_rating='Developing',observation='Identifies circles.')
        save_results(book)
        response=self.client.get(self.url('student_profile',self.student.pk))
        self.assertContains(response,'Not applicable',count=2)
        self.assertContains(response,'Descriptive assessment')

    def test_profile_handles_malformed_legacy_setup_audit_payload(self):
        from django.contrib.contenttypes.models import ContentType
        import json
        LogEntry.objects.create(user=self.principal,content_type=ContentType.objects.get_for_model(Student),object_id=str(self.student.pk),object_repr='Legacy student log',action_flag=2,change_message=json.dumps({'action':'school_setup_changed','previous':['bad shape'],'current':'invalid'}))
        response=self.client.get(self.url('student_profile',self.student.pk))
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'Detailed before/after values are unavailable')

    def test_partial_quarter_dates_cannot_begin_inside_another_quarter(self):
        today=timezone.localdate()
        self.period.start_date=today-timedelta(days=2);self.period.end_date=today+timedelta(days=2);self.period.save()
        response=self.client.post(self.url('school_setup_add','grading-periods'),{'name':'Quarter 2','order':2,'school_year':self.year.pk,'start_date':str(today)})
        self.assertEqual(response.status_code,200)
        self.assertIn('start_date',response.context['form'].errors)
        self.assertFalse(GradingPeriod.objects.filter(name='Quarter 2').exists())
        response=self.client.post(self.url('school_setup_add','grading-periods'),{'name':'Quarter 2','order':2,'school_year':self.year.pk,'end_date':str(today)})
        self.assertEqual(response.status_code,200)
        self.assertIn('end_date',response.context['form'].errors)
        self.assertFalse(GradingPeriod.objects.filter(name='Quarter 2').exists())
        response=self.client.post(self.url('school_setup_add','grading-periods'),{'name':'Quarter 2','order':2,'school_year':self.year.pk,'start_date':str(today+timedelta(days=3))})
        self.assertEqual(response.status_code,302)
