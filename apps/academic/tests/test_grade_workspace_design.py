"""Design state, scoped search and preservation of the existing grade computation."""
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

from django.db import connection
from django.test import TestCase, override_settings
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from . import test_grade_workspace as fixtures
from ..grade_services import grade_rows, save_results, scoped_policy
from ..models import Student, GradeEnrollment, GradeScore, GradeResult


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False,
                   PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class GradeWorkspaceDesignTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        fixtures.UnifiedRecordTests.setUpTestData.__func__(cls)
        cls.book.policy = scoped_policy(cls.policy)
        cls.book.save(update_fields=['policy'])
        for score in GradeScore.objects.filter(enrollment=cls.enrollment).select_related('assessment'):
            score.raw_score = {'WW': 18, 'PT': 45, 'QA': 40}[score.assessment.category]
            score.save(update_fields=['raw_score'])
        save_results(cls.book)

    def setUp(self):
        self.client.force_login(self.teacher)

    def url(self, name='gradebook_detail', *args):
        return reverse('academic:' + name, args=args or [self.book.pk])

    def test_all_views_keep_current_filter_component_student_and_search(self):
        for tab in ['recording', 'assessments', 'computation', 'reports']:
            response = self.client.get(self.url(), {'tab': tab, 'component': 'PT', 'student': self.student.pk, 'q': 'Juan'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.context['selected_row']['student'].pk, self.student.pk)
            self.assertEqual(response.context['active_component'], 'PT')
            self.assertContains(response, 'data-grade-tab', count=4)
            for link in response.context['tabs']:
                params = parse_qs(urlsplit(link['url']).query)
                self.assertEqual(params['component'], ['PT'])
                self.assertEqual(params['student'], [str(self.student.pk)])
                self.assertEqual(params['q'], ['Juan'])
                self.assertEqual(params['section'], [str(self.section.pk)])

    def test_component_display_reuses_authoritative_results_and_keeps_all_score_inputs(self):
        response = self.client.get(self.url())
        row = response.context['selected_row']
        authoritative = grade_rows(self.book)[1][0]
        self.assertEqual(row['components'], authoritative['components'])
        self.assertEqual(row['initial_grade'], Decimal('87.00'))
        self.assertEqual(row['initial_grade'], authoritative['initial_grade'])
        self.assertEqual([group['weight'] for group in response.context['groups']], [20, 50, 30])
        for score in GradeScore.objects.filter(enrollment=self.enrollment):
            self.assertContains(response, 'data-score="' + str(score.pk) + '"')
        self.assertContains(response, 'data-inspector-initial')
        self.assertContains(response, 'Awaiting confirmed transmutation policy.')

    def test_student_search_covers_the_whole_authorized_roster_and_preserves_pagination(self):
        for index in range(34):
            student = Student.objects.create(lrn=f'77777777{index:04d}', first_name=f'Learner {index}', last_name='Zeta', section=self.section)
            GradeEnrollment.objects.create(gradebook=self.book, student=student)
        response = self.client.get(self.url(), {'component': 'QA', 'q': 'Zeta', 'page': 1})
        self.assertEqual(response.context['rows'].paginator.count, 34)
        params = parse_qs(urlsplit(response.context['next_url']).query)
        self.assertEqual(params['q'], ['Zeta'])
        self.assertEqual(params['component'], ['QA'])
        self.assertEqual(params['page'], ['2'])
        target = Student.objects.get(first_name='Learner 33')
        found = self.client.get(self.url(), {'q': target.lrn})
        self.assertEqual([row['student'].pk for row in found.context['rows']], [target.pk])
        comma = self.client.get(self.url(), {'q': 'Demo, Juan'})
        self.assertEqual(comma.context['rows'].paginator.count, 1)

    def test_missing_or_foreign_selection_falls_back_without_disclosing_other_students(self):
        for selected in ['not-an-id', '99999999999']:
            response = self.client.get(self.url(), {'student': selected, 'component': 'invalid'})
            self.assertEqual(response.context['selected_row']['student'].pk, self.student.pk)
            self.assertEqual(response.context['active_component'], 'WW')
        empty = self.client.get(self.url(), {'q': 'No matching learner'})
        self.assertIsNone(empty.context['selected_row'])
        self.assertContains(empty, 'No students match your search')

    def test_new_assessment_view_retains_edit_archive_and_submission_actions(self):
        response = self.client.get(self.url(), {'tab': 'assessments'})
        for assessment in self.book.assessments.all():
            for name, args in [('grade_assessment_edit', [self.book.pk, assessment.pk]),
                               ('grade_score_entry', [self.book.pk, assessment.pk]),
                               ('grade_remove', [self.book.pk, 'assessment', assessment.pk])]:
                self.assertContains(response, reverse('academic:' + name, args=args))

    def test_principal_can_inspect_but_cannot_encode_and_ict_still_cannot_open_gradebook(self):
        self.client.force_login(self.principal)
        for tab in ['recording', 'assessments', 'computation', 'reports']:
            response = self.client.get(self.url(), {'tab': tab})
            self.assertFalse(response.context['can_encode'])
            self.assertNotContains(response, 'data-grade-save')
            if tab == 'recording':
                self.assertContains(response, 'data-grade-student=')
                self.assertContains(response, 'readonly')
        self.client.force_login(self.ict)
        self.assertEqual(self.client.get(self.url()).status_code, 403)

    def test_loading_a_record_retains_new_view_state_through_canonical_redirect(self):
        response = self.client.get(reverse('academic:grades'), dict(load='1', tab='assessments', school_year=self.year.pk,
            grade=self.grade.pk, section=self.section.pk, subject=self.subject.pk, period=self.period.pk,
            component='QA', student=self.student.pk, q='Juan'))
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlsplit(response['Location']).query)
        self.assertEqual(params['tab'], ['assessments'])
        self.assertEqual(params['component'], ['QA'])
        self.assertEqual(params['q'], ['Juan'])

    def test_rendering_every_view_does_not_write_scores_results_or_policy(self):
        scores = list(GradeScore.objects.values())
        results = list(GradeResult.objects.values())
        with CaptureQueriesContext(connection) as queries:
            for tab in ['recording', 'assessments', 'computation', 'reports']:
                self.assertEqual(self.client.get(self.url(), {'tab': tab}).status_code, 200)
        self.assertFalse([q for q in queries if q['sql'].lstrip().upper().startswith(('INSERT', 'UPDATE', 'DELETE'))])
        self.assertEqual(list(GradeScore.objects.values()), scores)
        self.assertEqual(list(GradeResult.objects.values()), results)
