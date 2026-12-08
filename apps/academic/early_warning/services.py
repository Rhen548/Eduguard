"""Scoped preparation/storage services. Production prediction stays gated off."""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction, IntegrityError
from django.db.models import Exists,OuterRef
from django.shortcuts import get_object_or_404
from django.utils import timezone
from django.conf import settings
from ..models import Gradebook,GradeEnrollment,EarlyWarningFeatureSnapshot,EarlyWarningModelPrediction
from ..grade_services import visible_gradebooks,teaching_choices
from ..views import user_role
from .features import build_readiness
from .contract import MODEL_SHA256,CONTRACT_SHA256,MAPPING_VERSION,load_contract,validate_features,outside_reference


def accessible_books(user):
    if not user.is_authenticated or not user.is_active:raise PermissionDenied('Sign in with an authorized academic account.')
    role=user_role(user)
    if role=='admin':return visible_gradebooks(user)
    if role!='teacher':raise PermissionDenied('Input preparation is limited to Principal and assigned subject Teachers. Guidance scope has not been expanded.')
    assignments=teaching_choices(user).filter(section_id=OuterRef('section_id'),subject_id=OuterRef('subject_id'))
    return visible_gradebooks(user).filter(Exists(assignments))


def preparation_report(user,book_pk,*,replay=False):
    book=get_object_or_404(accessible_books(user),pk=book_pk)
    return build_readiness(book,replay=replay)


def freeze_inputs(user,book_pk,*,replay=False):
    with transaction.atomic():
        # Use the grading workflow's book-only lock order. Period edits retain
        # their own source versions; a frozen record keeps its original window.
        get_object_or_404(accessible_books(user),pk=book_pk)
        get_object_or_404(Gradebook.objects.select_for_update(),pk=book_pk)
        book=get_object_or_404(accessible_books(user),pk=book_pk)
        report=build_readiness(book,replay=replay)
        eligible=[row for row in report['rows'] if row['status']=='READY']
        if not eligible:raise ValidationError('No verified, in-reference student inputs are ready to freeze. Review the readiness messages first.')
        source=report['source_state'];saved=[]
        enrollments={e.pk:e for e in GradeEnrollment.objects.filter(pk__in=[row['enrollment_id'] for row in eligible],gradebook=book).select_related('student')}
        for row in eligible:
            key={'enrollment':enrollments[row['enrollment_id']],'cutoff_date':report['cutoff_date'],'mapping_version':MAPPING_VERSION,'model_sha256':MODEL_SHA256}
            previous=EarlyWarningFeatureSnapshot.objects.filter(**key).first()
            if previous:
                previous.verify_integrity()
                if previous.features!=row['features'] or previous.source_state_id!=source.pk:raise ValidationError('A frozen input already exists with different provenance. The original was retained for review.')
                saved.append(previous);continue
            saved.append(EarlyWarningFeatureSnapshot.objects.create(**key,source_state=source,observation_start=report['observation_start'],
                          evaluation_context=report['evaluation_context'],contract_sha256=CONTRACT_SHA256,features=row['features'],provenance=row['provenance'],created_by=user,created_at=timezone.now()))
        return saved


def predict_frozen_input(user,snapshot_pk):
    """For the separately authorized integration step; no route calls this now."""
    snapshot=get_object_or_404(EarlyWarningFeatureSnapshot.objects.select_related('source_state__gradebook','enrollment'),pk=snapshot_pk,
                              source_state__gradebook__in=accessible_books(user))
    if not getattr(settings,'EARLY_WARNING_INTEGRATION_ENABLED',False):raise ValidationError('Live model integration is disabled. Input preparation and freezing are available separately.')
    snapshot.verify_integrity();snapshot.source_state.verify_integrity()
    contract=load_contract()
    validate_features(snapshot.features)
    if snapshot.model_sha256!=MODEL_SHA256 or snapshot.contract_sha256!=CONTRACT_SHA256 or outside_reference(snapshot.features,contract):
        raise ValidationError('Snapshot is not supported by the current frozen model contract.')
    previous=EarlyWarningModelPrediction.objects.filter(snapshot=snapshot,model_sha256=MODEL_SHA256).first()
    if previous:previous.verify_integrity();return previous
    from .worker import score_features,validate_output
    output=score_features(snapshot.features);validate_output(output,contract)
    try:
        with transaction.atomic():
            return EarlyWarningModelPrediction.objects.create(snapshot=snapshot,model_sha256=MODEL_SHA256,model_version=contract['model_version'],
                model_score=output['uncalibrated_model_score'],threshold=contract['threshold'],flagged=output['research_prediction']=='non_success',
                output=output,created_by=user,created_at=timezone.now())
    except IntegrityError:
        previous=EarlyWarningModelPrediction.objects.get(snapshot=snapshot,model_sha256=MODEL_SHA256)
        previous.verify_integrity();return previous


def export_report(report):
    return {'gradebook_id':report['book'].pk,'mapping_version':MAPPING_VERSION,'model_sha256':MODEL_SHA256,'contract_sha256':CONTRACT_SHA256,
        'model_version':report.get('model_version'),'evaluation_context':report.get('evaluation_context','LIVE'),
        'cutoff_day':report['cutoff_day'],'observation_start':report['observation_start'],'cutoff_date':report['cutoff_date'],
        'available_after':report['available_after'],'status':report['status'],'messages':report['messages'],
        'source_state_id':report['source_state'].pk if report['source_state'] else None,'ready_count':report['ready_count'],
        'research_only':True,'live_integration_enabled':bool(settings.EARLY_WARNING_INTEGRATION_ENABLED),
        'students':[{key:value for key,value in row.items() if key!='student'} for row in report['rows']]}
