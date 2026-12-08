"""Read-only phone connectivity check; never dispatches the SMS outbox."""
from django.core.management.base import BaseCommand, CommandError
from apps.academic.sms_services import configuration, get_gateway, GatewayRejected


class Command(BaseCommand):
    help = 'Check the configured Android SMS gateway without sending an SMS.'

    def handle(self, *args, **options):
        config = configuration()
        if config['issues']:
            raise CommandError(' '.join(config['issues']))
        gateway = get_gateway()
        if not callable(getattr(gateway, 'probe', None)):
            raise CommandError('This gateway does not support the phone connection check.')
        try:
            result = gateway.probe()
        except (GatewayRejected, OSError, ValueError):
            raise CommandError('Phone connection not verified. Check Local Server, shared Wi-Fi, address and credentials. No SMS was sent.') from None
        style=self.style.SUCCESS if result['health']=='pass' else self.style.WARNING
        self.stdout.write(style('Phone authentication verified. Gateway health: ' + result['health'] + '. No SMS was sent.'))
