"""Kindergarten gate access and bounded, idempotent guardian email delivery."""
import logging
import smtplib

from django.conf import settings
from django.core.mail import get_connection, send_mail
from django.db import transaction
from django.utils import timezone

from .models import ClassSection, GateEmail, GateEmailBudget, GateOperator, StudentGuardianContact


def is_gate_operator(user):
    return bool(user.is_authenticated and getattr(user, 'is_active', False) and not user.is_superuser
                and user.role == 'TEACHER' and GateOperator.objects.filter(teacher=user, is_active=True).exists())


def kindergarten_sections():
    return ClassSection.objects.filter(grade_level__department='KINDER', school_year__is_active=True).select_related('grade_level', 'school_year')


def queue_gate_email(record, kind):
    """Called inside the scan transaction. Missing contacts never cancel a scan."""
    item, created = GateEmail.objects.get_or_create(attendance=record, kind=kind)
    if created:
        transaction.on_commit(lambda: send_gate_email_safely(item.pk))
    return item


def send_gate_email_safely(pk):
    try:
        send_gate_email(pk)
    except Exception:
        # Do not log contact details, message contents, or SMTP errors containing secrets.
        logging.getLogger(__name__).warning('Gate email record %s requires technical review.', pk)


def send_gate_email(pk):
    """Reserve quota before I/O. Ambiguous attempts are never retried automatically."""
    with transaction.atomic():
        item = GateEmail.objects.select_for_update().get(pk=pk)
        if item.status != GateEmail.Status.QUEUED:
            return
        contact = StudentGuardianContact.objects.filter(student_id=item.attendance.student_id).first()
        error = ''
        if not contact or not contact.email or not contact.email_consent:
            error = 'GUARDIAN_EMAIL_NOT_AUTHORIZED'
        elif not getattr(settings, 'GATE_EMAIL_ENABLED', True):
            error = 'GATE_EMAIL_DISABLED'
        elif settings.EMAIL_BACKEND != 'django.core.mail.backends.smtp.EmailBackend':
            error = 'EXTERNAL_SMTP_NOT_CONFIGURED'
        elif not settings.EMAIL_HOST or not settings.DEFAULT_FROM_EMAIL:
            error = 'EXTERNAL_SMTP_NOT_CONFIGURED'
        if error:
            item.status, item.error_code = GateEmail.Status.SKIPPED, error
            item.save(update_fields=['status', 'error_code'])
            return
        budget, _ = GateEmailBudget.objects.get_or_create(day=timezone.localdate())
        budget = GateEmailBudget.objects.select_for_update().get(pk=budget.pk)
        limit = max(0, int(getattr(settings, 'GATE_EMAIL_DAILY_LIMIT', 200)))
        if budget.reserved >= limit:
            item.status, item.error_code = GateEmail.Status.SKIPPED, 'GATE_EMAIL_DAILY_LIMIT'
            item.save(update_fields=['status', 'error_code'])
            return
        budget.reserved += 1
        budget.save(update_fields=['reserved'])
        item.recipient, item.status, item.attempted_at = contact.email, GateEmail.Status.SENDING, timezone.now()
        item.save(update_fields=['recipient', 'status', 'attempted_at'])
    record = item.attendance
    stamp = record.time_in if item.kind == 'time_in' else record.time_out
    movement = 'na-record na pumasok sa gate ng paaralan' if item.kind == 'time_in' else 'na-record na lumabas sa gate ng paaralan'
    body = (f'Magandang araw. Si {record.student.first_name} {record.student.last_name} ay {movement} '
            f'noong {timezone.localtime(stamp):%b %d, %Y %I:%M:%S %p} PHT.\n\n'
            'EduGuard')
    try:
        connection = get_connection(timeout=5)
        sent = send_mail('EduGuard - ' + ('Gate time-in' if item.kind == 'time_in' else 'Gate time-out'),
                         body, settings.DEFAULT_FROM_EMAIL, [item.recipient], connection=connection)
        status, error = (GateEmail.Status.ACCEPTED, '') if sent == 1 else (GateEmail.Status.FAILED, 'SMTP_REJECTED')
    except smtplib.SMTPResponseException:
        status, error = GateEmail.Status.FAILED, 'SMTP_REJECTED'
    except Exception:
        status, error = GateEmail.Status.UNKNOWN, 'VERIFY_PROVIDER_BEFORE_RETRY'
    GateEmail.objects.filter(pk=pk, status=GateEmail.Status.SENDING).update(status=status, error_code=error)
