"""Configure the verified SY 2026–2027 calendar without reassigning historical grades."""
from datetime import date
from types import SimpleNamespace
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from apps.academic.models import SchoolYear, GradingPeriod
from apps.academic.school_admin_views import _log


TERMS = [
    ('Term 1', date(2026, 6, 8), date(2026, 9, 15)),
    ('Term 2', date(2026, 9, 16), date(2026, 12, 18)),
    ('Term 3', date(2027, 1, 4), date(2027, 4, 8)),
]
SOURCE = 'DepEd Order 009, s. 2026; https://pia.gov.ph/news/deped-ensures-readiness-for-implementation-of-three-term-school-calendar/'


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true', help='Save the calendar; default is a read-only preview.')

    @transaction.atomic
    def handle(self, *args, **options):
        year = SchoolYear.objects.select_for_update().filter(name='2026-2027').first()
        if not year: raise CommandError('Create the school year 2026-2027 first.')
        for field, target in [('start_date', TERMS[0][1]), ('end_date', TERMS[-1][2])]:
            current = getattr(year, field)
            if current and current != target: raise CommandError(f'Existing {field} differs from the national calendar; review before applying.')
        planned = []
        for order, (name, start, end) in enumerate(TERMS, 1):
            existing = GradingPeriod.objects.filter(school_year=year, grading_scheme='TERM', order=order).first()
            if existing and (existing.start_date != start or existing.end_date != end):
                raise CommandError(f'{name} has different configured dates; review before applying.')
            if not existing and GradingPeriod.objects.filter(school_year=year, name=name).exists():
                raise CommandError(f'Existing name {name} conflicts; no historical period was renamed.')
            planned.append((existing, order, name, start, end))
            self.stdout.write(f'{name}: {start} to {end}')
        if not options['apply']:
            self.stdout.write('Preview only. Existing quarter records and gradebooks will be retained unchanged.')
            return
        actor = get_user_model().objects.filter(role='ADMIN', is_active=True).first()
        if not actor: raise CommandError('An active Principal is required for the calendar audit record.')
        request = SimpleNamespace(user=actor)
        if year.grading_scheme != 'TERM' or not year.start_date or not year.end_date:
            year.grading_scheme='TERM';year.start_date=TERMS[0][1];year.end_date=TERMS[-1][2]
            year.full_clean();year.save(update_fields=['grading_scheme','start_date','end_date'])
            _log(request,year,message='Configured DepEd three-term calendar; legacy periods and grades retained. '+SOURCE)
        for existing, order, name, start, end in planned:
            if existing: continue
            period=GradingPeriod(school_year=year,grading_scheme='TERM',order=order,name=name,start_date=start,end_date=end)
            period.full_clean();period.save()
            _log(request,period,created=True,message='Added verified national calendar dates. '+SOURCE)
        self.stdout.write(self.style.SUCCESS('Three-term calendar saved. No gradebook, score, student or legacy period was reassigned.'))
