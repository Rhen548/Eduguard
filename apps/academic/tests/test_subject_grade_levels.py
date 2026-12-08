"""Subject applicability is stored once and enforced on assignment creation."""
from django.contrib.auth import get_user_model
from django.contrib.admin.models import LogEntry
from django.test import TestCase, override_settings
from django.urls import reverse

from ..models import ClassSection, GradeLevel, SchoolYear, Subject, TeachingAssignment
from ..school_admin_forms import SubjectForm, TeachingAssignmentForm


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False)
class SubjectGradeLevelTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        users = get_user_model()
        cls.ict = users.objects.create_user(username='subject_ict', role='ICT')
        cls.teacher = users.objects.create_user(username='subject_teacher', role='TEACHER')
        cls.principal = users.objects.create_user(username='subject_principal', role='ADMIN')
        cls.guidance = users.objects.create_user(username='subject_guidance', role='GUIDANCE')
        cls.year = SchoolYear.objects.create(name='2026-2027', is_active=True)
        cls.grade1 = GradeLevel.objects.create(name='Grade 1', level_order=1, department='ELEMENTARY')
        cls.grade2 = GradeLevel.objects.create(name='Grade 2', level_order=2, department='ELEMENTARY')
        cls.section1 = ClassSection.objects.create(name='One', school_year=cls.year, grade_level=cls.grade1)
        cls.section2 = ClassSection.objects.create(name='Two', school_year=cls.year, grade_level=cls.grade2)
        cls.subject = Subject.objects.create(code='MATH', name='Mathematics')
        cls.subject.grade_levels.add(cls.grade1)
        cls.other = Subject.objects.create(code='OTHER', name='Other learning area')
        cls.other.grade_levels.add(cls.grade2)
        cls.unconfigured = Subject.objects.create(code='OLD', name='Historical subject')

    def setUp(self):
        self.client.force_login(self.ict)

    def test_subject_creation_requires_grades_and_persists_multiple_selections(self):
        url = reverse('academic:school_setup_add', args=['subjects'])
        data = {'name': 'English', 'is_active': 'on'}
        response = self.client.post(url, data)
        self.assertIn('grade_levels', response.context['form'].errors)
        data['grade_levels'] = [self.grade1.pk, self.grade2.pk]
        self.assertEqual(self.client.post(url, data).status_code, 302)
        subject = Subject.objects.get(name='English')
        self.assertEqual(set(subject.grade_levels.all()), {self.grade1, self.grade2})
        response = self.client.get(reverse('academic:school_setup', args=['subjects']))
        self.assertContains(response, 'Grade Levels')
        self.assertNotContains(response, '>Code<')
        self.assertNotContains(response, self.subject.code)
        self.assertContains(response, 'Grade 1, Grade 2')

    def test_grade_only_edit_is_saved_audited_and_stale_form_cannot_overwrite_it(self):
        url = reverse('academic:school_setup_edit', args=['subjects', self.subject.pk])
        token = self.client.get(url).context['form']['edit_version'].value()
        data = {'code': self.subject.code, 'name': self.subject.name, 'is_active': 'on',
                'grade_levels': [self.grade1.pk, self.grade2.pk], 'edit_version': token}
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(self.subject.grade_levels.count(), 2)
        self.assertIn('grade_levels', LogEntry.objects.latest('pk').change_message)
        data['grade_levels'] = [self.grade1.pk]
        response = self.client.post(url, data)
        self.assertTrue(response.context['form'].non_field_errors())
        self.assertEqual(self.subject.grade_levels.count(), 2)

    def test_server_rejects_inapplicable_and_unconfigured_subjects(self):
        url = reverse('academic:school_setup_add', args=['teaching-assignments'])
        data = {'teacher': self.teacher.pk, 'section': self.section1.pk, 'is_active': 'on'}
        for subject in [self.other, self.unconfigured]:
            data['subject'] = subject.pk
            response = self.client.post(url, data)
            self.assertIn('subject', response.context['form'].errors)
        self.assertFalse(TeachingAssignment.objects.exists())
        data['subject'] = self.subject.pk
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertEqual(TeachingAssignment.objects.get().section, self.section1)

    def test_options_api_scopes_to_section_and_is_read_only(self):
        url = reverse('academic:assignment_subject_options')
        response = self.client.get(url, {'section': self.section1.pk})
        self.assertEqual([item['id'] for item in response.json()['subjects']], [self.subject.pk])
        self.assertEqual(self.client.get(url, {'section': self.section2.pk}).json()['subjects'][0]['id'], self.other.pk)
        for value in ['', 'bad', '9999999999999999999999999999999999']:
            self.assertEqual(self.client.get(url, {'section': value}).json()['subjects'], [])
        self.assertEqual(self.client.post(url).status_code, 405)
        self.assertFalse(TeachingAssignment.objects.exists())

    def test_existing_historical_assignment_remains_editable_but_not_reusable_elsewhere(self):
        assignment = TeachingAssignment.objects.create(teacher=self.teacher, section=self.section1, subject=self.unconfigured)
        url = reverse('academic:school_setup_edit', args=['teaching-assignments', assignment.pk])
        form = self.client.get(url).context['form']
        self.assertIn(self.unconfigured, form.fields['subject'].queryset)
        response = self.client.post(url, {'teacher': self.teacher.pk, 'section': self.section1.pk,
            'subject': self.unconfigured.pk, 'edit_version': form['edit_version'].value()})
        self.assertEqual(response.status_code, 302)
        assignment.refresh_from_db()
        self.assertFalse(assignment.is_active)
        self.assertNotIn(self.unconfigured, TeachingAssignmentForm(data={'section': self.section2.pk}, instance=assignment).fields['subject'].queryset)
        self.assertNotIn(self.unconfigured, TeachingAssignmentForm(data={'section': self.section1.pk, 'teacher': self.principal.pk}, instance=assignment).fields['subject'].queryset)
        self.assertEqual(self.unconfigured.grade_levels.count(), 0)

    def test_cannot_remove_grade_used_by_active_assignment(self):
        TeachingAssignment.objects.create(teacher=self.teacher, section=self.section1, subject=self.subject)
        token = SubjectForm(instance=self.subject)['edit_version'].value()
        form = SubjectForm(instance=self.subject, data={'code': 'MATH', 'name': 'Mathematics',
            'grade_levels': [self.grade2.pk], 'is_active': 'on', 'edit_version': token})
        self.assertFalse(form.is_valid())
        self.assertIn('grade_levels', form.errors)

    def test_grade_search_and_csv_do_not_duplicate_subjects(self):
        self.subject.grade_levels.add(self.grade2)
        response = self.client.get(reverse('academic:school_setup', args=['subjects']), {'q': 'Grade'})
        self.assertEqual(response.context['record_page'].paginator.count, 2)
        response = self.client.get(reverse('academic:admin_export', args=['subjects']))
        self.assertContains(response, 'Grade Levels')
        self.assertNotContains(response, '>Code<')
        self.assertNotContains(response, self.subject.code)
        self.assertContains(response, 'Grade 1, Grade 2')

    def test_teacher_and_guidance_cannot_access_subject_management_or_options(self):
        for actor in [self.teacher, self.guidance]:
            self.client.force_login(actor)
            self.assertEqual(self.client.get(reverse('academic:assignment_subject_options'), {'section': self.section1.pk}).status_code, 403)
            self.assertEqual(self.client.get(reverse('academic:school_setup_add', args=['subjects'])).status_code, 403)
