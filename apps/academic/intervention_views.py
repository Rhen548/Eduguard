from django.contrib import messages
from django.core.exceptions import ValidationError
from django.shortcuts import get_object_or_404,redirect
from django.views.decorators.http import require_safe,require_http_methods
from .views import authorized_page,_page,user_role
from .grade_views import styled
from .intervention_services import visible_cases,update_case
from .intervention_forms import CaseUpdateForm


@authorized_page('interventions')
@require_safe
def case_list(request):
    cases=visible_cases(request.user)
    status=request.GET.get('status','')
    if status in {'OPEN','IN_PROGRESS','RESOLVED'}:cases=cases.filter(status=status)
    return _page(request,'interventions_live','interventions','Intervention Management','Saved academic referrals, assignments and follow-up history.',cases=cases,status_filter=status)


@authorized_page('interventions')
@require_http_methods(['GET','POST'])
def case_detail(request,pk):
    case=get_object_or_404(visible_cases(request.user),pk=pk)
    editable=user_role(request.user) in {'admin','guidance'}
    if request.method=='POST' and not editable:
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied('Teachers cannot record interventions.')
    form=CaseUpdateForm(request.POST or None,case=case,principal=user_role(request.user)=='admin',initial={
        'version':case.version,'status':case.status,'assigned_to':case.assigned_to_id,'follow_up_on':case.follow_up_on,'resolution':case.resolution}) if editable else None
    if form and request.method=='POST' and form.is_valid():
        try:update_case(request.user,case.pk,form.cleaned_data)
        except ValidationError as error:form.add_error(None,error)
        else:messages.success(request,'Case and follow-up history saved.');return redirect('academic:intervention_detail',pk=case.pk)
    return _page(request,'intervention_detail','interventions','Academic Support Case','Review the model signal and record the assistance provided.',
        case=case,form=styled(form) if form else None,follow_ups=case.follow_ups.select_related('recorded_by') if editable else [])
