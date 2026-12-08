"""SMSGate Android Local Server adapter. Never retries an SMS POST.

Only an explicitly configured RFC1918 IPv4 phone is contacted. Basic auth stays
on that trusted LAN connection; redirects and environment proxies are disabled.
See https://docs.sms-gate.app/getting-started/local-server/.
"""
import base64
import ipaddress
import json
from urllib import error, parse, request
from uuid import uuid4


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class SmsGateLocal:
    name = 'Android SMSGate · Local Server'
    timeout = 10
    max_response_bytes = 65536

    def __init__(self, url, username, password, sim_number):
        self.url = str(url or '').strip().rstrip('/')
        self.username = str(username or '')
        self.password = str(password or '')
        self.sim_number = str(sim_number or '').strip()

    def __repr__(self):
        return '<SmsGateLocal credentials=redacted>'

    def configuration_errors(self):
        issues = []
        try:
            parts = parse.urlsplit(self.url)
            address = ipaddress.IPv4Address(parts.hostname or '')
            allowed = any(address in ipaddress.IPv4Network(network) for network in
                          ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
            if (not allowed or parts.scheme not in {'http', 'https'} or
                    parts.username is not None or parts.password is not None or
                    parts.path or parts.query or parts.fragment or
                    any(char.isspace() or ord(char) < 32 for char in self.url) or
                    parts.port == 0):
                raise ValueError
        except ValueError:
            issues.append('Set SMSGATE_LOCAL_URL to the phone\'s local address, such as http://192.168.1.25:8080.')
        if (not self.username.strip() or ':' in self.username or
                any(ord(char) < 32 or ord(char) == 127 for char in self.username)):
            issues.append('Set SMSGATE_USERNAME to the Local Server username in the private .env file.')
        if not self.password or any(ord(char) < 32 or ord(char) == 127 for char in self.password):
            issues.append('Set SMSGATE_PASSWORD in the private .env file.')
        if self.sim_number not in {'1', '2', '3'}:
            issues.append('Set SMSGATE_SIM_NUMBER to the SIM slot with the active text allowance (1, 2 or 3).')
        return issues

    def _request(self, method, path, payload=None):
        from .sms_services import GatewayRejected
        if self.configuration_errors():
            raise ValueError('Complete the SMSGate local configuration first.')
        token = base64.b64encode((self.username + ':' + self.password).encode('utf-8')).decode('ascii')
        headers = {'Authorization': 'Basic ' + token, 'Accept': 'application/json',
                   'Content-Type': 'application/json', 'User-Agent': 'EduGuard-SMSGate/1.0'}
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
        outbound = request.Request(self.url + path, data=data, headers=headers, method=method)
        opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(outbound, timeout=self.timeout) as response:
                if response.status not in {200, 201, 202}:
                    raise ValueError('Unexpected SMSGate response.')
                raw = response.read(self.max_response_bytes + 1)
        except error.HTTPError as exc:
            code = exc.code
            exc.close()
            # These errors explicitly reject the request before enqueueing. A
            # conflict or 5xx may conceal acceptance, so remain indeterminate.
            if code in {400, 401, 403, 404, 405, 413, 415, 422, 429}:
                raise GatewayRejected('SMSGate rejected the request; check the phone configuration.') from None
            raise OSError('SMSGate acceptance could not be verified.') from None
        except error.URLError:
            raise OSError('Cannot reach SMSGate. Check Local Server and the shared Wi-Fi connection.') from None
        if len(raw) > self.max_response_bytes:
            raise ValueError('SMSGate response exceeds the allowed size.')
        try:
            result = json.loads(raw.decode('utf-8'))
        except (UnicodeError, ValueError):
            raise ValueError('Invalid SMSGate response.') from None
        if not isinstance(result, dict):
            raise ValueError('Invalid SMSGate response.')
        return result

    @staticmethod
    def _receipt(result, recipient, message_id):
        from .sms_services import GatewayReceipt, normalize_mobile
        recipients = result.get('recipients')
        if (result.get('id') != message_id or not isinstance(recipients, list) or
                len(recipients) != 1 or not isinstance(recipients[0], dict) or
                not isinstance(recipients[0].get('phoneNumber'), str) or
                normalize_mobile(recipients[0]['phoneNumber']) != recipient or
                result.get('isHashed') or result.get('isEncrypted')):
            raise ValueError('SMSGate message identifier or recipient could not be verified.')
        states = {'Pending': 'ACCEPTED', 'Processed': 'ACCEPTED', 'Cancelling': 'ACCEPTED',
                  'Sent': 'SENT', 'Delivered': 'SENT', 'Failed': 'FAILED', 'Cancelled': 'FAILED'}
        state = recipients[0].get('state')
        if (not isinstance(state, str) or state not in states or
                not isinstance(result.get('state'), str) or result['state'] not in states):
            raise ValueError('Unrecognized SMSGate delivery state.')
        return GatewayReceipt(message_id, recipient, states[state], state)

    def send(self, recipient, body):
        from django.core.exceptions import ValidationError
        from .sms_services import GatewayRejected, GatewayUncertain, normalize_mobile
        recipient = normalize_mobile(recipient)
        if not isinstance(body, str) or not body.strip() or len(body) > 480:
            raise GatewayRejected('Enter a valid SMS message of at most 480 characters.')
        if self.configuration_errors():
            raise GatewayRejected('Complete the SMSGate local configuration first.')
        # A client-generated ID allows GET reconciliation after a lost reply;
        # it never authorizes a second POST for the same outbox entry.
        message_id = uuid4().hex
        payload = {'id': message_id, 'textMessage': {'text': body}, 'phoneNumbers': [recipient],
                   'simNumber': int(self.sim_number), 'withDeliveryReport': True}
        try:
            result = self._request('POST', '/message', payload)
            return self._receipt(result, recipient, message_id)
        except GatewayRejected:
            raise
        except (OSError, ValueError, ValidationError):
            raise GatewayUncertain(message_id) from None

    def status(self, message_id, recipient):
        from .sms_services import normalize_mobile
        recipient = normalize_mobile(recipient)
        if (not isinstance(message_id, str) or not message_id or len(message_id) > 100 or
                any(not (char.isascii() and (char.isalnum() or char in '_-')) for char in message_id)):
            raise ValueError('Invalid SMSGate message identifier.')
        result = self._request('GET', '/message/' + parse.quote(message_id, safe=''))
        return self._receipt(result, recipient, message_id)

    def probe(self):
        """Authenticate and read device health without sending or listing SMS."""
        from .sms_services import GatewayRejected
        result = self._request('GET', '/')
        if result.get('status') != 'ok':
            raise ValueError('SMSGate phone authentication could not be verified.')
        # Device health can report unavailable Internet even though local SMS
        # control works. Authentication and health are separate results.
        try:
            health = self._request('GET', '/health').get('status')
        except (GatewayRejected, OSError, ValueError):
            health = 'unavailable'
        if not isinstance(health, str) or health not in {'pass', 'warn', 'fail'}:
            health = 'unavailable'
        return {'authenticated': True, 'health': health}
