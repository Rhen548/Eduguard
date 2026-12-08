"""Descriptive competency results; no conversion into numerical grades."""
from django import forms

RATINGS = [('Beginning', 'BG — Beginning'), ('Developing', 'DV — Developing'), ('Consistent', 'CO — Consistent')]
ALIASES = {'bg': 'Beginning', 'b': 'Beginning', 'dv': 'Developing', 'd': 'Developing', 'co': 'Consistent', 'c': 'Consistent',
           **{value.casefold(): value for value, _ in RATINGS}}


def rating_label(value):
    return ALIASES.get((value or '').strip().casefold(), '')


def has_rating(score):
    return bool(score and rating_label(score.descriptive_rating))


def clean_rating(value, previous=''):
    value = forms.CharField(required=False, max_length=100).clean(value)
    # Keep historical text intact when only its observation is being edited.
    if value == previous:
        return value
    if not value:
        return ''
    label = rating_label(value)
    if not label:
        raise forms.ValidationError('Choose Beginning, Developing, or Consistent. Numerical grades do not apply to Kindergarten.')
    return label


def progress_history(user, book):
    from .models import Gradebook, GradingPeriod
    from .grade_services import visible_gradebooks
    periods = list(GradingPeriod.objects.filter(school_year_id=book.section.school_year_id,
        grading_scheme=book.period.grading_scheme, order__gte=1, order__lte=4).order_by('order'))
    records = visible_gradebooks(user).filter(profile='KINDER', section_id=book.section_id,
        subject_id=book.subject_id, period_id__in=[p.pk for p in periods]).prefetch_related('assessments__scores', 'enrollments')
    lookup = {}
    for source in records:
        active = {e.pk: e.student_id for e in source.enrollments.all() if e.is_active}
        competencies = [a for a in source.assessments.all() if a.is_active]
        for enrollment_id, student_id in active.items():
            entries = []
            for task in competencies:
                score = next((s for s in task.scores.all() if s.enrollment_id == enrollment_id), None)
                entries.append({'title': task.title, 'rating': (rating_label(score.descriptive_rating) or score.descriptive_rating) if score else '',
                                'observation': score.observation if score else '', 'complete': has_rating(score)})
            complete = bool(entries) and all(e['complete'] for e in entries)
            lookup[(student_id, source.period_id)] = {'entries': entries,
                'status': 'Finalized' if source.is_finalized and complete else 'Complete — provisional' if complete else 'Incomplete observations'}
    rows = [{'student': e.student, 'cells': [lookup.get((e.student_id, p.pk), {'entries': [], 'status': 'No saved assessment'}) for p in periods]}
            for e in book.enrollments.filter(is_active=True).select_related('student')]
    return periods, rows
