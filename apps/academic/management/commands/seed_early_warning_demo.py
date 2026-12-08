from django.core.management.base import BaseCommand,CommandError
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError,PermissionDenied
from apps.academic.early_warning.demo import prepare_demo
from apps.academic.early_warning.automation import run_book


class Command(BaseCommand):
    help='Prepare clearly labeled synthetic school inputs and run the real frozen OULAD model. Never backdates source evidence.'
    def add_arguments(self,parser):
        parser.add_argument('--user',required=True)
        parser.add_argument('--teacher',required=True)
    def handle(self,*args,**options):
        users=get_user_model();actor=users.objects.filter(username=options['user'],is_active=True).first();teacher=users.objects.filter(username=options['teacher'],is_active=True).first()
        if not actor or not teacher:raise CommandError('Use existing active Principal and Teacher usernames.')
        try:book=prepare_demo(actor,teacher);results=run_book(actor,book.pk,replay=True)
        except (ValueError,ValidationError,PermissionDenied) as error:raise CommandError(str(error)) from error
        self.stdout.write(f'DEMO gradebook {book.pk}: {len(results)} real model results saved from simulated submission history.')
        for result in results:self.stdout.write(f'Result {result.pk}: student ID {result.snapshot.enrollment.student_id}; score {result.model_score:.4f}; '+('for review' if result.flagged else 'not flagged'))
        self.stdout.write('Review cases and deduplicated SMS records created for flags. Check provider configuration separately; no delivery is fabricated.')
