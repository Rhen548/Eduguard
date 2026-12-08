"""Student form remains usable when imported section references are broken."""
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import ClassSection, GradeLevel, GradingPeriod, SchoolYear, Student, Subject, TeachingAssignment
from ..school_admin_forms import StudentForm, TeachingAssignmentForm


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class StudentFormIntegrityTests(TestCase):
    def test_period_list_distinguishes_annual_structure_and_warns_about_full_year_dates(self):
        from datetime import date
        year = SchoolYear.objects.create(name='2026-2027', start_date=date(2026,6,8), end_date=date(2027,4,8))
        period = GradingPeriod.objects.create(name='1st Quarter', school_year=year, order=1,
            start_date=year.start_date, end_date=year.end_date)
        orphan = GradingPeriod.objects.create(name='Old period', school_year_id=999999, order=1)
        try:
            principal = get_user_model().objects.create_user(username='period_principal', role='ADMIN')
            self.client.force_login(principal)
            response = self.client.get(reverse('academic:school_setup', args=['grading-periods']))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['record_page'].paginator.count, 1)
            self.assertEqual(response.context['invalid_period_count'], 1)
            self.assertContains(response, 'Periods per school year')
            self.assertContains(response, '4 quarters per year')
            self.assertNotContains(response, 'the saved dates cover the entire school year')
            self.assertNotContains(response, 'Old period')
            response = self.client.get(reverse('academic:school_setup_edit', args=['grading-periods', period.pk]))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Period start date')
            self.assertContains(response, 'not the selected period number')
            period.refresh_from_db()
            self.assertEqual(period.end_date, date(2027,4,8))
            self.assertEqual(GradingPeriod.objects.count(), 2)
        finally:
            orphan.delete()

    def test_teacher_assignment_form_and_list_handle_orphan_school_year(self):
        grade = GradeLevel.objects.create(name='Kindergarten', level_order=0, department='KINDER')
        year = SchoolYear.objects.create(name='2026-2027', is_active=True)
        valid = ClassSection.objects.create(name='Valid section', grade_level=grade, school_year=year)
        orphan = ClassSection.objects.create(name='Broken section', grade_level=grade, school_year_id=999999)
        teacher = get_user_model().objects.create_user(username='assignment_teacher', role='TEACHER')
        principal = get_user_model().objects.create_user(username='assignment_principal', role='ADMIN')
        subject = Subject.objects.create(name='Learning area', code='K-TEST')
        subject.grade_levels.add(grade)
        assignment = TeachingAssignment.objects.create(teacher=teacher, subject=subject, section=orphan)
        try:
            self.client.force_login(principal)
            response = self.client.get(reverse('academic:school_setup_add', args=['teaching-assignments']))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Valid section')
            self.assertNotContains(response, 'Broken section')
            response = self.client.get(reverse('academic:school_setup', args=['teaching-assignments']))
            self.assertEqual(response.context['invalid_assignment_count'], 1)
            self.assertEqual(response.context['record_page'].paginator.count, 0)
            self.assertContains(response, 'These records have not been deleted.')
            data = {'teacher': teacher.pk, 'subject': subject.pk, 'section': orphan.pk, 'is_active': 'on'}
            form = TeachingAssignmentForm(data=data)
            self.assertFalse(form.is_valid())
            self.assertIn('section', form.errors)
            data['section'] = valid.pk
            form = TeachingAssignmentForm(data=data)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertEqual(TeachingAssignment.objects.count(), 1)
        finally:
            assignment.delete()
            orphan.delete()

    def test_add_form_excludes_orphan_sections_and_rejects_tampered_selection(self):
        grade = GradeLevel.objects.create(name='Kindergarten', level_order=0, department='KINDER')
        year = SchoolYear.objects.create(name='2026-2027', is_active=True)
        valid = ClassSection.objects.create(name='Valid', grade_level=grade, school_year=year)
        # SQLite defers FK checking until transaction end. Remove the fixture
        # before teardown, so this test never leaves an inconsistent database.
        orphan = ClassSection.objects.create(name='Broken year', grade_level=grade, school_year_id=999999)
        try:
            principal = get_user_model().objects.create_user(username='form_principal', role='ADMIN')
            self.client.force_login(principal)
            response = self.client.get(reverse('academic:school_setup_add', args=['students']))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, 'Valid')
            self.assertNotContains(response, 'Broken year')
            data = {'lrn': '123456789012', 'first_name': 'Test', 'last_name': 'Learner', 'status': 'ACTIVE', 'section': orphan.pk}
            form = StudentForm(data=data)
            self.assertFalse(form.is_valid())
            self.assertIn('section', form.errors)
            data['section'] = valid.pk
            form = StudentForm(data=data)
            self.assertTrue(form.is_valid(), form.errors)
            self.assertFalse(Student.objects.exists())
        finally:
            orphan.delete()

    def test_add_form_opens_with_no_school_years_and_allows_unassigned_identity(self):
        self.assertEqual(StudentForm().fields['section'].queryset.count(), 0)
        self.assertIn('name="section"', StudentForm().as_p())
        form = StudentForm(data={'lrn': '123456789012', 'first_name': 'Test', 'last_name': 'Learner', 'status': 'ACTIVE'})
        self.assertTrue(form.is_valid(), form.errors)
