"""Eligibility of saved academic alerts; no inference, grading, or mutations."""
from django.core.exceptions import ObjectDoesNotExist, ValidationError
from ..models import InterventionCase


def notification_issue(prediction):
    """Recheck sealed evidence and current review state before contacting anyone."""
    if prediction is None:
        return 'EARLY_WARNING_RESULT_MISSING'
    try:
        prediction.verify_integrity()
        snapshot=prediction.snapshot
        snapshot.verify_integrity()
        snapshot.source_state.verify_integrity()
        # clean() validates the cutoff, model contract, supported features,
        # observed roster and output interpretation. Source.clean() is not
        # rerun: its creation-time freshness rule is not a historical check.
        snapshot.clean()
        prediction.clean()
    except (ValidationError,ValueError,TypeError,KeyError,ObjectDoesNotExist):
        return 'EARLY_WARNING_EVIDENCE_INVALID'
    if not prediction.flagged:
        return 'EARLY_WARNING_NOT_FLAGGED'
    case=InterventionCase.objects.filter(prediction_id=prediction.pk).only('status').first()
    if case is None:
        return 'EARLY_WARNING_REVIEW_MISSING'
    if case.status==InterventionCase.Status.RESOLVED:
        return 'EARLY_WARNING_REVIEW_RESOLVED'
    if case.status not in {InterventionCase.Status.OPEN,InterventionCase.Status.IN_PROGRESS}:
        return 'EARLY_WARNING_REVIEW_MISSING'
    return None


def notification_body(prediction):
    student=prediction.snapshot.enrollment.student
    name=' '.join(f'{student.first_name} {student.last_name}'.split())
    subject=' '.join(prediction.snapshot.source_state.gradebook.subject.name.split())
    if len(subject)>80:subject=subject[:77]+'...'
    return (f'EduGuard: Si {name} ay may academic follow-up sa {subject}. '
            f'Makipag-ugnayan sa school adviser para sa pagsusuri at suporta. Ref EW-{prediction.pk}.')
