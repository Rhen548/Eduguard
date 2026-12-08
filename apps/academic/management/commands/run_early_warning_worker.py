import time
from django.core.management.base import BaseCommand,CommandError
from django.contrib.auth import get_user_model
from django.db import close_old_connections
from apps.academic.early_warning.services import accessible_books
from apps.academic.early_warning.automation import run_book
from apps.academic.early_warning.features import build_readiness
from apps.academic.models import SmsNotification
from apps.academic.sms_services import dispatch_safely,refresh_delivery,configuration


class Command(BaseCommand):
    help='Process eligible real school records and the SMS outbox once, or continuously with --watch. Demo replays are never auto-created.'
    def add_arguments(self,parser):
        parser.add_argument('--user',required=True)
        parser.add_argument('--watch',action='store_true')
    def handle(self,*args,**options):
        user=get_user_model().objects.filter(username=options['user'],is_active=True).first()
        if not user:raise CommandError('Choose an existing active Principal account.')
        from apps.academic.views import user_role
        if user_role(user)!='admin':raise CommandError('Principal access is required for the background processor.')
        while True:
            close_old_connections();user.refresh_from_db()
            if not user.is_active or user_role(user)!='admin':raise CommandError('Processor account authorization changed.')
            processed=0;failed=0
            for book in accessible_books(user).filter(early_warning_demo__isnull=True):
                try:
                    if build_readiness(book)['ready_count']:processed+=len(run_book(user,book.pk))
                except Exception:failed+=1
            sms_config=configuration()
            pending=SmsNotification.objects.filter(status__in=['WAITING','READY'],is_test=sms_config['test_mode'])
            if not sms_config['automatic']:
                kinds=[]
                if sms_config['attendance_automatic']:kinds.append('ATTENDANCE')
                if sms_config['early_warning_automatic']:kinds.append('EARLY_WARNING')
                pending=pending.filter(kind__in=kinds)
            for pk in pending.values_list('pk',flat=True)[:20]:dispatch_safely(pk)
            if sms_config['ready']:
                for pk in SmsNotification.objects.filter(status__in=['ACCEPTED','SENT','UNKNOWN']).exclude(provider_id='').exclude(provider_status='Delivered').values_list('pk',flat=True)[:5]:refresh_delivery(pk)
            self.stdout.write(f'Input checks complete; {processed} eligible result(s), {failed} processing error(s). SMS statuses retained in Notifications.')
            if not options['watch']:break
            try:time.sleep(30)
            except KeyboardInterrupt:return
