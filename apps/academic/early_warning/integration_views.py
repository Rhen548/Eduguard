import csv
import json
from io import StringIO
from django import forms
from django.contrib import messages
from django.core.exceptions import PermissionDenied,ValidationError
from django.http import HttpResponse
from django.shortcuts import get_object_or_404,redirect
from django.urls import reverse
from django.views.decorators.http import require_safe,require_POST
from django.conf import settings
from ..views import authorized_page,_page,user_role
from ..grade_views import styled
from ..models import EarlyWarningModelPrediction,EarlyWarningDemoScenario
from .services import accessible_books
from .features import build_readiness
from .automation import run_book


class RecordChoice(forms.ModelChoiceField):
    def label_from_instance(self,book):
        return f'{book.section.name} · {book.period.name} · {book.subject.name}'


class SelectionForm(forms.Form):
    book=RecordChoice(queryset=None,required=False,label='Subject / class record',empty_label='All authorized records')
    def __init__(self,*args,user,books=None,presentation_only=False,**kwargs):
        super().__init__(*args,**kwargs)
        self.fields['book'].queryset=accessible_books(user) if books is None else books
        if presentation_only:self.fields['book'].empty_label=None


def latest_research_book(books):
    scenarios=EarlyWarningDemoScenario.objects.filter(gradebook__in=books).select_related(
        'gradebook__section__school_year','gradebook__section__grade_level','gradebook__subject',
        'gradebook__period','gradebook__teacher','gradebook__policy').order_by('-pk')
    for scenario in scenarios:
        try:metadata=json.loads(scenario.description)
        except (ValueError,TypeError):continue
        if isinstance(metadata,dict) and metadata.get('kind')=='attendance_grade_research_v1':
            return scenario.gradebook
    return None


@authorized_page('early_warning')
@require_safe
def overview(request):
    if user_role(request.user)=='guidance':
        from ..intervention_services import visible_cases
        return _page(request,'early_warning_guidance','early_warning','Early Warning Referrals','Review your assigned academic support referrals.',cases=visible_cases(request.user))
    authorized=accessible_books(request.user)
    latest=latest_research_book(authorized)
    history_mode=request.GET.get('history')=='1'
    requested=request.GET.get('book','')
    # Old bookmarks and report links retain access to their original records.
    # The ordinary navigation defaults to the latest analyzable research period.
    if latest and requested and requested!=str(latest.pk):history_mode=True
    presentation_only=bool(latest and not history_mode)
    books=authorized.filter(pk=latest.pk) if presentation_only else authorized
    data=request.GET.copy()
    if presentation_only and not data.get('book'):data['book']=str(latest.pk)
    form=SelectionForm(data or None,user=request.user,books=books,presentation_only=presentation_only)
    selected=None;report=None
    if form.is_bound:
        if not form.is_valid():books=books.none()
        elif form.cleaned_data['book']:
            selected=form.cleaned_data['book'];books=books.filter(pk=selected.pk)
            from .research_services import registration,readiness
            try:
                report=readiness(selected) if registration(selected) else build_readiness(selected,replay=EarlyWarningDemoScenario.objects.filter(gradebook=selected).exists())
            except (ValidationError,ValueError,OSError):
                messages.error(request,'The selected model inputs could not be verified. Saved records were retained; check the model package and source evidence before analysis.')
    predictions=EarlyWarningModelPrediction.objects.filter(snapshot__enrollment__gradebook__in=books).select_related(
        'snapshot__enrollment__student','snapshot__source_state__gradebook__subject','snapshot__source_state__gradebook__section','intervention_case').order_by('-created_at')
    results=[];unverified=0
    for prediction in predictions[:200]:
        try:prediction.verify_integrity();prediction.snapshot.verify_integrity();prediction.snapshot.source_state.verify_integrity()
        except ValidationError:
            unverified+=1
            continue
        from .research_contract import PREFIX
        prediction.is_attendance_research=prediction.snapshot.mapping_version.startswith(PREFIX)
        prediction.display_score=round(prediction.model_score*100,2);results.append(prediction)
    return _page(request,'early_warning_live','early_warning','Early Warning Insights','Saved model signals and academic follow-up.',
        form=styled(form),selected=selected,report=report,results=results,flagged=sum(p.flagged for p in results),
        demos=EarlyWarningDemoScenario.objects.filter(gradebook__in=books).select_related('gradebook'),can_prepare_demo=user_role(request.user)=='admin',
        integration_enabled=settings.EARLY_WARNING_INTEGRATION_ENABLED,unverified_results=unverified,
        history_mode=history_mode,latest_presentation=latest,show_legacy_tools=history_mode or latest is None)


@authorized_page('early_warning')
@require_POST
def analyze(request,book_pk):
    book=get_object_or_404(accessible_books(request.user),pk=book_pk)
    replay=EarlyWarningDemoScenario.objects.filter(gradebook=book).exists()
    if request.POST.get('confirm')!='on':messages.error(request,'Review the selected model inputs and confirm before running analysis.')
    else:
        try:
            from .research_services import registration,analyze as research_analyze
            results=research_analyze(request.user,book.pk) if registration(book) else run_book(request.user,book.pk,replay=replay)
        except (ValidationError,ValueError) as error:messages.error(request,' '.join(error.messages) if isinstance(error,ValidationError) else str(error))
        else:messages.success(request,f'{len(results)} results saved. Review cases and notifications updated.')
    from django.urls import reverse
    return redirect(reverse('academic:early_warning')+'?book='+str(book.pk))


@authorized_page('principal_administration')
@require_POST
def create_research_presentation(request):
    if request.POST.get('confirm')!='on':
        messages.error(request,'Confirm preparation of a separate research class. Existing results will be retained.')
        return redirect('academic:early_warning')
    from django.contrib.auth import get_user_model
    from .research_services import prepare
    teachers=get_user_model().objects.filter(role='TEACHER',is_active=True)
    teacher=teachers.filter(username='juan01').first() or teachers.order_by('pk').first()
    if teacher is None:
        messages.error(request,'An active assigned Teacher is required for the research presentation.')
        return redirect('academic:early_warning')
    try:book=prepare(request.user,teacher)
    except (ValidationError,ValueError) as error:
        messages.error(request,' '.join(error.messages) if isinstance(error,ValidationError) else str(error))
        return redirect('academic:early_warning')
    messages.success(request,'Research class prepared with saved assessment and attendance records. No predictions or SMS have been generated yet.')
    return redirect(reverse('academic:early_warning')+'?book='+str(book.pk))


@authorized_page('principal_administration')
@require_POST
def create_demo(request):
    from django.contrib.auth import get_user_model
    from .demo import prepare_demo
    teacher=get_user_model().objects.filter(username='juan01',role='TEACHER',is_active=True).first() or get_user_model().objects.filter(role='TEACHER',is_active=True).first()
    try:
        if teacher is None:raise ValidationError('Create an active Teacher account first.')
        book=prepare_demo(request.user,teacher)
        results=run_book(request.user,book.pk,replay=True)
    except (ValidationError,ValueError) as error:
        messages.error(request,' '.join(error.messages) if isinstance(error,ValidationError) else str(error));return redirect('academic:early_warning')
    messages.success(request,f'Test records opened. {len(results)} results available.')
    from django.urls import reverse
    return redirect(reverse('academic:early_warning')+'?book='+str(book.pk))


@authorized_page('early_warning')
@require_safe
def export_results(request):
    books=accessible_books(request.user)
    book_id=request.GET.get('book')
    if book_id:
        try:book=get_object_or_404(books,pk=int(book_id))
        except ValueError:
            from django.http import Http404
            raise Http404('Invalid class record.')
        books=books.filter(pk=book.pk)
    def csv_safe(value):return "'"+value if value.lstrip().startswith(('=','+','-','@','\t','\r')) else value
    output=StringIO(newline='');writer=csv.writer(output)
    writer.writerow(['Result ID','Student ID','Student','Subject','Cutoff','Context','Model score (uncalibrated)','Research threshold','Review signal','Model version'])
    for p in EarlyWarningModelPrediction.objects.filter(snapshot__enrollment__gradebook__in=books).select_related('snapshot__enrollment__student','snapshot__source_state__gradebook__subject'):
        try:p.verify_integrity();p.snapshot.verify_integrity();p.snapshot.source_state.verify_integrity()
        except ValidationError:
            return HttpResponse('Some results could not be verified. Review the saved records before exporting.',status=409,content_type='text/plain; charset=utf-8')
        student=p.snapshot.enrollment.student
        writer.writerow([csv_safe(str(v)) for v in [p.pk,student.pk,f'{student.last_name}, {student.first_name}',p.snapshot.source_state.gradebook.subject.name,
            p.snapshot.cutoff_date,p.snapshot.get_evaluation_context_display(),p.model_score,p.threshold,'For review' if p.flagged else 'Not flagged',p.model_version]])
    response=HttpResponse('\ufeff'+output.getvalue(),content_type='text/csv; charset=utf-8');response['Content-Disposition']='attachment; filename="eduguard-model-results.csv"';return response
