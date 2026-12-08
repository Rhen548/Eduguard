"""Prospective source evidence. No backdated knowledge or raw grades."""
from django.db import transaction
from django.utils import timezone
from ..models import Gradebook, EarlyWarningSourceState
from .integrity import digest


def source_payload(book,assessments,rows):
    return {
        'schema':'ew-source-v1','gradebook_id':book.pk,'book_version':book.version,
        'teacher_id':book.teacher_id,'subject_id':book.subject_id,'section_id':book.section_id,
        'school_year_id':book.section.school_year_id,'period_id':book.period_id,
        'department':book.section.grade_level.department,'grade_level_order':book.section.grade_level.level_order,'profile':book.profile,
        'period':{'start':book.period.start_date.isoformat() if book.period.start_date else None,
                  'end':book.period.end_date.isoformat() if book.period.end_date else None,'scheme':book.period.grading_scheme},
        'enrollments':[{'id':row['enrollment'].pk,'student_id':row['student'].pk,'student_status':row['student'].status,'student_section_id':row['student'].section_id} for row in rows],
        'assessments':[{'id':a.pk,'category':a.category,'assigned_on':a.assessment_date.isoformat(),'due_on':a.due_date.isoformat()} for a in assessments],
        'submissions':[{'enrollment_id':row['enrollment'].pk,'assessment_id':cell['assessment'].pk,
                        'score_id':cell['score'].pk if cell['score'] else None,
                        'status':cell['score'].submission_status if cell['score'] else 'UNKNOWN',
                        'submitted_on':cell['score'].submitted_on.isoformat() if cell['score'] and cell['score'].submitted_on else None,
                        'as_of':cell['score'].submission_as_of.isoformat() if cell['score'] and cell['score'].submission_as_of else None,
                        'reviewed_at':cell['score'].submission_recorded_at.isoformat() if cell['score'] and cell['score'].submission_recorded_at else None}
                       for row in rows for cell in row['cells'] if cell['assessment'].category in {'WW','PT'}]
    }


def capture_state(book,*,actor=None,action='grade_record_saved',assessments=None,rows=None):
    if assessments is None or rows is None:
        from ..grade_services import grade_rows
        assessments,rows=grade_rows(book)
    payload=source_payload(book,assessments,rows);fingerprint=digest(payload)
    latest=book.early_warning_sources.first()
    if latest:
        latest.verify_integrity()
        if latest.payload_hash==fingerprint:return latest
    source=EarlyWarningSourceState.objects.create(gradebook=book,book_version=book.version,payload=payload,payload_hash=fingerprint,
                                                 observed_at=timezone.now(),observed_by=actor,action=action)
    from .automation import process_book_safely
    transaction.on_commit(lambda:process_book_safely(book.pk),robust=True)
    return source


def capture_baseline(book_pk,*,actor):
    with transaction.atomic():
        Gradebook.objects.select_for_update().get(pk=book_pk)
        book=Gradebook.objects.select_related('period','section__grade_level','policy').get(pk=book_pk)
        return capture_state(book,actor=actor,action='baseline_observed_now')
