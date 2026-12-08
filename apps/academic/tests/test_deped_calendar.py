from datetime import date
from io import StringIO
from django.core.management import call_command
from django.core.management.base import CommandError
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from . import test_grade_workspace as fixtures
from ..models import GradingPeriod, Gradebook, GradeScore
from ..grade_forms import BookForm, RecordFilter
from ..grade_workspace import period_report
from ..school_admin_forms import GradingPeriodForm
from ..management.commands.configure_deped_calendar import TERMS


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False, PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class DepEdCalendarTests(TestCase):
    @classmethod
    def setUpTestData(cls):fixtures.UnifiedRecordTests.setUpTestData.__func__(cls)
    setUp=fixtures.UnifiedRecordTests.setUp
    url=fixtures.UnifiedRecordTests.url

    def configure(self,apply=True):
        call_command('configure_deped_calendar',apply=apply,stdout=StringIO())
        self.year.refresh_from_db()

    def test_preview_is_readonly_and_apply_preserves_historical_records(self):
        original=list(GradeScore.objects.values());period=self.book.period_id
        self.configure(False);self.assertEqual(self.year.grading_scheme,'QUARTER');self.assertEqual(GradingPeriod.objects.count(),1)
        self.configure();self.configure()
        self.assertEqual(self.year.grading_scheme,'TERM');self.assertEqual(self.year.start_date,date(2026,6,8))
        self.assertEqual(list(GradingPeriod.objects.filter(grading_scheme='TERM').values_list('name','start_date','end_date')),TERMS)
        self.book.refresh_from_db();self.assertEqual(self.book.period_id,period)
        self.assertEqual(list(GradeScore.objects.values()),original)
        self.assertEqual(GradingPeriod.objects.count(),4);self.assertEqual(Gradebook.objects.count(),1)
        self.assertIn('legacy quarter',str(GradingPeriod.objects.get(pk=period)))

    def test_conflicting_dates_do_not_write_anything(self):
        self.year.end_date=date(2027,3,31);self.year.save()
        with self.assertRaises(CommandError):self.configure()
        self.assertEqual(GradingPeriod.objects.count(),1);self.assertEqual(self.year.grading_scheme,'QUARTER')

    def test_new_books_use_terms_and_filters_retain_legacy_history(self):
        self.configure()
        form=BookForm(user=self.teacher)
        self.assertEqual(list(form.fields['period'].queryset.values_list('grading_scheme',flat=True)),['TERM']*3)
        historical=list(RecordFilter(user=self.teacher).fields['period'].queryset)
        self.assertIn(self.period,historical);self.assertEqual(len(historical),4)
        rejected=BookForm({'assignment':self.assignment.pk,'period':self.period.pk},user=self.teacher)
        self.assertFalse(rejected.is_valid());self.assertIn('period',rejected.errors)

    def test_term_reports_have_three_columns_and_never_mix_quarters(self):
        self.configure()
        term=GradingPeriod.objects.get(school_year=self.year,grading_scheme='TERM',order=2)
        book=Gradebook.objects.create(teacher=self.teacher,subject=self.subject,section=self.section,period=term,profile=self.book.profile,policy=self.book.policy)
        periods,_=period_report(self.teacher,book);self.assertEqual(len(periods),3)
        old_periods,_=period_report(self.teacher,self.book);self.assertEqual(old_periods,[self.period])
        report=self.client.get(self.url('grade_print',book.pk),{'report':'history'})
        self.assertContains(report,'Academic Term Report');self.assertNotContains(report,'Quarter 1')
        csv=self.client.get(self.url('grade_export',book.pk),{'report':'history'}).content.decode('utf-8-sig')
        self.assertIn('Term 2 Term Grade',csv);self.assertNotIn('Quarter 1',csv)
        self.assertContains(self.client.get(self.url('grade_print',self.book.pk),{'report':'history'}),'Academic Quarter Report')

    def test_period_form_requires_dates_valid_order_and_no_term_overlap(self):
        self.configure()
        base={'name':'Term 4','school_year':self.year.pk,'order':4,'start_date':'2027-04-01','end_date':'2027-04-08'}
        form=GradingPeriodForm(base);self.assertFalse(form.is_valid());self.assertIn('order',form.errors)
        form=GradingPeriodForm({**base,'order':3,'start_date':'','end_date':''})
        self.assertFalse(form.is_valid());self.assertIn('start_date',form.errors);self.assertIn('end_date',form.errors)
        # Model permits legacy fourth-quarter history but rejects a fourth term.
        period=GradingPeriod(name='Quarter 4',order=4,school_year=self.year,grading_scheme='QUARTER')
        period.full_clean()
        period.grading_scheme='TERM'
        with self.assertRaises(ValidationError):period.full_clean()
