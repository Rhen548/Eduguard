"""Principal monitoring summaries from saved records; no inferred risk or absences."""
from urllib.parse import urlencode
from datetime import timedelta
from math import ceil
from django import forms
from django.db.models import Count, F, Q
from django.urls import reverse
from django.utils import timezone
from .models import (AttendanceRecord, ClassSection, Gradebook, GradeResult,
    LearningMaterial, LearningRequirement, LessonPlan, RequirementRecord, SchoolYear,
    Student, TeachingAssignment)

DEMO_SECTION = 'DEMO - Principal Walkthrough'


class PrincipalSummaryFilter(forms.Form):
    school_year = forms.ModelChoiceField(queryset=SchoolYear.objects.all(), required=False, empty_label='All school years')
    date = forms.DateField(label='Attendance date (Philippine time)', widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():
            field.widget.attrs['class']='select-input' if isinstance(field.widget,forms.Select) else 'text-input'
        self.fields['date'].widget.attrs['max']=timezone.localdate().isoformat()

    def clean_date(self):
        value=self.cleaned_data['date']
        if value>timezone.localdate():raise forms.ValidationError('Choose today or a past attendance date.')
        return value


def summary_context(request):
    data=request.GET.copy()
    if 'school_year' not in data:
        year=SchoolYear.objects.filter(is_active=True).first()
        data['school_year']=str(year.pk) if year else ''
    if 'date' not in data:data['date']=timezone.localdate().isoformat()
    form=PrincipalSummaryFilter(data)
    context={'summary_filter':form,'summary_valid':False,'summary_scope':'Correct the filters to load records.',
        'summary_query':'','monitoring_metrics':[],'module_statuses':[], 'demo_sections':[],'principal_summary':True}
    if not form.is_valid():return context
    year=form.cleaned_data['school_year'];day=form.cleaned_data['date']
    def scoped(queryset,path='section__school_year'):
        return queryset.filter(**{path:year}) if year else queryset
    students=scoped(Student.objects.all())
    sections=scoped(ClassSection.objects.all(),'school_year')
    plans=scoped(LessonPlan.objects.all())
    requirements=scoped(LearningRequirement.objects.all())
    requirement_records=scoped(RequirementRecord.objects.all(),'requirement__section__school_year')
    books=scoped(Gradebook.objects.all())
    results=GradeResult.objects.filter(enrollment__gradebook__in=books,enrollment__is_active=True,
        book_version=F('enrollment__gradebook__version'))
    attendance=scoped(AttendanceRecord.objects.filter(attendance_date=day))
    stats=[('Registered students',students.count()),('Active students in selected scope',students.filter(status='ACTIVE').count()),
        ('Class sections',sections.count()),('Active teaching assignments',scoped(TeachingAssignment.objects.filter(is_active=True,teacher__is_active=True,teacher__role='TEACHER',subject__is_active=True)).count()),
        ('Learning materials',scoped(LearningMaterial.objects.all()).count()),('Submitted lesson plans',plans.count()),
        ('Approved lesson plans',plans.filter(status='APPROVED').count()),('Lesson plans needing revision',plans.filter(status='NEEDS_REVISION').count()),
        ('Learning requirements',requirements.count()),('Submitted requirement records',requirement_records.filter(status='SUBMITTED').count()),
        ('Pending requirement records',requirement_records.filter(status='PENDING').count()),('Missing requirement records',requirement_records.filter(status='MISSING').count()),
        ('Gradebooks',books.count()),('Finalized gradebooks',books.filter(is_finalized=True).count()),
        ('Computed Initial Grade records',results.filter(initial_grade__isnull=False).count()),
        ('Incomplete grade records',results.filter(remarks__startswith='Incomplete').count()),
        ('Finalized Quarterly Grade records',results.filter(enrollment__gradebook__is_finalized=True,quarterly_grade__isnull=False).count()),
        ('Time-in records on selected date',attendance.count()),('Completed time-out records on selected date',attendance.filter(time_out__isnull=False).count())]
    values=dict(stats)
    attendance_query=urlencode({'school_year':year.pk if year else '', 'start_date':day.isoformat(),'end_date':day.isoformat()})
    metrics=[{'label':label,'value':values[label],'url':reverse('academic:'+name)+suffix} for label,name,suffix in [
        ('Time-in records on selected date','attendance','?'+attendance_query),
        ('Completed time-out records on selected date','attendance','?'+attendance_query),
        ('Gradebooks','grades','?'+urlencode({'school_year':year.pk if year else ''})),
        ('Finalized Quarterly Grade records','grades','?'+urlencode({'school_year':year.pk if year else '', 'tab':'reports'}))]]
    statuses=[('Attendance','Connected','Daily time-in, time-out and scan history.','attendance'),
        ('Grade Management','Connected','Class records, computed grades and reports.','grades'),
        ('Lesson Plans','Connected','Schedules, submissions and reviews.','lesson_plans'),
        ('Requirements','Connected','Student requirements and submission status.','requirements'),
        ('Early Warning','Connected','Academic signals and review history.','early_warning'),
        ('Interventions','Connected','Support cases and follow-ups.','interventions')]
    context.update(summary_valid=True,statistics=stats,monitoring_metrics=metrics,module_statuses=statuses,
        additional_statistics=[(label,value) for label,value in stats[4:] if label not in {item['label'] for item in metrics}],
        summary_scope=f'{year.name if year else "All school years"} | Attendance: {day.isoformat()} (PHT)',
        summary_query=urlencode({'school_year':year.pk if year else '', 'date':day.isoformat()}),
        demo_sections=sections.filter(Q(name=DEMO_SECTION)|Q(gradebooks__early_warning_demo__isnull=False)).select_related('grade_level','school_year').distinct())
    return context


def dashboard_visual_context(summary):
    """Read-only presentation for the Principal dashboard; reports keep their existing summary."""
    if not summary['summary_valid']:
        return {'dashboard_visuals': None}

    values = dict(summary['statistics'])
    selection = summary['summary_filter'].cleaned_data
    year, day = selection['school_year'], selection['date']
    # DateField accepts year 1; keep valid historical filters from underflowing.
    start = day - timedelta(days=min(6, day.toordinal() - 1))
    attendance = AttendanceRecord.objects.filter(attendance_date__range=(start, day))
    plans = LessonPlan.objects.all()
    if year:
        attendance = attendance.filter(section__school_year=year)
        plans = plans.filter(section__school_year=year)
    daily = {
        row['attendance_date']: row
        for row in attendance.order_by().values('attendance_date').annotate(
            time_in=Count('pk'), time_out=Count('pk', filter=Q(time_out__isnull=False)))
    }
    days = []
    for offset in range((day - start).days + 1):
        current = start + timedelta(days=offset)
        counts = daily.get(current, {})
        days.append({'date': current.isoformat(), 'label': current.strftime('%d %b'),
                     'time_in': counts.get('time_in', 0), 'time_out': counts.get('time_out', 0)})

    peak = max(max(item['time_in'], item['time_out']) for item in days)
    step = max(1, ceil(peak / 4))
    ceiling = max(step, ceil(peak / step) * step)
    left, right, top, bottom = 44, 694, 18, 190

    def height(count):
        return f'{bottom - count / ceiling * (bottom - top):.2f}'

    for index, item in enumerate(days):
        item.update(x=f'{left + index / max(1, len(days) - 1) * (right - left):.2f}',
                    in_y=height(item['time_in']), out_y=height(item['time_out']))
    time_in_points = ' '.join(f"{item['x']},{item['in_y']}" for item in days)
    time_out_points = ' '.join(f"{item['x']},{item['out_y']}" for item in days)

    requirements = [
        {'label': 'Submitted', 'count': values['Submitted requirement records'], 'tone': 'submitted'},
        {'label': 'Pending', 'count': values['Pending requirement records'], 'tone': 'pending'},
        {'label': 'Missing', 'count': values['Missing requirement records'], 'tone': 'missing'},
    ]
    total = sum(item['count'] for item in requirements)
    submitted_end = requirements[0]['count'] / total * 100 if total else 0
    pending_end = sum(item['count'] for item in requirements[:2]) / total * 100 if total else 0

    plan_counts = dict(plans.order_by().values('status').annotate(count=Count('pk')).values_list('status', 'count'))
    plan_labels = dict(LessonPlan.Status.choices)
    plan_statuses = [
        {'code': code, 'label': plan_labels[code], 'count': plan_counts.get(code, 0), 'tone': tone}
        for code, tone in [('APPROVED', 'submitted'), ('NEEDS_REVISION', 'missing'),
                           ('SUBMITTED', 'review'), ('FOR_REVIEW', 'pending')]
    ]
    plan_peak = max(1, *(item['count'] for item in plan_statuses))
    for item in plan_statuses:
        item['width'] = f"{item['count'] / plan_peak * 100:.2f}"

    metrics = summary['monitoring_metrics']
    grade_links = {metric['label']: metric['url'] for metric in metrics[2:]}
    grade_labels = ['Gradebooks', 'Finalized gradebooks', 'Computed Initial Grade records',
                    'Incomplete grade records', 'Finalized Quarterly Grade records']
    return {'dashboard_visuals': {
        'school_stats': [dict(label=label, value=value, icon=icon)
                         for (label, value), icon in zip(summary['statistics'][:4],
                                                        ['i-users', 'i-check', 'i-grid', 'i-clipboard'])],
        'attendance': {
            'days': days, 'ticks': [{'value': value, 'y': height(value)} for value in range(0, ceiling + 1, step)],
            'time_in_points': time_in_points, 'time_out_points': time_out_points,
            'area': f"{days[0]['x']},{bottom} {time_in_points} {days[-1]['x']},{bottom}",
            'has_records': bool(peak), 'start': start, 'end': day, 'metrics': metrics[:2],
        },
        'requirements': {'statuses': requirements, 'total': total,
                         'submitted_end': f'{submitted_end:.4f}', 'pending_end': f'{pending_end:.4f}'},
        'lesson_plans': {'total': values['Submitted lesson plans'],
                         'bars': [item for item in plan_statuses if item['count']],
                         'zero_statuses': [item for item in plan_statuses if not item['count']]},
        'grades': [dict(label=label, value=values[label], url=grade_links.get(label, '')) for label in grade_labels],
    }}
