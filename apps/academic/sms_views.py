from uuid import uuid4
from django.conf import settings
from django.contrib import messages
from django.shortcuts import get_object_or_404,redirect
from django.views.decorators.http import require_safe,require_POST,require_http_methods
from .views import authorized_page,_page
from .grade_views import styled
from .models import SmsNotification,Student,StudentGuardianContact,GateEmail,GateEmailBudget
from .sms_services import configuration,enqueue,dispatch_safely,refresh_delivery,get_gateway,GatewayRejected
from .intervention_forms import GuardianForm


def email_configuration():
    """Configuration only: never probe SMTP or expose credentials on a GET."""
    smtp = settings.EMAIL_BACKEND == 'django.core.mail.backends.smtp.EmailBackend'
    brevo = smtp and str(settings.EMAIL_HOST).lower().endswith('.brevo.com')
    configured = smtp and bool(settings.EMAIL_HOST and settings.EMAIL_HOST_USER and settings.EMAIL_HOST_PASSWORD)
    return {'provider': 'Brevo' if brevo else 'SMTP' if smtp else 'Local email backend',
            'configured': configured, 'brevo': brevo}


@authorized_page('administration')
@require_safe
def notifications(request):
    config=configuration();number=config.pop('test_number');config['masked_test_number']='***'+number[-4:] if number else 'Not set'
    from django.utils import timezone
    budget = GateEmailBudget.objects.filter(day=timezone.localdate()).first()
    return _page(request,'sms_notifications','sms_notifications','Notification Monitoring','Monitor email configuration and SMS delivery records.',
        email_config=email_configuration(),gate_emails=GateEmail.objects.all()[:100],
        gate_email_reserved=budget.reserved if budget else 0,gate_email_limit=settings.GATE_EMAIL_DAILY_LIMIT,
        sms_config=config,notifications=SmsNotification.objects.all()[:100],students=Student.objects.select_related('guardian_contact')[:200])


@authorized_page('administration')
@require_POST
def connection_test(request):
    from django.conf import settings
    if settings.SMS_MODE!='test':messages.error(request,'Connection testing uses test mode and the explicitly authorized test number only.');return redirect('academic:sms_notifications')
    if not configuration()['ready']:
        messages.error(request,'Connect an SMS gateway before sending a test message.')
        return redirect('academic:sms_notifications')
    item=enqueue(event_key='connection:'+uuid4().hex,kind='CONNECTION_TEST',body='EduGuard: SMS connection test. Please confirm receipt on your phone.')
    dispatch_safely(item.pk)
    item.refresh_from_db()
    result='Accepted by phone' if item.provider_status=='PhoneAccepted' else item.get_status_display()
    messages.info(request,'SMS record saved: '+result+'. Confirm receipt on the receiving phone.')
    return redirect('academic:sms_notifications')


@authorized_page('administration')
@require_POST
def phone_connection(request):
    if not configuration()['ready']:
        messages.error(request,'Complete the phone configuration before checking the connection.')
        return redirect('academic:sms_notifications')
    gateway=get_gateway()
    if not callable(getattr(gateway,'probe',None)):
        messages.error(request,'The selected gateway does not support a phone connection check.')
        return redirect('academic:sms_notifications')
    try:
        result=gateway.probe()
    except (GatewayRejected,OSError,ValueError):
        messages.error(request,'Phone connection not verified. Check Local Server, shared Wi-Fi, address and credentials. No SMS was sent.')
    else:
        notify=messages.success if result['health']=='pass' else messages.warning
        notify(request,'Phone authentication verified. Gateway health: '+result['health']+'. No SMS was sent.')
    return redirect('academic:sms_notifications')


@authorized_page('administration')
@require_POST
def notification_action(request,pk):
    item=get_object_or_404(SmsNotification,pk=pk)
    if not configuration()['ready']:
        messages.error(request,'Connect an SMS gateway before sending messages or checking delivery.')
        return redirect('academic:sms_notifications')
    if request.POST.get('action')=='refresh':refresh_delivery(item.pk)
    elif request.POST.get('action')=='send':dispatch_safely(item.pk)
    else:messages.error(request,'Choose a valid SMS action.')
    if request.POST.get('action') in {'refresh','send'}:
        item.refresh_from_db()
        result='Delivery report received' if item.provider_status=='Delivered' else 'Accepted by phone' if item.provider_status=='PhoneAccepted' else item.get_status_display()
        messages.info(request,'SMS #'+str(item.pk)+': '+result+'.')
    return redirect('academic:sms_notifications')


@authorized_page('principal_administration')
@require_http_methods(['GET','POST'])
def guardian_contact(request,student_pk):
    student=get_object_or_404(Student,pk=student_pk)
    instance=StudentGuardianContact.objects.filter(student=student).first()
    form=GuardianForm(request.POST or None,instance=instance)
    if request.method=='POST' and form.is_valid():
        contact=form.save(commit=False);contact.student=student;contact.updated_by=request.user;contact.save()
        messages.success(request,'Guardian contact and SMS permission saved. Test mode continues to route only to the authorized test number.')
        return redirect('academic:sms_notifications')
    return _page(request,'guardian_contact','sms_notifications','Guardian SMS Contact','Record the authorized parent / guardian contact.',student=student,form=styled(form))
