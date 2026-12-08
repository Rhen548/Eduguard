"""Android Local Server transport and outbox workflows. No real SMS is sent."""
from io import BytesIO, StringIO
import json
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import Request, ProxyHandler

from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ..models import SmsNotification
from ..smsgate_gateway import SmsGateLocal, _NoRedirect
from ..sms_services import (GatewayRejected, GatewayUncertain, configuration,
                            dispatch, enqueue, get_gateway, refresh_delivery)

PHONE = '+639170000001'
LOCAL_SETTINGS = dict(SMS_GATEWAY=None, SMS_GATEWAY_BACKEND='smsgate_local',
    SMSGATE_LOCAL_URL='http://192.168.1.25:8080', SMSGATE_USERNAME='test-user',
    SMSGATE_PASSWORD='test-private-password', SMSGATE_SIM_NUMBER='2',
    SMS_MODE='test', SMS_TEST_NUMBER=PHONE, SMS_AUTO_SEND=False)


def gateway(**overrides):
    values=dict(url='http://192.168.1.25:8080', username='test-user',
                password='test-private-password', sim_number='2')
    values.update(overrides)
    return SmsGateLocal(**values)


def response(message_id, state='Pending', recipient=PHONE):
    return {'id': message_id, 'state': state, 'isHashed': False, 'isEncrypted': False,
            'recipients': [{'phoneNumber': recipient, 'state': state}]}


class AndroidLocalTransportTests(SimpleTestCase):
    def test_only_explicit_lan_ipv4_origins_are_accepted(self):
        for url in ['http://192.168.1.25:8080', 'http://10.0.0.5:8080', 'https://172.16.0.2:8443/']:
            with self.subTest(url=url):
                self.assertEqual(SmsGateLocal(url, 'u', 'p', '1').configuration_errors(), [])
        for url in ['', 'https://example.com', 'http://8.8.8.8:8080', 'http://127.0.0.1:8080',
                    'http://169.254.169.254', 'http://0.0.0.0', 'file:///etc/passwd',
                    'http://user:password@192.168.1.25:8080', 'http://192.168.1.25:8080/message',
                    'http://192.168.1.25:8080?next=https://example.com', 'http://192.168.1.25/#fragment',
                    'http://192.168.1.25:99999', 'http://192.168.1.25:0', 'http://[::1]:8080']:
            with self.subTest(url=url):
                self.assertTrue(SmsGateLocal(url, 'u', 'p', '1').configuration_errors())

    def test_invalid_authentication_and_unspecified_sim_prevent_network_calls(self):
        for username, password, sim in [('', 'p', '1'), ('u:p', 'p', '1'), ('u\n', 'p', '1'),
                                         ('u', '', '1'), ('u', 'p\r', '1'), ('u', 'p', ''), ('u', 'p', '0')]:
            service = SmsGateLocal('http://192.168.1.25:8080', username, password, sim)
            with self.subTest(username=username, sim=sim), patch('urllib.request.build_opener') as opener:
                with self.assertRaises(GatewayRejected):
                    service.send(PHONE, 'Connection test')
                opener.assert_not_called()
                self.assertNotIn('test-private-password', repr(service))

    def test_single_recipient_sim_selection_auth_and_delivery_report_match_local_api(self):
        service = gateway()
        transport = Mock()
        sent = []
        def serve(req, timeout):
            sent.append(req)
            self.assertEqual(timeout, 10)
            payload = json.loads(req.data)
            result = Mock(status=202)
            result.read.return_value = json.dumps(response(payload['id'])).encode()
            result.__enter__ = Mock(return_value=result)
            result.__exit__ = Mock(return_value=False)
            return result
        transport.open.side_effect = serve
        with patch('urllib.request.build_opener', return_value=transport) as build:
            receipt = service.send(PHONE, 'EduGuard connection test')
        self.assertEqual(len(sent), 1)
        req = sent[0]
        self.assertEqual(req.full_url, 'http://192.168.1.25:8080/message')
        self.assertEqual(req.get_method(), 'POST')
        self.assertTrue(req.get_header('Authorization').startswith('Basic '))
        self.assertNotIn('test-private-password', req.full_url)
        payload = json.loads(req.data)
        self.assertEqual(payload['phoneNumbers'], [PHONE])
        self.assertEqual(payload['simNumber'], 2)
        self.assertTrue(payload['withDeliveryReport'])
        self.assertEqual(payload['textMessage'], {'text': 'EduGuard connection test'})
        self.assertEqual(receipt.message_id, payload['id'])
        self.assertEqual((receipt.status, receipt.provider_status), ('ACCEPTED', 'Pending'))
        handlers = build.call_args.args
        self.assertTrue(any(isinstance(handler, ProxyHandler) and handler.proxies == {} for handler in handlers))
        self.assertTrue(any(isinstance(handler, _NoRedirect) for handler in handlers))

    def test_unsafe_recipient_and_invalid_body_are_rejected_before_transport(self):
        with patch('urllib.request.build_opener') as opener:
            for recipient in ['09170000001,09180000002', '+12025550123']:
                with self.assertRaises(ValidationError):
                    gateway().send(recipient, 'Test')
            for body in ['', ' ', 'x'*481, None]:
                with self.assertRaises(GatewayRejected):
                    gateway().send(PHONE, body)
            opener.assert_not_called()

    def test_http_rejection_is_sanitized_and_never_retried(self):
        for status in [400, 401, 403, 404, 405, 413, 415, 422, 429]:
            failure = HTTPError('http://phone', status, 'private-provider-error', {}, BytesIO(b'private-response'))
            with self.subTest(status=status), patch('urllib.request.build_opener') as build:
                build.return_value.open.side_effect = failure
                with self.assertRaises(GatewayRejected) as caught:
                    gateway().send(PHONE, 'Test')
                self.assertNotIn('private', str(caught.exception))
                self.assertEqual(build.return_value.open.call_count, 1)

    def test_timeouts_server_errors_conflicts_and_bad_json_keep_an_id_for_get_only_reconciliation(self):
        for failure in [TimeoutError(), URLError('private-network-detail'),
                        HTTPError('http://phone', 500, 'private-error', {}, BytesIO()),
                        HTTPError('http://phone', 409, 'duplicate', {}, BytesIO())]:
            with self.subTest(failure=type(failure).__name__), patch('urllib.request.build_opener') as build:
                build.return_value.open.side_effect = failure
                with self.assertRaises(GatewayUncertain) as caught:
                    gateway().send(PHONE, 'Test')
                request_id = json.loads(build.return_value.open.call_args.args[0].data)['id']
                self.assertEqual(caught.exception.message_id, request_id)
                self.assertEqual(build.return_value.open.call_count, 1)
                self.assertNotIn('private', str(caught.exception))
        for raw in [b'not json', b'[]', b'{"id": "wrong"}', b'x'*65537]:
            with self.subTest(raw_length=len(raw)), patch('urllib.request.build_opener') as build:
                result = build.return_value.open.return_value.__enter__.return_value
                result.status = 202; result.read.return_value = raw
                with self.assertRaises(GatewayUncertain):
                    gateway().send(PHONE, 'Test')
                self.assertEqual(build.return_value.open.call_count, 1)

    def test_redirects_are_not_followed_with_credentials(self):
        req = Request('http://192.168.1.25:8080/message', headers={'Authorization': 'Basic private'})
        self.assertIsNone(_NoRedirect().redirect_request(req, None, 302, '', {}, 'https://example.com'))
        failure = HTTPError(req.full_url, 302, 'redirect', {'Location': 'https://example.com'}, BytesIO())
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect = failure
            with self.assertRaises(GatewayUncertain):gateway().send(PHONE, 'Test')
            self.assertEqual(build.return_value.open.call_count, 1)

    def test_verified_recipient_states_are_distinct_from_network_acceptance(self):
        for state, expected in [('Pending','ACCEPTED'), ('Processed','ACCEPTED'), ('Cancelling','ACCEPTED'),
                                 ('Sent','SENT'), ('Delivered','SENT'), ('Failed','FAILED'), ('Cancelled','FAILED')]:
            with self.subTest(state=state):
                receipt = SmsGateLocal._receipt(response('id', state), PHONE, 'id')
                self.assertEqual((receipt.status, receipt.provider_status), (expected, state))
        for result in [response('other'), response('id', recipient='+639180000002'),
                       response('id', 'Unexpected'), {'id': 'id', 'recipients': []},
                       {**response('id'), 'isHashed': True},
                       {**response('id'), 'recipients': response('id')['recipients']*2}]:
            with self.assertRaises(ValueError):SmsGateLocal._receipt(result, PHONE, 'id')

    def test_status_is_get_only_and_identifier_cannot_change_paths(self):
        service = gateway()
        with patch.object(service, '_request', return_value=response('known-id', 'Delivered')) as send:
            receipt = service.status('known-id', PHONE)
            self.assertEqual(receipt.provider_status, 'Delivered')
            send.assert_called_once_with('GET', '/message/known-id')
        with patch.object(service, '_request') as send:
            for value in ['', '../message', 'id?next=other', 'id\n', 'x'*101]:
                with self.assertRaises(ValueError):service.status(value, PHONE)
            send.assert_not_called()

    def test_phone_probe_authenticates_and_reads_health_without_sending(self):
        service = gateway()
        with patch.object(service, '_request', side_effect=[{'status':'ok'}, {'status':'warn'}]) as transport:
            self.assertEqual(service.probe(), {'authenticated':True, 'health':'warn'})
            self.assertEqual([call.args for call in transport.call_args_list], [('GET','/'), ('GET','/health')])

    def test_health_warning_does_not_misreport_authenticated_phone_as_disconnected(self):
        service = gateway()
        for health in [OSError('Offline health check'), GatewayRejected('Health endpoint unavailable'), {'status':[]}]:
            with self.subTest(health=type(health).__name__), patch.object(service, '_request', side_effect=[{'status':'ok'}, health]):
                self.assertEqual(service.probe(), {'authenticated':True, 'health':'unavailable'})

    @override_settings(**LOCAL_SETTINGS)
    def test_factory_and_config_use_private_settings_without_exposing_credentials(self):
        self.assertIsInstance(get_gateway(), SmsGateLocal)
        config = configuration()
        self.assertTrue(config['ready'])
        self.assertFalse(config['automatic'])
        self.assertNotIn('test-private-password', str(config))
        with override_settings(SMSGATE_PASSWORD=''):
            self.assertFalse(configuration()['ready'])


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False, **LOCAL_SETTINGS)
class AndroidOutboxWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.principal = get_user_model().objects.create_user(username='android_principal', role='ADMIN')
        cls.ict = get_user_model().objects.create_user(username='android_ict', role='ICT')
        cls.teacher = get_user_model().objects.create_user(username='android_teacher', role='TEACHER')
        cls.guidance = get_user_model().objects.create_user(username='android_guidance', role='GUIDANCE')

    def queue(self, event='android-event'):
        return enqueue(event_key=event, kind='CONNECTION_TEST', body='EduGuard: Connection test.')

    def test_saved_message_is_sent_once_and_delivered_state_is_read_without_resending(self):
        item = self.queue()
        def accept(self, method, path, payload=None):
            return response(payload['id'])
        with patch.object(SmsGateLocal, '_request', autospec=True, side_effect=accept) as transport:
            sent = dispatch(item.pk)
            self.assertEqual(sent.status, 'ACCEPTED')
            dispatch(item.pk)
            self.assertEqual(transport.call_count, 1)
        with patch.object(SmsGateLocal, '_request', return_value=response(sent.provider_id, 'Delivered')) as transport:
            delivered = refresh_delivery(item.pk)
            self.assertEqual((delivered.status, delivered.provider_status, delivered.attempts), ('SENT','Delivered',1))
            transport.assert_called_once_with('GET', '/message/'+sent.provider_id)
        self.assertEqual(self.queue().pk, item.pk)

    def test_uncertain_post_stores_client_id_and_can_be_reconciled_without_a_second_post(self):
        item = self.queue()
        with patch.object(SmsGateLocal, '_request', side_effect=TimeoutError) as transport:
            uncertain = dispatch(item.pk)
            self.assertEqual(uncertain.status, 'UNKNOWN')
            self.assertEqual(uncertain.error_code, 'VERIFY_PROVIDER_BEFORE_RETRY')
            self.assertTrue(uncertain.provider_id)
            dispatch(item.pk)
            self.assertEqual(transport.call_count, 1)
        with patch.object(SmsGateLocal, '_request', return_value=response(uncertain.provider_id, 'Sent')) as transport:
            verified = refresh_delivery(item.pk)
            self.assertEqual((verified.status, verified.error_code, verified.attempts), ('SENT','',1))
            self.assertEqual(transport.call_args.args[0], 'GET')

    def test_automatic_off_does_not_drain_waiting_messages_in_background_worker(self):
        item = self.queue()
        with self.captureOnCommitCallbacks(execute=True) as callbacks:
            self.queue('second-event')
        self.assertEqual(callbacks, [])
        with patch('apps.academic.management.commands.run_early_warning_worker.accessible_books') as books, \
                patch('apps.academic.management.commands.run_early_warning_worker.dispatch_safely') as send:
            books.return_value.filter.return_value = []
            call_command('run_early_warning_worker', user=self.principal.username, stdout=StringIO())
            send.assert_not_called()
        item.refresh_from_db()
        self.assertEqual((item.status, item.attempts), ('READY',0))

    @override_settings(SMS_AUTO_SEND=True)
    def test_worker_respects_automatic_on_and_polls_sent_messages_until_delivery_report(self):
        ready = self.queue()
        sent = SmsNotification.objects.create(event_key='already-sent', kind='CONNECTION_TEST',
            recipient=PHONE, body='Test', status='SENT', provider_id='known-id', provider_status='Sent')
        with patch('apps.academic.management.commands.run_early_warning_worker.accessible_books') as books, \
                patch('apps.academic.management.commands.run_early_warning_worker.dispatch_safely') as send, \
                patch('apps.academic.management.commands.run_early_warning_worker.refresh_delivery') as poll:
            books.return_value.filter.return_value = []
            call_command('run_early_warning_worker', user=self.principal.username, stdout=StringIO())
            send.assert_called_once_with(ready.pk)
            poll.assert_called_once_with(sent.pk)

    def test_connection_check_is_role_restricted_csrf_protected_and_does_not_change_outbox(self):
        item = self.queue()
        before = SmsNotification.objects.values().get(pk=item.pk)
        for user in [self.principal, self.ict]:
            self.client.force_login(user)
            with patch.object(SmsGateLocal, 'probe', return_value={'authenticated':True,'health':'pass'}) as probe:
                result = self.client.post(reverse('academic:sms_phone_connection'), follow=True)
                self.assertContains(result, 'Phone authentication verified.')
                probe.assert_called_once()
        self.assertEqual(before, SmsNotification.objects.values().get(pk=item.pk))
        for user in [self.teacher, self.guidance]:
            self.client.force_login(user)
            with patch.object(SmsGateLocal, 'probe') as probe:
                self.assertEqual(self.client.post(reverse('academic:sms_phone_connection')).status_code, 403)
                probe.assert_not_called()
        self.client.force_login(self.principal)
        self.assertEqual(self.client.get(reverse('academic:sms_phone_connection')).status_code, 405)
        from django.test import Client
        secure = Client(enforce_csrf_checks=True)
        secure.force_login(self.principal)
        self.assertEqual(secure.post(reverse('academic:sms_phone_connection')).status_code, 403)

    def test_one_connection_test_targets_only_authorized_number_and_does_not_drain_other_messages(self):
        waiting = self.queue()
        self.client.force_login(self.ict)
        def accept(self, method, path, payload=None):
            self_test.assertEqual(payload['phoneNumbers'], [PHONE])
            return response(payload['id'])
        self_test = self
        with patch.object(SmsGateLocal, '_request', autospec=True, side_effect=accept) as transport:
            result = self.client.post(reverse('academic:sms_connection_test'), follow=True)
            self.assertContains(result, 'Accepted by provider')
            self.assertEqual(transport.call_count, 1)
        waiting.refresh_from_db()
        self.assertEqual(waiting.attempts, 0)
        self.assertEqual(SmsNotification.objects.count(), 2)

    def test_configured_phone_password_is_never_rendered_and_delivery_receipt_is_labeled(self):
        item = self.queue()
        item.status='SENT'; item.provider_id='known'; item.provider_status='Delivered'; item.save()
        self.client.force_login(self.principal)
        result = self.client.get(reverse('academic:sms_notifications'))
        self.assertContains(result, 'Delivery report received')
        self.assertContains(result, 'Check phone connection')
        self.assertContains(result, '***0001')
        self.assertNotContains(result, 'test-private-password')
        self.assertNotContains(result, PHONE)
        item.status='WAITING'; item.provider_id=''; item.provider_status=''; item.error_code='SMS_CONFIGURATION_REQUIRED'; item.save()
        before=SmsNotification.objects.values().get(pk=item.pk)
        result=self.client.get(reverse('academic:sms_notifications'))
        self.assertContains(result, 'Ready to send')
        self.assertNotContains(result, 'SMS_CONFIGURATION_REQUIRED')
        self.assertEqual(before, SmsNotification.objects.values().get(pk=item.pk))

    def test_cli_phone_check_is_read_only_and_failures_do_not_leak_transport_secrets(self):
        item = self.queue()
        before = SmsNotification.objects.values().get(pk=item.pk)
        output = StringIO()
        with patch.object(SmsGateLocal, 'probe', return_value={'authenticated':True,'health':'pass'}):
            call_command('check_sms_gateway', stdout=output)
        self.assertIn('No SMS was sent.', output.getvalue())
        with patch.object(SmsGateLocal, 'probe', side_effect=OSError('private secret')):
            with self.assertRaises(CommandError) as caught:call_command('check_sms_gateway', stdout=StringIO())
        self.assertNotIn('private secret', str(caught.exception))
        self.assertEqual(before, SmsNotification.objects.values().get(pk=item.pk))
