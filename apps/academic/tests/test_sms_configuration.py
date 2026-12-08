"""Private interactive setup and preservation of unrelated project settings."""
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dotenv import dotenv_values
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, override_settings

from ..management.commands.configure_sms_gateway import _updated_environment

COMMAND = 'apps.academic.management.commands.configure_sms_gateway.'
ORIGINAL = "# Existing configuration\nDB_PASSWORD='private-database-value'\nSMS_TEST_NUMBER='+639170000001'\nSMS_AUTO_SEND=True\nEMAIL_HOST='smtp.example.com'\n"


class PrivatePhoneSetupTests(SimpleTestCase):
    def test_environment_update_preserves_unrelated_lines_and_round_trips_quotes(self):
        values = {'SMSGATE_PASSWORD': "private\\value'with\"quotes", 'SMS_AUTO_SEND':'False'}
        updated = _updated_environment(ORIGINAL, values)
        parsed = dotenv_values(stream=StringIO(updated), interpolate=False)
        self.assertEqual(parsed['SMSGATE_PASSWORD'], values['SMSGATE_PASSWORD'])
        self.assertEqual(parsed['SMS_AUTO_SEND'], 'False')
        self.assertIn("DB_PASSWORD='private-database-value'\n", updated)
        self.assertIn("EMAIL_HOST='smtp.example.com'\n", updated)
        self.assertIn('# Existing configuration\n', updated)
        for value in ['password\nNEW_SETTING=bad', '${DB_PASSWORD}']:
            with self.assertRaises(ValueError):_updated_environment(ORIGINAL, {'SMSGATE_PASSWORD':value})

    def test_setup_saves_private_values_and_backup_without_changing_test_recipient_or_database_config(self):
        with TemporaryDirectory(prefix='eduguard-sms-config-') as directory:
            root = Path(directory)
            env = root/'.env'; env.write_text(ORIGINAL, encoding='utf-8')
            output = StringIO()
            with override_settings(BASE_DIR=root, MEDIA_ROOT=root/'private_media'), \
                    patch('builtins.input', side_effect=['http://192.168.1.25:8080','phone-user','2']), \
                    patch(COMMAND+'getpass', return_value='private-phone-password'), \
                    patch('urllib.request.build_opener') as network:
                call_command('configure_sms_gateway', stdout=output)
                network.assert_not_called()
            saved = dotenv_values(env, interpolate=False)
            self.assertEqual(saved['SMS_TEST_NUMBER'], '+639170000001')
            self.assertEqual(saved['DB_PASSWORD'], 'private-database-value')
            self.assertEqual(saved['SMSGATE_PASSWORD'], 'private-phone-password')
            self.assertEqual(saved['SMS_MODE'], 'test')
            self.assertEqual(saved['SMS_AUTO_SEND'], 'False')
            self.assertEqual(saved['SMSGATE_SIM_NUMBER'], '2')
            self.assertNotIn('private-phone-password', output.getvalue())
            backups = list((root/'private_media'/'.maintenance'/'smsgate-integration').glob('env-before-setup-*.backup'))
            self.assertEqual(len(backups), 1)
            self.assertEqual(backups[0].read_text(encoding='utf-8'), ORIGINAL)

    def test_invalid_phone_and_cancelled_input_leave_existing_environment_untouched(self):
        with TemporaryDirectory(prefix='eduguard-sms-config-') as directory:
            root = Path(directory)
            env = root/'.env'; env.write_text(ORIGINAL, encoding='utf-8')
            for answers in [['https://example.com','user','2'], ['http://192.168.1.25:8080','user','0']]:
                with override_settings(BASE_DIR=root, MEDIA_ROOT=root/'private_media'), \
                        patch('builtins.input', side_effect=answers), patch(COMMAND+'getpass',return_value='secret'):
                    with self.assertRaises(CommandError):call_command('configure_sms_gateway', stdout=StringIO())
                self.assertEqual(env.read_text(encoding='utf-8'), ORIGINAL)
            with override_settings(BASE_DIR=root, MEDIA_ROOT=root/'private_media'), patch('builtins.input', side_effect=EOFError):
                with self.assertRaises(CommandError):call_command('configure_sms_gateway', stdout=StringIO())
            self.assertEqual(env.read_text(encoding='utf-8'), ORIGINAL)
            self.assertFalse((root/'private_media').exists())

    def test_setup_never_chooses_a_new_test_recipient_when_none_was_authorized(self):
        with TemporaryDirectory(prefix='eduguard-sms-config-') as directory:
            root = Path(directory)
            env = root/'.env'; env.write_text('SMS_TEST_NUMBER=\n', encoding='utf-8')
            with override_settings(BASE_DIR=root, MEDIA_ROOT=root/'private_media'), patch('builtins.input') as prompt:
                with self.assertRaises(CommandError):call_command('configure_sms_gateway', stdout=StringIO())
                prompt.assert_not_called()
            self.assertEqual(env.read_text(encoding='utf-8'), 'SMS_TEST_NUMBER=\n')
