from django.core.exceptions import PermissionDenied,ValidationError
from django.db import transaction
from django.shortcuts import get_object_or_404
from .models import InterventionCase,InterventionFollowUp
from .views import user_role


def visible_cases(user):
    cases=InterventionCase.objects.select_related('assigned_to','prediction__snapshot__enrollment__student',
        'prediction__snapshot__source_state__gradebook__subject','prediction__snapshot__source_state__gradebook__section','prediction__snapshot__source_state__gradebook__period')
    role=user_role(user)
    if role=='admin':return cases
    if role=='guidance':return cases.filter(assigned_to=user)
    if role=='teacher':
        from .early_warning.services import accessible_books
        return cases.filter(prediction__snapshot__enrollment__gradebook__in=accessible_books(user))
    raise PermissionDenied('Academic case access is not available to this account.')


def update_case(user,case_pk,data):
    role=user_role(user)
    if role not in {'admin','guidance'}:raise PermissionDenied('Teachers may view their academic referrals; only Principal or assigned Guidance Staff can record interventions.')
    with transaction.atomic():
        get_object_or_404(visible_cases(user),pk=case_pk)
        case=get_object_or_404(InterventionCase.objects.select_for_update(),pk=case_pk)
        if role=='guidance' and case.assigned_to_id!=user.pk:raise PermissionDenied('This case is no longer assigned to you.')
        if case.version!=data['version']:raise ValidationError('Another staff member updated this case. Reload before saving; the newer history was kept.')
        previous=f'{case.get_status_display()}; guidance staff ID {case.assigned_to_id or "unassigned"}; follow-up {case.follow_up_on or "not set"}'
        case.status=data['status'];case.follow_up_on=data.get('follow_up_on');case.resolution=data.get('resolution','').strip()
        if role=='admin':case.assigned_to=data.get('assigned_to')
        case.version+=1;case.save()
        InterventionFollowUp.objects.create(case=case,status=case.status,recorded_by=user,note=data['note'].strip()+'\nPrevious: '+previous)
        return case
