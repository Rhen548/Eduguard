"""Scoped forms for the approved future-grade target; no prediction or SMS."""
from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import transaction
from django.http import JsonResponse
from django.shortcuts import get_object_or_404,redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_safe,require_POST,require_http_methods
from ..models import AttendanceDayReview,Gradebook
from ..views import authorized_page,_page
from ..grade_views import styled
from ..attendance_forms import AttendanceFilterForm
from .services import accessible_books
from .attendance_review import sections_for,DayReviewForm,save_review
from .academic_observations import capture_observation
from .academic_readiness import report_for


class AlignmentForm(forms.Form):
    book=forms.ModelChoiceField(queryset=None,label='Subject / class record',required=False,empty_label='Choose a class record')
    def __init__(self,*args,user,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['book'].queryset=accessible_books(user)


@authorized_page('early_warning')
@require_safe
def readiness(request):
    form=AlignmentForm(request.GET or None,user=request.user);report=None
    if form.is_bound and form.is_valid() and form.cleaned_data.get('book'):
        report=report_for(form.cleaned_data['book'])
    return _page(request,'academic_readiness','early_warning','Grade & Attendance Readiness',
        'Review records for next-period academic prediction.',form=styled(form),report=report)


@authorized_page('early_warning')
@require_POST
def capture(request,book_pk):
    get_object_or_404(accessible_books(request.user),pk=book_pk)
    if request.POST.get('confirm')!='on':messages.error(request,'Confirm that you reviewed the current records before capturing them.')
    else:
        try:
            with transaction.atomic():
                Gradebook.objects.select_for_update().get(pk=book_pk)
                book=get_object_or_404(accessible_books(request.user),pk=book_pk)
                capture_observation(book,actor=request.user)
        except ValidationError as error:messages.error(request,' '.join(error.messages))
        else:messages.success(request,'Current academic records captured. Earlier knowledge was not backdated; no prediction or SMS was generated.')
    return redirect(reverse('academic:academic_readiness')+'?book='+str(book_pk))


@authorized_page('early_warning')
@require_safe
def export(request,book_pk):
    book=get_object_or_404(accessible_books(request.user),pk=book_pk);report=report_for(book)
    data={'target':report['target'],'threshold':75,'as_of':report['as_of'],'gradebook_id':book.pk,
        'subject_id':book.subject_id,'source_period_id':book.period_id,
        'target_period_id':report['target_period'].pk if report['target_period'] else None,
        'model_ready':False,'prediction_generated':False,'messages':report['messages'],
        'training_gate':report['training_gate'],'students':[{key:value for key,value in row.items() if key!='student'} for row in report['rows']]}
    response=JsonResponse(data);response['Content-Disposition']=f'attachment; filename="grade-attendance-readiness-{book.pk}.json"'
    return response


@authorized_page('attendance')
@require_http_methods(['GET','POST'])
def attendance_review(request):
    sections=sections_for(request.user)
    data=(request.POST if request.method=='POST' else request.GET).copy()
    if not data.get('date'):data['date']=timezone.localdate().isoformat()
    chooser=AttendanceFilterForm(data,user=request.user)
    chooser.fields['section'].queryset=sections
    section=None;day=None;form=None;history=[]
    if chooser.is_valid() and chooser.cleaned_data.get('section'):
        section=chooser.cleaned_data['section'];day=chooser.cleaned_data['date']
        form=DayReviewForm(request.POST if request.method=='POST' else None,section=section,day=day)
        if request.method=='POST' and form.is_valid():
            try:save_review(request.user,section,day,form.cleaned_data)
            except ValidationError as error:form.add_error(None,error)
            else:
                messages.success(request,'Attendance review saved. QR timestamps and SMS records were kept.')
                return redirect(reverse('academic:attendance_review')+f'?section={section.pk}&date={day.isoformat()}')
        history=AttendanceDayReview.objects.filter(section=section,school_date=day).select_related('reviewed_by')[:5]
    return _page(request,'attendance_day_review','attendance','Review Daily Attendance',
        'Verify school days and attendance without inferring absence from a missing scan.',
        chooser=styled(chooser),review_form=styled(form) if form else None,section=section,school_date=day,review_history=history)
