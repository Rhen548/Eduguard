"""Provider-independent delivery with explicit test routing and a persistent outbox.

Queued/provider-accepted is not handset delivery. A timed-out POST is never
automatically retried because the provider may already have accepted it.
"""
from dataclasses import dataclass
import re
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import F
from django.utils import timezone
from .models import SmsNotification,StudentGuardianContact


@dataclass(frozen=True)
class GatewayReceipt:
    """A gateway's verified result, normalized before it reaches the outbox."""
    message_id: str
    recipient: str
    status: str
    provider_status: str = ''
    tracking_available: bool = True


class GatewayRejected(Exception):
    """The gateway explicitly rejected a request before accepting the message."""


class GatewayUncertain(Exception):
    """A single POST has an assigned ID but no verified acceptance response."""
    def __init__(self, message_id):
        super().__init__('Check the gateway message before retrying.')
        self.message_id = message_id


def get_gateway():
    """Keep the existing provider contract and explicit test gateway overrides."""
    if settings.SMS_GATEWAY is not None:
        return settings.SMS_GATEWAY
    if getattr(settings, 'SMS_GATEWAY_BACKEND', '') == 'smsgate_local':
        from .smsgate_gateway import SmsGateLocal
        return SmsGateLocal(settings.SMSGATE_LOCAL_URL, settings.SMSGATE_USERNAME,
                            settings.SMSGATE_PASSWORD, settings.SMSGATE_SIM_NUMBER)
    if getattr(settings, 'SMS_GATEWAY_BACKEND', '') == 'traccar_local':
        from .traccar_gateway import TraccarLocal
        return TraccarLocal(settings.TRACCAR_LOCAL_URL, settings.TRACCAR_LOCAL_TOKEN,
                            settings.TRACCAR_SIM_NUMBER)
    return None


def normalize_mobile(value):
    value=re.sub(r'[\s()-]','',value or '')
    if re.fullmatch(r'09\d{9}',value):return '+63'+value[1:]
    if re.fullmatch(r'639\d{9}',value):return '+'+value
    if re.fullmatch(r'\+639\d{9}',value):return value
    raise ValidationError('Enter one valid Philippine mobile number, such as 09XXXXXXXXX.')


def configuration():
    test=settings.SMS_MODE!='live'
    recipient=''
    try:recipient=normalize_mobile(settings.SMS_TEST_NUMBER)
    except ValidationError:pass
    gateway=get_gateway()
    issues=list(gateway.configuration_errors()) if gateway is not None else ['No SMS gateway is connected.']
    if test and not recipient:issues.append('The authorized test number is not configured.')
    return {'test_mode':test,'test_number':recipient,'issues':issues,'ready':not issues,'automatic':bool(settings.SMS_AUTO_SEND and not issues),
            'gateway_name':getattr(gateway,'name','No gateway selected'),
            'status_tracking':getattr(gateway,'supports_status_tracking',True),
            'attendance_automatic':bool((settings.SMS_AUTO_SEND or getattr(settings,'SMS_ATTENDANCE_AUTO_SEND',False)) and not issues),
            'early_warning_automatic':bool((settings.SMS_AUTO_SEND or getattr(settings,'SMS_EARLY_WARNING_AUTO_SEND',False)) and not issues)}


def route(student,*,demo=False):
    config=configuration()
    if config['test_mode']:
        return config['test_number'],True
    # Demo scenarios must never be delivered to an actual guardian.
    if demo:return '',True
    contact=StudentGuardianContact.objects.filter(student=student,sms_consent=True).first()
    return (normalize_mobile(contact.mobile),False) if contact else ('',False)


def enqueue(*,event_key,kind,student=None,demo=False,prediction=None,attendance=None,body):
    recipient,is_test=route(student,demo=demo)
    if is_test:
        body='EduGuard TEST: '+body.removeprefix('EduGuard: ')
    config=configuration()
    status=SmsNotification.Status.READY if config['ready'] and recipient else SmsNotification.Status.WAITING
    if not config['test_mode'] and not recipient:status=SmsNotification.Status.SKIPPED
    item,created=SmsNotification.objects.get_or_create(event_key=event_key,defaults={
        'kind':kind,'prediction':prediction,'attendance':attendance,'recipient':recipient,'body':body[:480],'is_test':is_test,'status':status})
    automatic=(config['automatic'] or (kind=='ATTENDANCE' and config['attendance_automatic']) or
               (kind=='EARLY_WARNING' and config['early_warning_automatic']))
    if automatic and (created or item.status in {'WAITING','READY'}):
        transaction.on_commit(lambda:dispatch_safely(item.pk))
    return item


def queue_prediction(prediction):
    from .early_warning.notification_rules import notification_issue,notification_body
    issue=notification_issue(prediction)
    if issue=='EARLY_WARNING_EVIDENCE_INVALID':
        raise ValidationError('The saved academic analysis could not be verified; no SMS was queued.')
    if issue:return None
    snapshot=prediction.snapshot;student=snapshot.enrollment.student
    return enqueue(event_key=f'warning:{prediction.pk}',kind='EARLY_WARNING',student=student,
        demo=snapshot.evaluation_context=='DEMO_REPLAY',prediction=prediction,
        body=notification_body(prediction))


def queue_attendance(record,action,recorded_at):
    student=record.student
    local=timezone.localtime(recorded_at)
    if action not in {'time_in','time_out'}:
        raise ValidationError('Choose time-in or time-out for an attendance notification.')
    name=' '.join(f'{student.first_name} {student.last_name}'.split())
    movement='nakapasok na sa paaralan' if action=='time_in' else 'nakalabas na ng paaralan'
    label='Time-in' if action=='time_in' else 'Time-out'
    from .models import EarlyWarningDemoScenario
    demo=EarlyWarningDemoScenario.objects.filter(gradebook__section_id=record.section_id).exists()
    return enqueue(event_key=f'attendance:{record.pk}:{action}:{recorded_at.isoformat()}',kind='ATTENDANCE',student=student,demo=demo,attendance=record,
        body=f'EduGuard: Si {name} ay {movement}. {label}: {local:%b %d, %Y at %I:%M:%S %p} PHT.')


def _verified_receipt(receipt,recipient,provider_id=None):
    if not isinstance(receipt,GatewayReceipt):raise ValueError('Invalid gateway receipt.')
    message_id,status=receipt.message_id,receipt.status
    untracked=(receipt.tracking_available is False and message_id=='' and
               status=='ACCEPTED' and receipt.provider_status=='PhoneAccepted' and not provider_id)
    if not isinstance(receipt.tracking_available,bool):raise ValueError('Invalid gateway tracking flag.')
    if not untracked and (not isinstance(message_id,str) or not message_id.strip() or len(message_id)>100 or any(ord(char)<32 for char in message_id)):
        raise ValueError('Missing or invalid gateway message identifier.')
    if receipt.tracking_available is False and not untracked:raise ValueError('Unverified gateway tracking result.')
    if provider_id and message_id!=str(provider_id):raise ValueError('Different provider message identifier.')
    if normalize_mobile(str(receipt.recipient))!=recipient:raise ValueError('Different SMS recipient.')
    if not isinstance(status,str) or status not in {'ACCEPTED','SENT','FAILED','UNKNOWN'}:raise ValueError('Unknown gateway status.')
    raw=receipt.provider_status or status
    if not isinstance(raw,str) or len(raw)>30 or any(ord(char)<32 for char in raw):raise ValueError('Invalid gateway status text.')
    return message_id,raw,status


def dispatch(pk):
    item=SmsNotification.objects.get(pk=pk);config=configuration()
    if item.status not in {'WAITING','READY'}:return item
    if not config['ready']:
        SmsNotification.objects.filter(pk=pk,status__in=['WAITING','READY']).update(status='WAITING',error_code='SMS_CONFIGURATION_REQUIRED')
        item.refresh_from_db();return item
    body=item.body
    if item.kind=='EARLY_WARNING':
        from .early_warning.notification_rules import notification_issue,notification_body
        issue=notification_issue(item.prediction if item.prediction_id else None)
        if not issue and not config['test_mode'] and item.prediction.snapshot.evaluation_context=='DEMO_REPLAY':
            issue='EARLY_WARNING_TEST_ONLY'
        if issue:
            SmsNotification.objects.filter(pk=pk,status__in=['WAITING','READY']).update(status='SKIPPED',error_code=issue)
            item.refresh_from_db();return item
        # Prepare a current, verified message only for this unsent alert. Never
        # rewrite an accepted/uncertain notification or its historical text.
        body=notification_body(item.prediction)
        if item.is_test:body='EduGuard TEST: '+body.removeprefix('EduGuard: ')
    # An existing test item can only target the currently authorized test number.
    if item.is_test:
        if not config['test_mode'] or not config['test_number']:
            return item
        recipient=config['test_number']
    else:
        if config['test_mode']:return item
        student=item.prediction.snapshot.enrollment.student if item.prediction_id else item.attendance.student if item.attendance_id else None
        recipient,_=route(student)
        if recipient!=item.recipient:
            SmsNotification.objects.filter(pk=pk).update(status='SKIPPED',error_code='RECIPIENT_PERMISSION_CHANGED');item.refresh_from_db();return item
    # Conditional claim prevents duplicate dispatch from concurrent processes.
    claimed=SmsNotification.objects.filter(pk=pk,status__in=['WAITING','READY']).update(status='SENDING',recipient=recipient,body=body,attempts=F('attempts')+1,error_code='')
    if not claimed:item.refresh_from_db();return item
    try:
        receipt=get_gateway().send(recipient,body)
        message_id,provider_status,status=_verified_receipt(receipt,recipient)
    except GatewayRejected:
        SmsNotification.objects.filter(pk=pk).update(status='FAILED',error_code='GATEWAY_REJECTED')
    except GatewayUncertain as exc:
        message_id=''
        try:message_id,_,_=_verified_receipt(GatewayReceipt(exc.message_id,recipient,'UNKNOWN'),recipient)
        except ValueError:pass
        SmsNotification.objects.filter(pk=pk).update(status='UNKNOWN',provider_id=message_id,
            provider_status='Unconfirmed',error_code='VERIFY_PROVIDER_BEFORE_RETRY')
    except (TimeoutError,OSError,ValueError,ValidationError):
        SmsNotification.objects.filter(pk=pk).update(status='UNKNOWN',error_code='VERIFY_PROVIDER_BEFORE_RETRY')
    else:
        SmsNotification.objects.filter(pk=pk).update(status=status,provider_id=message_id,provider_status=provider_status,error_code='')
    item.refresh_from_db();return item


def dispatch_safely(pk):
    import logging
    try:return dispatch(pk)
    except Exception:logging.getLogger(__name__).warning('SMS outbox %s retained; delivery requires review.',pk)


def refresh_delivery(pk):
    item=SmsNotification.objects.get(pk=pk)
    if not item.provider_id or item.status not in {'ACCEPTED','SENT','FAILED','UNKNOWN'} or not configuration()['ready']:return item
    try:
        receipt=get_gateway().status(item.provider_id,item.recipient)
        message_id,provider_status,status=_verified_receipt(receipt,item.recipient,item.provider_id)
    except (GatewayRejected,OSError,ValueError,ValidationError):
        return item
    SmsNotification.objects.filter(pk=pk,provider_id=message_id).update(status=status,provider_status=provider_status,
        error_code='VERIFY_PROVIDER_BEFORE_RETRY' if status=='UNKNOWN' else '')
    item.refresh_from_db();return item
