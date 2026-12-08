"""Numeric grade checkpoints. Existing OULAD evidence remains unchanged."""
from ..models import AcademicObservation
from django.utils import timezone
from .integrity import digest


def capture_observation(book,*,actor=None,rows=None):
    if rows is None:
        from ..grade_services import grade_rows
        _,rows=grade_rows(book)
    payload={'schema':'academic-observation-v1','gradebook_id':book.pk,'book_version':book.version,
        'subject_id':book.subject_id,'section_id':book.section_id,'period_id':book.period_id,
        'period_start':book.period.start_date.isoformat() if book.period.start_date else None,
        'period_end':book.period.end_date.isoformat() if book.period.end_date else None,
        'finalized':book.is_finalized,'finalized_at':book.finalized_at.isoformat() if book.finalized_at else None,
        'policy_id':book.policy_id,'passing_grade':book.policy.passing_grade if book.policy_id else None,
        'transmutation_configured':bool(book.policy_id and book.policy.transmutation),
        'students':[{'student_id':row['student'].pk,'enrollment_id':row['enrollment'].pk,
            'initial_grade':str(row['initial_grade']) if row['initial_grade'] is not None else None,
            'subject_grade':row['quarterly_grade'],'complete':row['ready'],
            'components':[{key:str(value) if value is not None else None for key,value in component.items()}
                          for component in row['components']]} for row in rows]}
    fingerprint=digest(payload)
    latest=book.academic_observations.first()
    if latest:
        latest.verify_integrity()
        if latest.payload_hash==fingerprint:return latest
    return AcademicObservation.objects.create(gradebook=book,book_version=book.version,payload=payload,
        payload_hash=fingerprint,observed_by=actor,observed_at=timezone.now())
