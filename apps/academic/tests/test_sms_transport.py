"""Gateway contract and disconnected-outbox checks; no real SMS or network calls."""
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse
from ..models import SmsNotification
from ..sms_services import (GatewayReceipt, GatewayRejected, _verified_receipt,
                            configuration, dispatch, enqueue, refresh_delivery)


class _GatewayFixture:
    """Test-only gateway: transport methods must be explicitly mocked by each test."""
    def configuration_errors(self):
        return []

    def send(self, recipient, body):
        raise AssertionError('Mock the test gateway send response.')

    def status(self, message_id, recipient):
        raise AssertionError('Mock the test gateway status response.')


gateway_fixture = _GatewayFixture()


class GatewayContractTests(SimpleTestCase):
    @override_settings(EMAIL_BACKEND='django.core.mail.backends.smtp.EmailBackend',
                       EMAIL_HOST='smtp-relay.brevo.com', EMAIL_HOST_USER='private-user',
                       EMAIL_HOST_PASSWORD='private-password')
    def test_email_monitoring_reports_configuration_without_credentials_or_network(self):
        from ..sms_views import email_configuration
        with patch('smtplib.SMTP') as smtp:
            config = email_configuration()
        self.assertEqual(config, {'provider': 'Brevo', 'configured': True, 'brevo': True})
        smtp.assert_not_called()

    @override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
    def test_test_backend_is_not_claimed_as_external_delivery(self):
        from ..sms_views import email_configuration
        self.assertFalse(email_configuration()['configured'])

    def test_status_contract_does_not_claim_handset_delivery(self):
        for status in ['ACCEPTED', 'SENT', 'FAILED', 'UNKNOWN']:
            receipt = GatewayReceipt('message-123', '+639170000001', status)
            self.assertEqual(_verified_receipt(receipt, '+639170000001'), ('message-123', status, status))

    def test_unknown_status_changed_recipient_and_identifier_are_rejected(self):
        for receipt in [GatewayReceipt('123', '+639170000001', 'DELIVERED'),
                        GatewayReceipt('123', '+639170000001', []),
                        GatewayReceipt('123', '+639180000002', 'SENT'),
                        GatewayReceipt('', '+639170000001', 'ACCEPTED'),
                        GatewayReceipt('a'*101, '+639170000001', 'ACCEPTED')]:
            with self.assertRaises(ValueError):
                _verified_receipt(receipt, '+639170000001')
        with self.assertRaises(ValueError):
            _verified_receipt(GatewayReceipt('different', '+639170000001', 'SENT'), '+639170000001', 'original')

    @override_settings(SMS_GATEWAY=None, SMS_AUTO_SEND=True, SMS_TEST_NUMBER='+639170000001')
    def test_missing_gateway_cannot_enable_automatic_delivery(self):
        config = configuration()
        self.assertFalse(config['ready'])
        self.assertFalse(config['automatic'])
        self.assertEqual(config['issues'], ['No SMS gateway is connected.'])


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False, SMS_GATEWAY=None,
                   SMS_MODE='test', SMS_AUTO_SEND=True, SMS_TEST_NUMBER='+639170000001')
class DisconnectedOutboxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.principal = get_user_model().objects.create_user(username='sms_removal_principal', role='ADMIN')
        cls.ict = get_user_model().objects.create_user(username='sms_removal_ict', role='ICT')

    def item(self, **overrides):
        return SmsNotification.objects.create(event_key='removal-test', kind='CONNECTION_TEST',
            recipient='+639170000001', body='Private test message.', is_test=True, **overrides)

    def test_disabled_enqueue_keeps_deduplication_and_does_not_schedule_delivery(self):
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            first = enqueue(event_key='same-event', kind='CONNECTION_TEST', body='Private test message.')
            second = enqueue(event_key='same-event', kind='CONNECTION_TEST', body='Private test message.')
        self.assertEqual(first.pk, second.pk)
        self.assertEqual(first.status, 'WAITING')
        self.assertEqual(first.recipient, '+639170000001')
        self.assertEqual(callbacks, [])

    def test_disconnected_dispatch_and_refresh_preserve_unsent_and_historical_records(self):
        item = self.item(status='WAITING')
        with patch('urllib.request.build_opener') as opener, patch('urllib.request.urlopen') as request:
            result = dispatch(item.pk)
            self.assertEqual(result.status, 'WAITING')
            self.assertEqual(result.attempts, 0)
            self.assertEqual(result.provider_id, '')
            item.status = 'ACCEPTED'; item.provider_id = 'historical-id'; item.provider_status = 'Queued'
            item.save()
            before = SmsNotification.objects.values().get(pk=item.pk)
            refresh_delivery(item.pk)
            self.assertEqual(SmsNotification.objects.values().get(pk=item.pk), before)
            opener.assert_not_called(); request.assert_not_called()

    def test_notifications_show_disconnected_state_and_preserve_role_permissions(self):
        item = self.item(status='WAITING')
        for actor in [self.principal, self.ict]:
            self.client.force_login(actor)
            response = self.client.get(reverse('academic:sms_notifications'))
            if actor == self.principal:
                self.assertContains(response, 'SMS connection')
                self.assertContains(response, 'No SMS gateway is connected.')
            else:
                self.assertNotContains(response, '<h3>SMS connection</h3>')
                self.assertNotContains(response, 'Check phone connection')
                self.assertNotContains(response, 'Send connection test')
                self.assertContains(response, 'notification_monitoring.css')
                self.assertContains(response, 'SMS message history')
            self.assertContains(response, 'disabled aria-disabled="true"')
            if actor == self.ict:
                self.assertNotContains(response, item.body)
            else:
                self.assertContains(response, item.body)
            self.assertContains(response, 'Notification Monitoring')
            self.assertContains(response, 'Gate email history')
            self.assertEqual(response.context['sms_config']['automatic'], False)
        self.assertEqual(SmsNotification.objects.count(), 1)

    def test_direct_send_posts_cannot_create_test_records_or_change_saved_message_without_gateway(self):
        item = self.item(status='WAITING')
        before = SmsNotification.objects.values().get(pk=item.pk)
        for actor in [self.principal, self.ict]:
            self.client.force_login(actor)
            self.assertEqual(self.client.post(reverse('academic:sms_connection_test')).status_code, 302)
            self.assertEqual(self.client.post(reverse('academic:sms_notification_action', args=[item.pk]), {'action': 'send'}).status_code, 302)
        self.assertEqual(SmsNotification.objects.count(), 1)
        self.assertEqual(SmsNotification.objects.values().get(pk=item.pk), before)

    @override_settings(SMS_GATEWAY=gateway_fixture)
    def test_explicit_gateway_rejection_is_failed_and_not_automatically_retried(self):
        item = self.item(status='READY')
        with patch.object(gateway_fixture, 'send', side_effect=GatewayRejected) as send:
            self.assertEqual(dispatch(item.pk).status, 'FAILED')
            dispatch(item.pk)
            self.assertEqual(send.call_count, 1)
