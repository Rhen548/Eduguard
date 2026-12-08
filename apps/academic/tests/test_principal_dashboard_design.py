"""Chart totals, filter scope and isolation of the Principal dashboard design."""
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse
from django.utils import timezone

from ..models import (AttendanceRecord, ClassSection, GradeLevel, LearningRequirement,
                     LessonPlan, RequirementRecord, SchoolYear, Student)


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class PrincipalDashboardDesignTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.principal = users.objects.create_user(username='design_principal', role='ADMIN')
        cls.teacher = users.objects.create_user(username='design_teacher', role='TEACHER')
        cls.ict = users.objects.create_user(username='design_ict', role='ICT')
        cls.year = SchoolYear.objects.create(name='Design current', is_active=True)
        cls.old_year = SchoolYear.objects.create(name='Design previous')
        level = GradeLevel.objects.create(name='Grade 7', level_order=7, department='JHS')
        cls.section = ClassSection.objects.create(name='Design', grade_level=level, school_year=cls.year)
        cls.old_section = ClassSection.objects.create(name='Old design', grade_level=level, school_year=cls.old_year)
        cls.students = [Student.objects.create(lrn=f'12345000000{i}', first_name=f'Chart {i}',
                                              last_name='Learner', section=cls.section) for i in range(3)]
        cls.old_student = Student.objects.create(lrn='123450000009', first_name='Old', last_name='Learner', section=cls.old_section)
        cls.day = timezone.localdate()
        for offset, count, completed in [(-4, 1, 1), (-3, 1, 0), (-2, 1, 0), (-1, 2, 1)]:
            current = cls.day + timedelta(days=offset)
            stamp = timezone.make_aware(datetime.combine(current, time(12)))
            for index in range(count):
                AttendanceRecord.objects.create(student=cls.students[index], section=cls.section,
                    attendance_date=current, time_in=stamp, recorded_by=cls.teacher,
                    time_out=stamp + timedelta(hours=1) if index < completed else None,
                    time_out_by=cls.teacher if index < completed else None)
        stamp = timezone.make_aware(datetime.combine(cls.day - timedelta(days=1), time(12)))
        AttendanceRecord.objects.create(student=cls.old_student, section=cls.old_section,
            attendance_date=cls.day-timedelta(days=1), time_in=stamp, recorded_by=cls.teacher)
        for index, status in enumerate(['APPROVED', 'APPROVED', 'APPROVED', 'NEEDS_REVISION', 'SUBMITTED', 'FOR_REVIEW']):
            LessonPlan.objects.create(title=f'Design review {index}', subject='Math', section=cls.section,
                file='lesson_plans/test-only.pdf', original_filename='test-only.pdf', file_size=10,
                submitted_by=cls.teacher, status=status)
        requirement = LearningRequirement.objects.create(title='Design requirement', subject='Math',
            section=cls.section, due_date=cls.day, created_by=cls.teacher)
        for student, status in zip(cls.students, ['SUBMITTED', 'PENDING', 'MISSING']):
            RequirementRecord.objects.create(requirement=requirement, student=student, status=status)

    def setUp(self):
        self.client.force_login(self.principal)

    def dashboard(self, **filters):
        return self.client.get(reverse('academic:dashboard'), {'date': str(self.day), **filters})

    def test_attendance_graph_matches_records_and_zero_fills_days_without_scans(self):
        response = self.dashboard()
        self.assertEqual(response.status_code, 200)
        chart = response.context['dashboard_visuals']['attendance']
        self.assertEqual([day['time_in'] for day in chart['days']], [0, 0, 1, 1, 1, 2, 0])
        self.assertEqual([day['time_out'] for day in chart['days']], [0, 0, 1, 0, 0, 1, 0])
        self.assertEqual(chart['days'][-1]['date'], str(self.day))
        self.assertEqual(chart['metrics'][0]['value'], 0)
        self.assertEqual(chart['metrics'][1]['value'], 0)
        self.assertEqual([tick['value'] for tick in chart['ticks']], [0, 1, 2])
        self.assertContains(response, 'Saved daily attendance chart values')
        self.assertContains(response, 'this is not an absence classification')

    def test_status_graphs_reuse_summary_counts_and_include_every_review_status(self):
        response = self.dashboard()
        visuals = response.context['dashboard_visuals']
        stats = dict(response.context['statistics'])
        requirements = visuals['requirements']
        self.assertEqual(requirements['total'], 3)
        self.assertEqual([item['count'] for item in requirements['statuses']], [1, 1, 1])
        self.assertAlmostEqual(Decimal(requirements['submitted_end']), Decimal(100)/3, places=3)
        self.assertAlmostEqual(Decimal(requirements['pending_end']), Decimal(200)/3, places=3)
        self.assertEqual(visuals['lesson_plans']['total'], stats['Submitted lesson plans'])
        counts = {bar['code']: bar['count'] for bar in visuals['lesson_plans']['bars']}
        self.assertEqual(counts, {'APPROVED': 3, 'NEEDS_REVISION': 1, 'SUBMITTED': 1, 'FOR_REVIEW': 1})
        self.assertEqual(sum(counts.values()), stats['Submitted lesson plans'])
        record = RequirementRecord.objects.get(status='PENDING')
        record.status = 'SUBMITTED'; record.save(update_fields=['status'])
        updated = self.dashboard().context['dashboard_visuals']['requirements']
        self.assertEqual([item['count'] for item in updated['statuses']], [2, 0, 1])

    def test_year_all_years_and_date_filters_keep_attendance_history_separate(self):
        old = self.dashboard(school_year=self.old_year.pk).context['dashboard_visuals']
        self.assertEqual(sum(day['time_in'] for day in old['attendance']['days']), 1)
        self.assertEqual(old['lesson_plans']['total'], 0)
        self.assertEqual(old['requirements']['total'], 0)
        all_years = self.dashboard(school_year='').context['dashboard_visuals']
        self.assertEqual(sum(day['time_in'] for day in all_years['attendance']['days']), 6)
        earlier = self.dashboard(date=str(self.day - timedelta(days=2)))
        self.assertEqual(earlier.context['dashboard_visuals']['attendance']['end'], self.day-timedelta(days=2))
        self.assertEqual(earlier.context['dashboard_visuals']['lesson_plans']['total'], 6)
        original_section = self.students[0].section_id
        Student.objects.filter(pk=self.students[0].pk).update(section=self.old_section)
        historical = self.dashboard().context['dashboard_visuals']['attendance']
        self.assertEqual(sum(day['time_in'] for day in historical['days']), 5)
        self.assertEqual(AttendanceRecord.objects.filter(section_id=original_section).count(), 5)

    def test_invalid_filters_and_empty_data_do_not_display_placeholder_graphs(self):
        for filters in [{'date': 'invalid'}, {'date': str(self.day+timedelta(days=1))}, {'school_year': '999999'}]:
            response = self.dashboard(**filters)
            self.assertFalse(response.context['summary_valid'])
            self.assertIsNone(response.context['dashboard_visuals'])
            self.assertNotContains(response, 'class="pd-chart-grid"')
        empty_year = SchoolYear.objects.create(name='No records')
        response = self.dashboard(school_year=empty_year.pk)
        self.assertContains(response, 'No attendance scans recorded')
        self.assertContains(response, 'No saved requirement statuses')
        self.assertContains(response, 'No lesson-plan submissions recorded')
        self.assertContains(response, 'pd-ring-empty')
        self.assertEqual(response.context['dashboard_visuals']['requirements']['total'], 0)
        early = self.dashboard(date='0001-01-01')
        self.assertEqual(early.status_code, 200)
        self.assertEqual(len(early.context['dashboard_visuals']['attendance']['days']), 1)

    def test_dashboard_links_and_shared_pages_preserve_permissions_and_styles(self):
        response = self.dashboard()
        self.assertContains(response, 'eduguard/css/principal_dashboard.css')
        self.assertContains(response, 'class="nav-link active"', count=1)
        for name in ['lesson_plans', 'lesson_schedules', 'admin_reports', 'advanced_administration', 'admin_activity']:
            self.assertContains(response, reverse('academic:'+name))
        for name in ['students', 'attendance', 'grades', 'lesson_plans', 'reports', 'advanced_administration']:
            self.assertNotContains(self.client.get(reverse('academic:'+name)), 'principal_dashboard.css')
        for user in [self.teacher, self.ict]:
            self.client.force_login(user)
            response = self.dashboard()
            self.assertNotContains(response, 'principal_dashboard.css')
            self.assertNotContains(response, 'pd-chart-grid')
        self.client.force_login(self.principal)
        self.assertEqual(self.client.post(reverse('academic:dashboard'), {}).status_code, 405)

    def test_render_is_read_only_and_does_not_introduce_chart_network_dependencies(self):
        with CaptureQueriesContext(connection) as queries:
            response = self.dashboard()
        writes = [query['sql'] for query in queries if query['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))]
        self.assertEqual(writes, [])
        self.assertContains(response, 'class="pd-line-chart"')
        self.assertNotContains(response, 'chart.js')
        self.assertNotContains(response, '<canvas')
