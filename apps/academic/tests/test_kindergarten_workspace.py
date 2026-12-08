import json
from datetime import timedelta
from django.test import TestCase, override_settings
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone
from ..models import (SchoolYear, GradeLevel, ClassSection, Subject, TeachingAssignment,
    GradingPeriod, Student, Gradebook, GradeEnrollment, GradeAssessment, GradeScore, GradeResult)
from ..grade_services import grade_rows


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
    PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class KindergartenWorkspaceTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        User = get_user_model()
        cls.teacher = User.objects.create_user(username='kinder_teacher', role='TEACHER')
        cls.other = User.objects.create_user(username='highschool_teacher', role='TEACHER')
        cls.principal = User.objects.create_user(username='principal_kg', role='ADMIN')
        cls.year = SchoolYear.objects.create(name='KG test year', is_active=True, grading_scheme='TERM')
        cls.grade = GradeLevel.objects.create(name='Kindergarten', level_order=0, department='KINDER')
        cls.section = ClassSection.objects.create(name='Orchids', grade_level=cls.grade, school_year=cls.year)
        cls.subject = Subject.objects.create(code='KG', name='Kindergarten learning record')
        cls.assignment = TeachingAssignment.objects.create(teacher=cls.teacher, section=cls.section, subject=cls.subject)
        cls.period = GradingPeriod.objects.create(name='Term 1', order=1, school_year=cls.year, grading_scheme='TERM')
        cls.period2 = GradingPeriod.objects.create(name='Term 2', order=2, school_year=cls.year, grading_scheme='TERM')
        cls.student = Student.objects.create(lrn='123456789001', first_name='Mia', last_name='Learner', section=cls.section)

    def setUp(self):
        self.client.force_login(self.teacher)

    def url(self, name, *args):
        return reverse('academic:' + name, args=args)

    def create_record(self):
        response = self.client.post(self.url('gradebook_create'), {'assignment': self.assignment.pk, 'period': self.period.pk})
        self.assertEqual(response.status_code, 302, response.content)
        self.book = Gradebook.objects.get(teacher=self.teacher)
        response = self.client.post(self.url('grade_assessment_create', self.book.pk), {
            'title': 'Recognizes basic shapes', 'assessment_date': timezone.localdate().isoformat(), 'version': self.book.version})
        self.assertEqual(response.status_code, 302, response.content)
        self.task = self.book.assessments.get(is_active=True)
        self.score = self.task.scores.get()
        self.book.refresh_from_db()

    def save_rating(self, rating='Developing', observation='Recognizes circles independently.', **extra):
        self.book.refresh_from_db()
        return self.client.post(self.url('grade_record_save', self.book.pk), json.dumps({
            'version': self.book.version, 'reason': 'Recorded classroom observation',
            'changes': [{'id': self.score.pk, 'rating': rating, 'observation': observation, **extra}]}), content_type='application/json')

    def test_assignment_controls_empty_workspace_and_create_form(self):
        response = self.client.get(self.url('grades'))
        for label in ['Observations', 'Competencies', 'Assessment Summary', 'Progress Reports']:
            self.assertContains(response, label)
        response = self.client.get(self.url('gradebook_create'))
        self.assertContains(response, 'Your Kindergarten class / learning record')
        self.assertNotContains(response, 'Written Works 20%')

    def test_create_derives_profile_and_actual_roster_without_numeric_policy(self):
        self.create_record()
        self.assertEqual(self.book.profile, 'KINDER')
        self.assertIsNone(self.book.policy_id)
        self.assertEqual(list(self.book.enrollments.values_list('student_id', flat=True)), [self.student.pk])
        self.assertEqual(self.task.category, 'KD')
        self.assertIsNone(self.task.max_score)
        self.assertEqual(self.task.due_date, self.task.assessment_date)

    def test_rating_save_all_tabs_print_exports_and_refresh(self):
        self.create_record()
        self.assertEqual(self.save_rating().status_code, 200)
        for tab in ['recording', 'assessments', 'computation', 'reports']:
            response = self.client.get(self.url('gradebook_detail', self.book.pk), {'tab': tab})
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Recognizes basic shapes')
            self.assertNotContains(response, 'Apply confirmed policy')
            if tab != 'assessments':
                self.assertContains(response, 'Developing')
            if tab == 'assessments':
                self.assertNotContains(response, 'Highest possible score')
        for query in [{}, {'report': 'history'}]:
            response = self.client.get(self.url('grade_print', self.book.pk), query)
            self.assertContains(response, 'Kindergarten Progress Report')
            self.assertContains(response, 'Developing')
            self.assertNotContains(response, 'Initial Grade')
            response = self.client.get(self.url('grade_export', self.book.pk), query)
            csv = response.content.decode('utf-8-sig')
            for value in ['Developing', self.student.lrn, 'Recognizes circles independently.']:
                self.assertIn(value, csv)
            for value in ['Initial Grade', 'Term Grade', 'Quarterly Grade']:
                self.assertNotIn(value, csv)
        result = GradeResult.objects.get(enrollment=self.score.enrollment)
        self.assertIsNone(result.initial_grade)
        self.assertIsNone(result.quarterly_grade)

    def test_observation_without_rating_is_incomplete_and_cannot_finalize(self):
        self.create_record()
        self.assertEqual(self.save_rating(rating='').status_code, 200)
        self.assertEqual(grade_rows(self.book)[1][0]['remarks'], 'Incomplete observations')
        self.book.refresh_from_db()
        response = self.client.post(self.url('grade_finalize', self.book.pk), {
            'version': self.book.version, 'reason': 'Reviewed', 'confirm': True})
        self.assertEqual(response.status_code, 200)
        self.book.refresh_from_db()
        self.assertFalse(self.book.is_finalized)

    def test_complete_can_finalize_but_blocks_edits_and_other_teacher(self):
        self.create_record()
        self.assertEqual(self.save_rating(rating='CO').status_code, 200)
        self.score.refresh_from_db()
        self.assertEqual(self.score.descriptive_rating, 'Consistent')
        self.book.refresh_from_db()
        response = self.client.post(self.url('grade_finalize', self.book.pk), {
            'version': self.book.version, 'reason': 'Reviewed', 'confirm': True})
        self.assertEqual(response.status_code, 302, response.content)
        self.book.refresh_from_db()
        self.assertTrue(self.book.is_finalized)
        self.assertEqual(self.save_rating().status_code, 403)
        self.client.force_login(self.other)
        self.assertEqual(self.client.get(self.url('gradebook_detail', self.book.pk)).status_code, 404)
        self.client.force_login(self.principal)
        self.assertContains(self.client.get(self.url('gradebook_detail', self.book.pk)), 'disabled')
        self.assertEqual(self.save_rating().status_code, 403)

    def test_invalid_ratings_numbers_future_dates_and_stale_saves_rejected(self):
        self.create_record()
        for rating in ['90', 'Passed', '-1']:
            self.assertEqual(self.save_rating(rating=rating).status_code, 400)
        self.assertEqual(self.save_rating(value='90').status_code, 400)
        self.assertEqual(self.save_rating(submission_status='SUBMITTED').status_code, 400)
        self.assertEqual(self.client.get(self.url('grade_policy', self.book.pk)).status_code, 403)
        self.task.assessment_date = timezone.localdate() + timedelta(days=1)
        self.task.save()
        self.assertEqual(self.save_rating().status_code, 400)
        self.score.refresh_from_db()
        self.assertEqual(self.score.descriptive_rating, '')

    def test_history_preserves_learner_identity_and_distinct_period_ratings(self):
        self.create_record()
        self.save_rating(rating='Beginning')
        book2 = Gradebook.objects.create(teacher=self.teacher, section=self.section, subject=self.subject,
            period=self.period2, profile='KINDER')
        enrollment = GradeEnrollment.objects.create(gradebook=book2, student=self.student)
        task = GradeAssessment.objects.create(gradebook=book2, title='Recognizes basic shapes', category='KD',
            assessment_date=timezone.localdate(), due_date=timezone.localdate())
        GradeScore.objects.create(assessment=task, enrollment=enrollment, descriptive_rating='Consistent', observation='Improved')
        response = self.client.get(self.url('gradebook_detail', book2.pk), {'tab': 'reports'})
        self.assertContains(response, 'Beginning')
        self.assertContains(response, 'Consistent')
        self.assertContains(response, self.student.lrn)
