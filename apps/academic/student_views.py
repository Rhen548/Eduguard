"""Administrative directory and read-only student profile using permanent Student IDs."""
import json
from urllib.parse import urlencode
from django import forms
from django.contrib.admin.models import LogEntry
from django.core.paginator import Paginator
from django.db.models import Count,Q,F
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404
from django.urls import reverse
from django.views.decorators.http import require_safe
from .models import Student,SchoolYear,GradeLevel,ClassSection,GradeResult,AttendanceRecord,RequirementRecord
from .views import _page,authorized_page,user_role


class DirectoryFilter(forms.Form):
    school_year=forms.ModelChoiceField(queryset=SchoolYear.objects.all(),required=False,empty_label='All school years')
    grade=forms.ModelChoiceField(queryset=GradeLevel.objects.all(),required=False,empty_label='All grades')
    section=forms.ModelChoiceField(queryset=ClassSection.objects.select_related('grade_level','school_year'),required=False,empty_label='All sections')
    status=forms.ChoiceField(required=False,choices=[('','All statuses')]+list(Student.Status.choices))
    assignment=forms.ChoiceField(choices=[('assigned','Assigned students'),('unassigned','Unassigned students'),('all','All assignments')])
    q=forms.CharField(required=False,max_length=150,label='Search name or LRN')

    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        for field in self.fields.values():field.widget.attrs['class']='select-input' if isinstance(field.widget,forms.Select) else 'text-input'

    def clean(self):
        data=super().clean();section=data.get('section');year=data.get('school_year');grade=data.get('grade')
        if data.get('assignment')=='unassigned' and (section or grade):self.add_error('assignment','Clear grade and section filters when viewing unassigned students.')
        if section and year and section.school_year_id!=year.pk:self.add_error('section','Choose a section in the selected school year.')
        if section and grade and section.grade_level_id!=grade.pk:self.add_error('section','Choose a section in the selected grade.')
        return data


def directory(request):
    data=request.GET.copy()
    if 'school_year' not in data:
        year=SchoolYear.objects.filter(is_active=True).first();data['school_year']=str(year.pk) if year else ''
    if 'assignment' not in data:data['assignment']='assigned'
    form=DirectoryFilter(data);valid=form.is_valid()
    students=Student.objects.select_related('section__grade_level','section__school_year','section__adviser').none()
    year=None;unassigned_included=False
    if valid:
        values=form.cleaned_data;year=values.get('school_year')
        unassigned_included=values['assignment'] in ('unassigned','all')
        students=Student.objects.select_related('section__grade_level','section__school_year','section__adviser')
        if values['assignment']=='unassigned':students=students.filter(section=None);year=None
        else:
            if values['assignment']=='assigned':students=students.exclude(section=None)
            if year:students=students.filter(Q(section__school_year=year)|Q(section=None)) if values['assignment']=='all' else students.filter(section__school_year=year)
        if values.get('grade'):students=students.filter(section__grade_level=values['grade'])
        if values.get('section'):students=students.filter(section=values['section'])
        if values.get('status'):students=students.filter(status=values['status'])
        for token in values.get('q','').split():students=students.filter(Q(first_name__icontains=token)|Q(middle_name__icontains=token)|Q(last_name__icontains=token)|Q(lrn__icontains=token))
    students=students.order_by('last_name','first_name','pk')
    page=Paginator(students,30).get_page(request.GET.get('page'));ids=[student.pk for student in page]
    academic=user_role(request.user)=='admin';grades={};attendance={}
    if academic and ids:
        results=GradeResult.objects.filter(enrollment__student_id__in=ids,enrollment__is_active=True,book_version=F('enrollment__gradebook__version'))
        scans=AttendanceRecord.objects.filter(student_id__in=ids)
        if year:results=results.filter(enrollment__gradebook__section__school_year=year);scans=scans.filter(section__school_year=year)
        grades={row['enrollment__student_id']:row for row in results.values('enrollment__student_id').annotate(initials=Count('pk',filter=Q(initial_grade__isnull=False)),finals=Count('pk',filter=Q(enrollment__gradebook__is_finalized=True,quarterly_grade__isnull=False)))}
        attendance={row['student_id']:row['count'] for row in scans.values('student_id').annotate(count=Count('pk'))}
    query={key:data.get(key,'') for key in form.fields}
    records=[{'student':student,'initials':grades.get(student.pk,{}).get('initials',0),'finals':grades.get(student.pk,{}).get('finals',0),'attendance':attendance.get(student.pk,0)} for student in page]
    def link(number):return '?'+urlencode({**query,'page':number})
    return _page(request,'student_directory','students','Student Directory','Find student identities, current section assignments and saved monitoring records.',
        directory_filter=form,selection_valid=valid,student_page=page,rows=records,academic=academic,filter_query=urlencode(query),
        previous_url=link(page.previous_page_number()) if page.has_previous() else '',next_url=link(page.next_page_number()) if page.has_next() else '',
        unassigned_count=Student.objects.filter(section=None).count(),active_count=students.filter(status='ACTIVE').count(),selected_year=year,unassigned_included=unassigned_included)


@authorized_page('students')
@require_safe
def profile(request,pk):
    if user_role(request.user) not in ('admin','ict'):return HttpResponseForbidden('This administrative student profile is restricted to the Principal and ICT Coordinator.')
    student=get_object_or_404(Student.objects.select_related('section__grade_level','section__school_year','section__adviser'),pk=pk)
    academic=user_role(request.user)=='admin'
    grades=[];attendance=[];requirements=[]
    if academic:
        grades=GradeResult.objects.filter(enrollment__student=student).select_related('enrollment__gradebook__subject','enrollment__gradebook__section__school_year','enrollment__gradebook__section__grade_level','enrollment__gradebook__period').order_by('-enrollment__gradebook__section__school_year__name','enrollment__gradebook__period__order','pk')
        attendance=AttendanceRecord.objects.filter(student=student).select_related('section__school_year','section__grade_level').order_by('-attendance_date','-pk')
        requirements=RequirementRecord.objects.filter(student=student).select_related('requirement__section__school_year','requirement__section__grade_level').order_by('-updated_at','-pk')
    history=LogEntry.objects.filter(content_type__app_label='academic',content_type__model='student',object_id=str(pk)).select_related('user').order_by('-action_time','-pk')
    history_page=Paginator(history,20).get_page(request.GET.get('history_page'))
    sections={str(s.pk):str(s) for s in ClassSection.objects.select_related('grade_level','school_year')}
    changes=[];labels={'section_id':'Section assignment','status':'Student status','lrn':'LRN','first_name':'First name','middle_name':'Middle name','last_name':'Last name','birth_date':'Birth date'}
    for entry in history_page:
        try:payload=json.loads(entry.change_message)
        except (ValueError,TypeError):payload={}
        fields=[]
        detailed=(isinstance(payload,dict) and payload.get('action')=='school_setup_changed'
            and 'previous' in payload and isinstance(payload.get('current'),dict)
            and (payload['previous'] is None or isinstance(payload['previous'],dict)))
        if detailed:
            previous=payload.get('previous') or {};current=payload.get('current') or {}
            for key,label in labels.items():
                old=previous.get(key);new=current.get(key)
                if payload.get('previous') is None and key!='section_id' and new in (None,'None',''):continue
                if old!=new:
                    if key=='section_id':old='Not recorded' if payload.get('previous') is None else sections.get(old,'Unassigned' if old in (None,'None') else f'Section ID {old}');new=sections.get(new,'Unassigned' if new in (None,'None') else f'Section ID {new}')
                    fields.append({'label':label,'previous':old if old not in (None,'None','') else 'Not recorded','current':new if new not in (None,'None','') else 'Not recorded'})
        changes.append({'entry':entry,'fields':fields,'details_available':detailed})
    grade_page=Paginator(grades,20).get_page(request.GET.get('grades_page'))
    grade_rows=[]
    for result in grade_page:
        book=result.enrollment.gradebook
        current=result.book_version==book.version
        grade_rows.append({'result':result,'book':book,'current':current,'archived':not result.enrollment.is_active})
    pages={'grades':grade_page,'attendance':Paginator(attendance,20).get_page(request.GET.get('attendance_page')),'requirements':Paginator(requirements,20).get_page(request.GET.get('requirements_page')),'history':history_page}
    links={}
    for key,page in pages.items():
        query=request.GET.copy()
        if page.has_previous():query[key+'_page']=page.previous_page_number();previous='?'+query.urlencode()
        else:previous=''
        if page.has_next():query[key+'_page']=page.next_page_number();following='?'+query.urlencode()
        else:following=''
        links[key]={'previous':previous,'next':following}
    back={key:request.GET[key] for key in ['school_year','grade','section','status','assignment','q','page'] if key in request.GET}
    return _page(request,'student_profile','students','Student Profile','Permanent student identity and saved record history.',
        student=student,academic=academic,grade_rows=grade_rows,grade_page=grade_page,attendance_page=pages['attendance'],requirement_page=pages['requirements'],history_page=history_page,changes=changes,links=links,
        directory_url=reverse('academic:students')+('?' + urlencode(back) if back else ''))
