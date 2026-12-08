"""Guidance attendance is read-only and limited to learners in assigned cases."""
from django import forms
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Q
from django.utils import timezone
from django.views.decorators.http import require_safe
from .views import _page,user_role
from .models import AttendanceRecord,ClassSection,Student
from .intervention_services import visible_cases
from .grade_views import styled
from .staff_reporting import csv_response


class GuidanceAttendanceFilter(forms.Form):
    section=forms.ModelChoiceField(queryset=ClassSection.objects.none(),required=False,empty_label='All assigned learner sections')
    date=forms.DateField(widget=forms.DateInput(format='%Y-%m-%d',attrs={'type':'date'}))
    def clean_date(self):
        value=self.cleaned_data['date']
        if value>timezone.localdate():raise forms.ValidationError('Choose today or a previous date.')
        return value


@require_safe
def guidance_attendance(request):
    if user_role(request.user)!='guidance':raise PermissionDenied
    ids=visible_cases(request.user).values('prediction__snapshot__enrollment__student_id')
    people=Student.objects.filter(pk__in=ids)
    scans=AttendanceRecord.objects.filter(student_id__in=ids).select_related('student','section__grade_level','section__school_year')
    data=request.GET.copy()
    if 'date' not in data:data['date']=timezone.localdate().isoformat()
    form=GuidanceAttendanceFilter(data)
    form.fields['section'].queryset=ClassSection.objects.filter(Q(pk__in=people.values('section_id'))|Q(pk__in=scans.values('section_id'))).select_related('school_year','grade_level').distinct()
    form.fields['date'].widget.attrs['max']=timezone.localdate().isoformat()
    rows=[]
    if form.is_valid():
        selected=form.cleaned_data['section'];scans=scans.filter(attendance_date=form.cleaned_data['date'])
        if selected:scans=scans.filter(section=selected);people=people.filter(Q(section=selected)|Q(pk__in=scans.values('student_id')))
        records={record.student_id:record for record in scans}
        for person in people.order_by('last_name','first_name','pk'):
            record=records.get(person.pk)
            rows.append({'student':person,'record':record,'status':'Completed' if record and record.time_out else 'Time-in recorded' if record else 'Not recorded'})
    if request.GET.get('export')=='csv':
        if not form.is_valid():
            from django.http import HttpResponse
            return HttpResponse('Correct the attendance filters before exporting.',status=400)
        headers=['Student ID','LRN','Student','Date','Recorded section','Time-in (PHT)','Time-out (PHT)','Recording status']
        values=([row['student'].pk,row['student'].lrn,str(row['student']),form.cleaned_data['date'],str(row['record'].section) if row['record'] else '',
            timezone.localtime(row['record'].time_in).isoformat() if row['record'] else '',
            timezone.localtime(row['record'].time_out).isoformat() if row['record'] and row['record'].time_out else '',row['status']] for row in rows)
        return csv_response('eduguard-guidance-attendance.csv',headers,values)
    return _page(request,'guidance_attendance','attendance','Attendance','Read-only attendance for learners in your assigned academic support cases.',
        attendance_filter=styled(form),record_page=Paginator(rows,30).get_page(request.GET.get('page')),
        assigned_count=len(rows),time_in_count=sum(bool(row['record']) for row in rows),time_out_count=sum(bool(row['record'] and row['record'].time_out) for row in rows),
        export_query=data.urlencode())
