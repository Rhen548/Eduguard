import csv
from io import StringIO
from datetime import timedelta
from django.contrib.auth import get_user_model
from django.contrib.admin.models import LogEntry
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from ..models import (SchoolYear,GradeLevel,ClassSection,Student,Subject,TeachingAssignment,
    Gradebook,GradeResult,AttendanceRecord,GradingPeriod,LearningRequirement,RequirementRecord)
from ..principal_dashboard import DEMO_SECTION


@override_settings(AXES_ENABLED=False,SECURE_SSL_REDIRECT=False,PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class PrincipalDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users=get_user_model()
        cls.principal=users.objects.create_user(username='summary_principal',role='ADMIN',password='PrincipalTest!2026')
        cls.teacher=users.objects.create_user(username='summary_teacher',role='TEACHER',password='TeacherTest!2026')
        cls.ict=users.objects.create_user(username='summary_ict',role='ICT')
        cls.guidance=users.objects.create_user(username='summary_guidance',role='GUIDANCE')
        cls.year=SchoolYear.objects.create(name='2026-2027',is_active=True)
        cls.old_year=SchoolYear.objects.create(name='2025-2026')
        cls.grade=GradeLevel.objects.create(name='Grade 7',level_order=7,department='JHS')
        cls.section=ClassSection.objects.create(name='Original',school_year=cls.year,grade_level=cls.grade)
        cls.old_section=ClassSection.objects.create(name='Previous',school_year=cls.old_year,grade_level=cls.grade)
        cls.student=Student.objects.create(lrn='111111110001',first_name='Original',last_name='Learner',section=cls.section)
        Student.objects.create(lrn='111111110002',first_name='Previous',last_name='Learner',section=cls.old_section)
        GradingPeriod.objects.create(name='Quarter 1',order=1,school_year=cls.year)

    def setUp(self):self.client.force_login(self.principal)
    def url(self,name,*args):return reverse('academic:'+name,args=args)
    def seed(self):call_command('seed_principal_demo',teacher_id=self.teacher.pk,stdout=StringIO())

    def test_dashboard_and_export_share_selected_year_and_date(self):
        self.seed()
        data={'school_year':self.year.pk,'date':str(timezone.localdate())}
        response=self.client.get(self.url('dashboard'),data)
        stats=dict(response.context['statistics'])
        self.assertEqual(stats['Registered students'],4)
        self.assertEqual(stats['Gradebooks'],1)
        self.assertEqual(stats['Computed Initial Grade records'],2)
        self.assertEqual(stats['Incomplete grade records'],1)
        self.assertEqual(stats['Finalized Quarterly Grade records'],0)
        self.assertEqual(stats['Time-in records on selected date'],2)
        self.assertEqual(stats['Completed time-out records on selected date'],1)
        self.assertEqual(stats['Learning requirements'],1)
        self.assertContains(response,'Test records included')
        report=self.client.get(self.url('admin_reports'),data)
        self.assertEqual(dict(report.context['statistics']),stats)
        exported=self.client.get(self.url('admin_export','summary'),data)
        csv_stats=dict(list(csv.reader(StringIO(exported.content.decode('utf-8-sig'))))[1:])
        for label,value in stats.items():self.assertEqual(csv_stats[label],str(value))
        self.assertIn('DEMO',csv_stats['Demonstration data'])
        previous=self.client.get(self.url('dashboard'),{'school_year':self.old_year.pk})
        self.assertEqual(dict(previous.context['statistics'])['Registered students'],1)
        self.assertEqual(dict(previous.context['statistics'])['Gradebooks'],0)

    def test_future_or_invalid_filters_never_export_false_zero_totals(self):
        for values in [{'date':str(timezone.localdate()+timedelta(days=1))},{'school_year':'999999'},{'date':'not-a-date'}]:
            response=self.client.get(self.url('dashboard'),values)
            self.assertFalse(response.context['summary_valid'])
            self.assertEqual(response.context['statistics'],[])
            self.assertEqual(self.client.get(self.url('admin_export','summary'),values).status_code,400)

    def test_principal_pending_pages_have_no_fictional_cases_or_fake_actions(self):
        warning=self.client.get(self.url('early_warning'))
        self.assertContains(warning,'Saved model results')
        self.assertContains(warning,'Check model input readiness')
        self.assertNotContains(warning,'High Risk (sample list)')
        cases=self.client.get(self.url('interventions'))
        self.assertContains(cases,'Academic support referrals')
        self.assertNotContains(cases,'data-demo-submit')
        self.assertNotContains(cases,'Sample Kanban')

    def test_demo_command_is_additive_repeatable_and_preserves_edits_and_credentials(self):
        passwords={u.pk:u.password for u in get_user_model().objects.all()}
        self.seed()
        counts={m.__name__:m.objects.count() for m in [Student,ClassSection,Gradebook,GradeResult,AttendanceRecord,LearningRequirement,RequirementRecord,LogEntry]}
        result=GradeResult.objects.get(enrollment__student__first_name='Ariana')
        self.assertEqual(result.initial_grade,88)
        self.assertIsNone(result.quarterly_grade)
        record=RequirementRecord.objects.get(student__first_name='Clara')
        record.notes='User edited this demo note';record.save()
        self.seed()
        for model in [Student,ClassSection,Gradebook,GradeResult,AttendanceRecord,LearningRequirement,RequirementRecord,LogEntry]:self.assertEqual(model.objects.count(),counts[model.__name__])
        record.refresh_from_db();self.assertEqual(record.notes,'User edited this demo note')
        self.student.refresh_from_db();self.assertEqual(self.student.section_id,self.section.pk)
        self.assertEqual({u.pk:u.password for u in get_user_model().objects.all()},passwords)
        self.assertEqual(SchoolYear.objects.get(is_active=True).pk,self.year.pk)

    def test_date_selection_changes_only_attendance_not_academic_totals(self):
        self.seed()
        response=self.client.get(self.url('dashboard'),{'date':str(timezone.localdate()-timedelta(days=1))})
        stats=dict(response.context['statistics'])
        self.assertEqual(stats['Time-in records on selected date'],0)
        self.assertEqual(stats['Gradebooks'],1)

    def test_role_permissions_remain_enforced(self):
        for user in [self.teacher,self.guidance]:
            self.client.force_login(user)
            for name in ['admin_reports','admin_accounts','advanced_administration']:
                self.assertEqual(self.client.get(self.url(name)).status_code,403)
        self.client.force_login(self.ict)
        response=self.client.get(self.url('dashboard'))
        self.assertNotContains(response,'Saved attendance and grade records')
        self.assertIn('School accounts',dict(response.context['statistics']))
        self.assertEqual(self.client.get(self.url('early_warning')).status_code,403)
        self.assertEqual(self.client.get(self.url('grades')).status_code,403)
        self.client.force_login(self.principal)
        self.assertEqual(self.client.post(self.url('dashboard'),{}).status_code,405)
        self.assertEqual(self.client.post(self.url('gradebook_create'),{}).status_code,403)
