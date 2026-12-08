"""Saved model signals create review cases and a deduplicated SMS outbox."""
from django.db import transaction
from django.utils import timezone
from ..models import InterventionCase,InterventionFollowUp


def apply_prediction(prediction,actor):
    prediction.verify_integrity();prediction.snapshot.verify_integrity()
    if not prediction.flagged:return None
    with transaction.atomic():
        case,created=InterventionCase.objects.get_or_create(prediction=prediction)
        if created:
            InterventionFollowUp.objects.create(case=case,status=case.status,recorded_by=actor,
                note='Automatically opened for human review from a saved model signal. No student outcome or disciplinary decision has been made.')
        from ..sms_services import queue_prediction
        queue_prediction(prediction)
    return case


def run_book(user,book_pk,*,replay=False):
    from .services import freeze_inputs,predict_frozen_input
    snapshots=freeze_inputs(user,book_pk,replay=replay)
    results=[]
    for snapshot in snapshots:
        result=predict_frozen_input(user,snapshot.pk)
        case=apply_prediction(result,user)
        from ..views import user_role
        if replay and user_role(user)=='admin' and case and case.version==1 and case.assigned_to_id is None:
            from django.contrib.auth import get_user_model
            from ..intervention_services import update_case
            staff=get_user_model().objects.filter(is_active=True,role='GUIDANCE').order_by('pk').first()
            if staff:
                from datetime import timedelta
                update_case(user,case.pk,{'version':case.version,'assigned_to':staff,'status':'OPEN',
                    'follow_up_on':timezone.localdate()+timedelta(days=1),'resolution':'',
                    'note':'DEMO assignment and planned follow-up for presentation. No actual learner counseling or assistance is claimed.'})
        results.append(result)
    return results


def process_book_safely(book_pk):
    """Post-commit processing never rolls back a correct grade/attendance save."""
    import logging
    from django.conf import settings
    from ..models import Gradebook
    from .features import build_readiness
    if not settings.EARLY_WARNING_INTEGRATION_ENABLED:return
    try:
        book=Gradebook.objects.select_related('teacher','period','section__grade_level','section__school_year','policy').get(pk=book_pk)
        if build_readiness(book)['ready_count']:run_book(book.teacher,book.pk)
    except Exception:
        logging.getLogger(__name__).warning('Early Warning processing could not complete for gradebook %s; saved academic records retained.',book_pk)
