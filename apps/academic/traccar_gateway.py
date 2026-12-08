"""Traccar's direct Android API: one recipient, one POST, no delivery claims.

The local server returns HTTP 200 with an empty body after handing the request
to Android. It supplies neither a message ID nor delivery callbacks/status API.
Source: traccar/traccar-sms-gateway, GatewayServer.kt and GatewayServiceUtil.kt.
"""
import ipaddress
import json
from urllib import error, parse, request
from uuid import UUID


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TraccarLocal:
    name = 'Traccar · Local Service'
    supports_status_tracking = False
    timeout = 10
    max_response_bytes = 8192

    def __init__(self, url, token, sim_number):
        self.url = str(url or '').strip().rstrip('/')
        self.token = str(token or '').strip()
        self.sim_number = str(sim_number or '').strip()

    def __repr__(self):
        return '<TraccarLocal token=redacted>'

    def configuration_errors(self):
        issues = []
        try:
            parts = parse.urlsplit(self.url)
            address = ipaddress.IPv4Address(parts.hostname or '')
            local = any(address in ipaddress.IPv4Network(network) for network in
                        ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))
            if (not local or parts.scheme not in {'http', 'https'} or
                    parts.username is not None or parts.password is not None or
                    parts.path or parts.query or parts.fragment or parts.port == 0 or
                    any(char.isspace() or ord(char) < 32 for char in self.url)):
                raise ValueError
        except ValueError:
            issues.append('Set TRACCAR_LOCAL_URL to the phone\'s Wi-Fi endpoint, such as http://192.168.1.9:8082.')
        try:
            if len(self.token) != 36 or str(UUID(self.token)) != self.token.lower():
                raise ValueError
        except ValueError:
            issues.append('Set TRACCAR_LOCAL_TOKEN to the token under Local Service, not the Cloud Service token.')
        if self.sim_number not in {'1', '2'}:
            issues.append('Set TRACCAR_SIM_NUMBER to the SIM with the active text allowance (1 or 2).')
        return issues

    def _request(self, method, payload=None):
        """Return bounded raw responses; caller interprets the specific action."""
        if self.configuration_errors():
            raise ValueError('Complete the private Traccar Local Service configuration first.')
        data = json.dumps(payload, ensure_ascii=False).encode('utf-8') if payload is not None else None
        outbound = request.Request(self.url+'/', data=data, method=method,
            headers={'Authorization':self.token, 'Content-Type':'application/json',
                     'Accept':'text/html', 'User-Agent':'EduGuard-Traccar/1.0'})
        opener = request.build_opener(request.ProxyHandler({}), _NoRedirect())
        try:
            with opener.open(outbound, timeout=self.timeout) as response:
                code, raw = response.status, response.read(self.max_response_bytes+1)
        except error.HTTPError as exc:
            code = exc.code
            try:
                raw = exc.read(self.max_response_bytes+1)
            finally:
                exc.close()
        except error.URLError:
            raise OSError('Cannot reach Traccar. Check the Local Service and shared Wi-Fi.') from None
        if len(raw) > self.max_response_bytes:
            raise ValueError('Unexpected Traccar response size.')
        return code, raw.strip()

    def probe(self):
        """Read the API page, then authenticate using an empty, non-send request.

        Official GatewayServer rejects {} with 'Missing phone or message' only
        after checking Authorization. No recipient or message is supplied and
        the send handler is never called. GET alone does not check the token.
        """
        from .sms_services import GatewayRejected
        status, body = self._request('GET')
        if status != 200 or b'Send SMS using following API:' not in body or b'POST /' not in body:
            raise ValueError('The endpoint did not identify itself as the Traccar local API.')
        status, body = self._request('POST', {})
        if status == 500 and body == b'Missing phone or message':
            return {'authenticated':True, 'health':'pass'}
        if status in {401,403}:
            raise GatewayRejected('Check the token under Traccar Local Service.')
        raise ValueError('Traccar phone authentication could not be verified.')

    def send(self, recipient, body):
        from .sms_services import GatewayReceipt, GatewayRejected, GatewayUncertain, normalize_mobile
        recipient = normalize_mobile(recipient)
        if self.configuration_errors():
            raise GatewayRejected('Complete the private Traccar configuration first.')
        if not isinstance(body, str) or not body.strip() or len(body) > 480:
            raise GatewayRejected('Enter a valid SMS of at most 480 characters.')
        # Phone UI uses SIM 1/2; Android subscription slot indexes are 0/1.
        payload = {'to':recipient, 'message':body, 'slot':int(self.sim_number)-1}
        try:
            status, result = self._request('POST', payload)
        except (OSError, ValueError):
            raise GatewayUncertain('') from None
        if status == 200 and not result:
            return GatewayReceipt('', recipient, 'ACCEPTED', 'PhoneAccepted', tracking_available=False)
        if status in {400,401,403,404,405,413,415,422,429}:
            raise GatewayRejected('Traccar rejected the request. Check the local token and phone permissions.')
        # A 5xx, redirect or unexpected response is not proof that nothing sent.
        # Traccar has no request ID/status route, so verify on the actual phone.
        raise GatewayUncertain('')

    def status(self, message_id, recipient):
        from .sms_services import GatewayRejected
        raise GatewayRejected('Traccar Local Service has no message-status endpoint. Confirm receipt on the receiving phone.')
