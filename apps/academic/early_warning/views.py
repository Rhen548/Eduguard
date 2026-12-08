"""Preparation views: input evidence only, never live model predictions."""
from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.http import JsonResponse
from django.shortcuts import redirect
from django.views.decorators.http import require_safe,require_POST
from ..views import authorized_page,_page
from ..grade_views import styled
from .services import accessible_books,preparation_report,freeze_inputs,export_report


class PreparationForm(forms.Form):
    book=forms.ModelChoiceField(queryset=None,label='Subject / class record',required=False,empty_label='Select a saved class record')
    def __init__(self,*args,user,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['book'].queryset=accessible_books(user).order_by('-section__school_year__name','section__grade_level__level_order','section__name','subject__name','period__order')


@authorized_page('early_warning')
@require_safe
def preparation(request):
    form=PreparationForm(request.GET or None,user=request.user)
    report=None;history=[]
    if form.is_bound and form.is_valid() and form.cleaned_data['book']:
        book=form.cleaned_data['book']
        from .research_services import registration
        if registration(book):
            from django.urls import reverse
            return redirect(reverse('academic:early_warning')+'?book='+str(book.pk))
        from ..models import EarlyWarningDemoScenario
        report=preparation_report(request.user,book.pk,replay=EarlyWarningDemoScenario.objects.filter(gradebook=book).exists())
        history=book.enrollments.filter(early_warning_snapshots__isnull=False).values('student_id','student__last_name','student__first_name',
                 'early_warning_snapshots__id','early_warning_snapshots__cutoff_date','early_warning_snapshots__created_at').order_by('-early_warning_snapshots__created_at')[:30]
    return _page(request,'early_warning_preparation','early_warning','Early Warning Preparation','Review saved submission evidence before connecting the trained model.',
                 form=styled(form),report=report,snapshot_history=history)


@authorized_page('early_warning')
@require_safe
def readiness_json(request,book_pk):
    from django.shortcuts import get_object_or_404
    book=get_object_or_404(accessible_books(request.user),pk=book_pk)
    from .research_services import registration,readiness
    if registration(book):
        try:report=readiness(book)
        except (ValidationError,ValueError,OSError):
            return JsonResponse({'error':'Research input readiness could not be verified. Check the model package and source evidence; saved records were retained.'},status=503)
        return JsonResponse({'gradebook_id':book.pk,'research_only':True,'source_target':report['contract']['target'],
            'school_validated':False,'messages':report['messages'],
            'students':[{'student_id':r['student'].pk,'features':r['features'],'status':r['status'],'messages':r['messages']} for r in report['rows']]})
    from ..models import EarlyWarningDemoScenario
    report=preparation_report(request.user,book_pk,replay=EarlyWarningDemoScenario.objects.filter(gradebook_id=book_pk).exists())
    response=JsonResponse(export_report(report))
    response['Content-Disposition']=f'attachment; filename="eduguard-input-readiness-{book_pk}.json"'
    return response


@authorized_page('early_warning')
@require_POST
def freeze(request,book_pk):
    # This endpoint accepts confirmation only. IDs/features/cutoff come from the
    # scoped backend, never a client-supplied or backdated feature payload.
    from django.shortcuts import get_object_or_404
    get_object_or_404(accessible_books(request.user),pk=book_pk)
    from .research_services import registration
    if registration(get_object_or_404(accessible_books(request.user),pk=book_pk)):
        from django.urls import reverse
        messages.info(request,'Use Analyze verified inputs in the research presentation record. No separate legacy snapshot was created.')
        return redirect(reverse('academic:early_warning')+'?book='+str(book_pk))
    if request.POST.get('confirm')!='on':
        messages.error(request,'Confirm that you reviewed the eligible inputs before freezing.')
    else:
        try:
            from ..models import EarlyWarningDemoScenario
            records=freeze_inputs(request.user,book_pk,replay=EarlyWarningDemoScenario.objects.filter(gradebook_id=book_pk).exists())
        except ValidationError as error:messages.error(request,' '.join(error.messages))
        else:messages.success(request,f'{len(records)} verified input snapshot(s) retained. No live prediction was run.')
    from django.urls import reverse
    return redirect(reverse('academic:early_warning_preparation')+'?book='+str(book_pk))
