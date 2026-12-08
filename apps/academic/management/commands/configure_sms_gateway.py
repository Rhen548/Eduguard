"""Interactive private Android gateway setup; no network or database changes."""
from datetime import datetime
from getpass import getpass
from io import StringIO
import os
from pathlib import Path
import re
import shutil
import tempfile
from uuid import uuid4

from dotenv import dotenv_values
from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand, CommandError
from apps.academic.smsgate_gateway import SmsGateLocal
from apps.academic.traccar_gateway import TraccarLocal
from apps.academic.sms_services import normalize_mobile


def _updated_environment(text, values):
    """Update only the supplied settings, leaving unrelated lines intact."""
    for key, value in values.items():
        if any(char in value for char in '\r\n') or '${' in value:
            raise ValueError('Use single-line Local Server values without environment-variable placeholders.')
        quoted = "'" + value.replace('\\', '\\\\').replace("'", "\\'") + "'"
        line = key + '=' + quoted
        pattern = r'(?m)^[ \t]*(?:export[ \t]+)?' + re.escape(key) + r'[ \t]*=.*$'
        text, count = re.subn(pattern, lambda match: line, text)
        if not count:
            text += ('' if not text or text.endswith('\n') else '\n') + line + '\n'
    return text


class Command(BaseCommand):
    help = 'Privately configure an Android SMS gateway. Does not send SMS.'

    def add_arguments(self, parser):
        parser.add_argument('--backend', choices=['smsgate_local','traccar_local'], default='smsgate_local')
        parser.add_argument('--url', help='The phone\'s local HTTP endpoint. Never include a credential in this URL.')
        parser.add_argument('--sim', choices=['1','2','3'], help='SIM slot shown on the phone (1-based).')

    def handle(self, *args, **options):
        env_path = Path(settings.BASE_DIR) / '.env'
        if not env_path.is_file():
            raise CommandError('The project .env file must already exist.')
        original = env_path.read_text(encoding='utf-8-sig')
        current = dotenv_values(stream=StringIO(original), interpolate=False)
        try:
            recipient = normalize_mobile(current.get('SMS_TEST_NUMBER', ''))
        except ValidationError:
            raise CommandError('Configure your explicitly authorized SMS_TEST_NUMBER first. This command does not change the recipient.') from None
        traccar = options['backend']=='traccar_local'
        self.stdout.write('On the Android phone: Traccar > Gateway > Local Service > Enable service.' if traccar else
                          'On the Android phone: SMSGate > Home > Local Server > Start Service.')
        self.stdout.write('Enter the Local Service token. Input is hidden; never use the Cloud Service token.' if traccar else
                          'Enter the Local address and credentials shown there. The password is hidden.')
        try:
            url = options.get('url') or input('Local address (include http:// and port): ').strip()
            if traccar:
                token = getpass('Traccar Local Service token (hidden): ').strip()
            else:
                username = input('Local Server username: ').strip()
                password = getpass('Local Server password (hidden): ')
            sim_number = options.get('sim') or input('SIM slot with unli text: ').strip()
        except (EOFError, KeyboardInterrupt):
            raise CommandError('Setup cancelled. Configuration was not changed.') from None
        gateway = TraccarLocal(url, token, sim_number) if traccar else SmsGateLocal(url, username, password, sim_number)
        issues = gateway.configuration_errors()
        if issues:
            raise CommandError(' '.join(issues))
        values = {'SMS_GATEWAY_BACKEND':options['backend'], 'SMS_MODE':'test', 'SMS_AUTO_SEND':'False',
                  'SMS_ATTENDANCE_AUTO_SEND':'False','SMS_EARLY_WARNING_AUTO_SEND':'False'}
        if traccar:
            values.update(TRACCAR_LOCAL_URL=gateway.url, TRACCAR_LOCAL_TOKEN=token, TRACCAR_SIM_NUMBER=sim_number)
        else:
            values.update(SMSGATE_LOCAL_URL=gateway.url, SMSGATE_USERNAME=username,
                          SMSGATE_PASSWORD=password, SMSGATE_SIM_NUMBER=sim_number)
        try:
            updated = _updated_environment(original, values)
        except ValueError as exc:
            raise CommandError(str(exc)) from None
        backup_root = Path(settings.MEDIA_ROOT) / '.maintenance' / ('traccar-integration' if traccar else 'smsgate-integration')
        backup_root.mkdir(parents=True, exist_ok=True)
        backup = backup_root / ('env-before-setup-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '-' + uuid4().hex[:8] + '.backup')
        temporary = None
        try:
            shutil.copy2(env_path, backup)
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=env_path.parent,
                                             prefix='.sms-env-', suffix='.tmp', delete=False) as output:
                temporary = Path(output.name)
                output.write(updated)
            os.replace(temporary, env_path)
        except OSError:
            raise CommandError('Phone settings could not be saved. Keep the existing .env and check file permissions. No SMS was sent.') from None
        finally:
            if temporary is not None and temporary.exists():
                temporary.unlink()
        self.stdout.write(self.style.SUCCESS('Phone settings saved privately. Test recipient: ***' + recipient[-4:] + '. Automatic delivery is Off.'))
        self.stdout.write('Restart Django, then run: .\\.venv\\Scripts\\python.exe -B manage.py check_sms_gateway')
        self.stdout.write('No SMS was sent and no database records were changed.')
