"""Audit input readiness, optionally begin truthful source journaling, and check the frozen package."""
import json
from pathlib import Path
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand,CommandError
from django.core.exceptions import PermissionDenied
from django.conf import settings
from django.core.serializers.json import DjangoJSONEncoder
from apps.academic.early_warning.contract import load_contract
from apps.academic.early_warning.sources import capture_baseline
from apps.academic.early_warning.services import accessible_books,preparation_report,export_report


class Command(BaseCommand):
    help=__doc__
    def add_arguments(self,parser):
        parser.add_argument('--user',help='Existing Principal/assigned Teacher username for scoped audits and baseline attribution.')
        parser.add_argument('--book',type=int,help='Audit one authorized gradebook.')
        parser.add_argument('--capture-baseline',action='store_true',help='Capture present source state only. Never creates past knowledge or predictions.')
        parser.add_argument('--check-model',action='store_true',help='Score the trusted public example in the isolated environment; no student record is scored or saved.')
        parser.add_argument('--json',action='store_true',help='Print machine-readable readiness output.')
    def handle(self,*args,**options):
        try:contract=load_contract()
        except (ValueError,OSError) as error:raise CommandError(str(error)) from error
        package_check=None
        if options['check_model']:
            from apps.academic.early_warning.worker import score_features
            example=json.loads((Path(settings.BASE_DIR)/'ml_training/final_model/example_input.json').read_text(encoding='utf-8'))
            try:output=score_features(example['features'])
            except ValueError as error:raise CommandError(str(error)) from error
            package_check={'status':'verified','model_version':output['model_version'],'school_record_scored':False}
            if not options['json']:
                self.stdout.write('Frozen package/runtime check passed using its public example. No school record was scored or saved.')
                self.stdout.write('Model: '+output['model_version'])
        if not options['user']:
            if options['capture_baseline'] or options['book'] or not options['check_model']:raise CommandError('Provide --user for the scoped school-data audit.')
            if options['json']:self.stdout.write(json.dumps({'package_check':package_check,'live_integration_enabled':False}))
            return
        user=get_user_model().objects.filter(username=options['user'],is_active=True).first()
        if not user:raise CommandError('Choose an existing active academic account.')
        try:books=accessible_books(user)
        except PermissionDenied as error:raise CommandError('This account does not have preparation access.') from error
        if options['book']:books=books.filter(pk=options['book'])
        if not books.exists():raise CommandError('No authorized gradebooks match this request.')
        results=[]
        for book in books.order_by('pk'):
            if options['capture_baseline']:capture_baseline(book.pk,actor=user)
            report=preparation_report(user,book.pk);results.append(export_report(report))
        if options['json']:self.stdout.write(json.dumps({'package_check':package_check,'gradebooks':results} if package_check else results,cls=DjangoJSONEncoder,indent=2))
        else:
            for report in results:
                self.stdout.write(f"Gradebook {report['gradebook_id']}: {report['status']}; {report['ready_count']} student input(s) ready; cutoff {report['cutoff_date'] or 'not configured'}")
                for message in report['messages']:self.stdout.write('  '+message)
                for row in report['students']:self.stdout.write(f"  Student {row['student_id']}: {row['status']}")
            self.stdout.write('Preparation audit only. '+('Live model integration is enabled; this command did not score a school record.' if settings.EARLY_WARNING_INTEGRATION_ENABLED else 'Live model integration remains disabled.'))
