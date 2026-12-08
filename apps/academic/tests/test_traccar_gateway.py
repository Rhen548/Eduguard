"""Direct Traccar API integration; all SMS transport is mocked."""
from io import BytesIO, StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request

from dotenv import dotenv_values
from django.contrib.auth import get_user_model
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from ..models import SmsNotification
from ..sms_services import (GatewayReceipt, GatewayRejected, GatewayUncertain,
                            _verified_receipt, configuration, dispatch, enqueue,
                            get_gateway, refresh_delivery)
from ..traccar_gateway import TraccarLocal, _NoRedirect

NUMBER = '+639170000001'
TOKEN = 'b9f6ee42-392a-4d80-804d-90bd0ef119e7'
API_PAGE = b'<html><p>Send SMS using following API:</p><pre>POST /</pre></html>'
LOCAL = dict(SMS_GATEWAY=None, SMS_GATEWAY_BACKEND='traccar_local',
             TRACCAR_LOCAL_URL='http://192.168.1.9:8082', TRACCAR_LOCAL_TOKEN=TOKEN,
             TRACCAR_SIM_NUMBER='1', SMS_MODE='test', SMS_TEST_NUMBER=NUMBER, SMS_AUTO_SEND=False)


def gateway(url='http://192.168.1.9:8082', token=TOKEN, sim='1'):
    return TraccarLocal(url, token, sim)


def http_response(status=200, body=b''):
    result = Mock(status=status)
    result.read.return_value = body
    result.__enter__ = Mock(return_value=result)
    result.__exit__ = Mock(return_value=False)
    return result


class TraccarTransportTests(SimpleTestCase):
    def test_only_a_private_local_origin_local_service_token_and_valid_sim_can_be_configured(self):
        self.assertEqual(gateway().configuration_errors(), [])
        self.assertEqual(gateway(url='https://10.0.0.5:8082/', sim='2').configuration_errors(), [])
        for url in ['http://7.162.79.223:8082','http://127.0.0.1:8082','http://169.254.169.254',
                    'http://example.com','file:///private','http://user:password@192.168.1.9:8082',
                    'http://192.168.1.9:8082/other','http://192.168.1.9:8082/?token=private',
                    'http://192.168.1.9:0','http://192.168.1.9:99999']:
            with self.subTest(url=url):self.assertTrue(gateway(url=url).configuration_errors())
        for token in ['', 'CloudService:long-fcm-token', TOKEN+'\nInjected: header', 'not-a-local-token']:
            with self.subTest(token_type=len(token)):
                self.assertTrue(gateway(token=token).configuration_errors())
        self.assertTrue(gateway(sim='3').configuration_errors())
        self.assertNotIn(TOKEN, repr(gateway()))

    def test_http_send_uses_bare_authorization_token_and_zero_based_sim_one(self):
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value = http_response()
            receipt = gateway().send('09170000001', 'EduGuard connection test')
            req = build.return_value.open.call_args.args[0]
            self.assertEqual(req.full_url, 'http://192.168.1.9:8082/')
            self.assertEqual(req.get_method(), 'POST')
            self.assertEqual(req.get_header('Authorization'), TOKEN)
            self.assertEqual(json.loads(req.data), {'to':NUMBER,'message':'EduGuard connection test','slot':0})
            self.assertEqual(build.return_value.open.call_count, 1)
            self.assertTrue(any(isinstance(handler,ProxyHandler) and handler.proxies=={} for handler in build.call_args.args))
            self.assertTrue(any(isinstance(handler,_NoRedirect) for handler in build.call_args.args))
        self.assertEqual((receipt.message_id,receipt.status,receipt.provider_status,receipt.tracking_available),
                         ('','ACCEPTED','PhoneAccepted',False))
        self.assertEqual(_verified_receipt(receipt,NUMBER), ('','PhoneAccepted','ACCEPTED'))

    def test_sim_two_is_explicitly_slot_one_and_single_recipient_only(self):
        service=gateway(sim='2')
        with patch.object(service,'_request',return_value=(200,b'')) as send:
            service.send(NUMBER,'Test')
            self.assertEqual(send.call_args.args[1]['slot'],1)
        with patch('urllib.request.build_opener') as send:
            with self.assertRaises(ValidationError):gateway().send('09170000001,09180000002','Test')
            for body in ['', ' ', 'x'*481, None]:
                with self.assertRaises(GatewayRejected):gateway().send(NUMBER,body)
            with self.assertRaises(GatewayRejected):gateway(token='cloud-token').send(NUMBER,'Test')
            send.assert_not_called()

    def test_untracked_receipt_cannot_claim_sent_or_invent_a_provider_identifier(self):
        for receipt in [GatewayReceipt('',NUMBER,'SENT','PhoneAccepted',False),
                        GatewayReceipt('made-up-id',NUMBER,'ACCEPTED','PhoneAccepted',False),
                        GatewayReceipt('',NUMBER,'ACCEPTED','Sent',False),
                        GatewayReceipt('',NUMBER,'ACCEPTED','PhoneAccepted'),
                        GatewayReceipt('',NUMBER,'ACCEPTED','PhoneAccepted',0)]:
            with self.assertRaises(ValueError):_verified_receipt(receipt,NUMBER)

    def test_probe_checks_api_identity_and_authentication_without_a_recipient_or_message(self):
        service=gateway()
        rejection=HTTPError(service.url+'/',500,'Expected validation response',{},BytesIO(b'Missing phone or message'))
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.side_effect=[http_response(body=API_PAGE),rejection]
            self.assertEqual(service.probe(),{'authenticated':True,'health':'pass'})
            requests=[call.args[0] for call in build.return_value.open.call_args_list]
            self.assertEqual([req.get_method() for req in requests],['GET','POST'])
            self.assertEqual(json.loads(requests[1].data),{})
            self.assertEqual(requests[1].get_header('Authorization'),TOKEN)

    def test_probe_does_not_treat_public_get_page_as_proof_of_valid_credentials(self):
        service=gateway()
        with patch.object(service,'_request',side_effect=[(200,API_PAGE),(401,b'')]):
            with self.assertRaises(GatewayRejected):service.probe()
        for result in [(200,b''),(500,b'Other internal error'),(302,b'Login')]:
            with self.subTest(result=result[0]),patch.object(service,'_request',side_effect=[(200,API_PAGE),result]):
                with self.assertRaises(ValueError):service.probe()
        with patch.object(service,'_request',return_value=(200,b'Unrelated server')) as call:
            with self.assertRaises(ValueError):service.probe()
            self.assertEqual(call.call_count,1)

    def test_explicit_rejections_fail_but_timeouts_server_errors_and_unknown_responses_require_phone_verification(self):
        for status in [400,401,403,404,405,413,415,422,429]:
            service=gateway()
            with self.subTest(status=status),patch.object(service,'_request',return_value=(status,b'')) as send:
                with self.assertRaises(GatewayRejected):service.send(NUMBER,'Test')
                self.assertEqual(send.call_count,1)
        for status,body in [(500,b'private Android detail'),(302,b'redirect'),(200,b'Unexpected response'),(202,b'')]:
            service=gateway()
            with self.subTest(status=status),patch.object(service,'_request',return_value=(status,body)) as send:
                with self.assertRaises(GatewayUncertain) as caught:service.send(NUMBER,'Test')
                self.assertEqual(caught.exception.message_id,'')
                self.assertNotIn('private',str(caught.exception))
                self.assertEqual(send.call_count,1)
        for failure in [TimeoutError(),URLError('private network detail'),ValueError('private detail')]:
            with patch.object(TraccarLocal,'_request',side_effect=failure):
                with self.assertRaises(GatewayUncertain):gateway().send(NUMBER,'Test')

    def test_redirects_and_oversized_responses_are_not_accepted(self):
        self.assertIsNone(_NoRedirect().redirect_request(Request('http://192.168.1.9:8082/'),None,302,'',{},'https://example.com'))
        with patch('urllib.request.build_opener') as build:
            build.return_value.open.return_value=http_response(body=b'x'*8193)
            with self.assertRaises(GatewayUncertain):gateway().send(NUMBER,'Test')

    def test_unsupported_status_check_never_sends_or_queries_a_fictional_endpoint(self):
        with patch('urllib.request.build_opener') as network:
            with self.assertRaises(GatewayRejected):gateway().status('anything',NUMBER)
            network.assert_not_called()

    @override_settings(**LOCAL)
    def test_factory_reports_phone_acceptance_capability_without_exposing_token(self):
        self.assertIsInstance(get_gateway(),TraccarLocal)
        config=configuration()
        self.assertTrue(config['ready']);self.assertFalse(config['status_tracking']);self.assertFalse(config['automatic'])
        self.assertNotIn(TOKEN,str(config))


@override_settings(AXES_ENABLED=False, SECURE_SSL_REDIRECT=False, **LOCAL)
class TraccarOutboxTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.principal=get_user_model().objects.create_user(username='traccar_principal',role='ADMIN')
        cls.ict=get_user_model().objects.create_user(username='traccar_ict',role='ICT')

    def queue(self):
        return enqueue(event_key='traccar-event',kind='CONNECTION_TEST',body='EduGuard: SMS test.')

    def test_accepted_request_is_saved_once_with_no_fake_id_and_no_delivery_poll(self):
        item=self.queue()
        with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as send:
            result=dispatch(item.pk)
            self.assertEqual((result.status,result.provider_status,result.provider_id,result.attempts),('ACCEPTED','PhoneAccepted','',1))
            dispatch(item.pk);refresh_delivery(item.pk)
            self.assertEqual(send.call_count,1)
        self.assertEqual(self.queue().pk,item.pk)

    def test_timeout_retains_unknown_and_never_automatically_retries(self):
        item=self.queue()
        with patch.object(TraccarLocal,'_request',side_effect=TimeoutError) as send:
            result=dispatch(item.pk)
            dispatch(item.pk);refresh_delivery(item.pk)
            self.assertEqual(send.call_count,1)
        self.assertEqual((result.status,result.provider_id,result.attempts),('UNKNOWN','',1))

    def test_connection_test_dispatches_only_new_personal_message_and_renders_honest_status(self):
        waiting=self.queue()
        for actor in [self.principal,self.ict]:
            self.client.force_login(actor)
            with patch.object(TraccarLocal,'_request',return_value=(200,b'')) as send:
                result=self.client.post(reverse('academic:sms_connection_test'),follow=True)
                self.assertContains(result,'Accepted by phone')
                self.assertContains(result,'Confirm on receiving phone')
                self.assertNotContains(result,TOKEN)
                self.assertEqual(send.call_count,1)
                self.assertEqual(send.call_args.args[1]['to'],NUMBER)
                self.assertEqual(send.call_args.args[1]['slot'],0)
                self.assertTrue(send.call_args.args[1]['message'].startswith('EduGuard TEST: SMS connection test.'))
                self.assertLessEqual(len(send.call_args.args[1]['message']),160)
        waiting.refresh_from_db();self.assertEqual(waiting.attempts,0)

    def test_authenticated_probe_does_not_change_outbox_and_shared_ui_works_for_both_admin_roles(self):
        item=self.queue();before=SmsNotification.objects.values().get(pk=item.pk)
        for actor in [self.principal,self.ict]:
            self.client.force_login(actor)
            with patch.object(TraccarLocal,'_request',side_effect=[(200,API_PAGE),(500,b'Missing phone or message')]) as call:
                result=self.client.post(reverse('academic:sms_phone_connection'),follow=True)
                self.assertContains(result,'Phone authentication verified.')
                self.assertEqual(call.call_args.args,('POST',{}))
        self.assertEqual(before,SmsNotification.objects.values().get(pk=item.pk))


class TraccarPrivateSetupTests(SimpleTestCase):
    def test_local_setup_asks_only_hidden_token_when_url_and_sim_were_provided(self):
        original="DB_PASSWORD='keep-this-private'\nSMS_TEST_NUMBER='+639170000001'\nSMS_AUTO_SEND=True\n"
        with TemporaryDirectory(prefix='eduguard-traccar-') as directory:
            root=Path(directory);env=root/'.env';env.write_text(original,encoding='utf-8')
            output=StringIO()
            with override_settings(BASE_DIR=root,MEDIA_ROOT=root/'private_media'),patch('builtins.input') as visible,\
                    patch('apps.academic.management.commands.configure_sms_gateway.getpass',return_value=TOKEN),\
                    patch('urllib.request.build_opener') as network:
                call_command('configure_sms_gateway',backend='traccar_local',url='http://192.168.1.9:8082',sim='1',stdout=output)
                visible.assert_not_called();network.assert_not_called()
            values=dotenv_values(env,interpolate=False)
            self.assertEqual(values['TRACCAR_LOCAL_TOKEN'],TOKEN)
            self.assertEqual(values['TRACCAR_SIM_NUMBER'],'1')
            self.assertEqual(values['SMS_GATEWAY_BACKEND'],'traccar_local')
            self.assertEqual(values['SMS_AUTO_SEND'],'False')
            self.assertEqual(values['SMS_MODE'],'test')
            self.assertEqual(values['DB_PASSWORD'],'keep-this-private')
            self.assertEqual(values['SMS_TEST_NUMBER'],'+639170000001')
            self.assertNotIn(TOKEN,output.getvalue())
            backups=list((root/'private_media'/'.maintenance'/'traccar-integration').glob('env-before-setup-*.backup'))
            self.assertEqual(len(backups),1);self.assertEqual(backups[0].read_text(encoding='utf-8'),original)

    def test_cloud_token_or_invalid_slot_does_not_replace_working_environment(self):
        with TemporaryDirectory(prefix='eduguard-traccar-') as directory:
            root=Path(directory);env=root/'.env';original="SMS_TEST_NUMBER='+639170000001'\n"
            env.write_text(original,encoding='utf-8')
            for token,sim in [('CloudService:firebase-token','1'),(TOKEN,'3')]:
                with override_settings(BASE_DIR=root,MEDIA_ROOT=root/'private_media'),\
                        patch('apps.academic.management.commands.configure_sms_gateway.getpass',return_value=token):
                    with self.assertRaises(CommandError):
                        call_command('configure_sms_gateway',backend='traccar_local',url='http://192.168.1.9:8082',sim=sim,stdout=StringIO())
                self.assertEqual(env.read_text(encoding='utf-8'),original)
