"""Email-proven, session-bound recovery of a single username/IP login lockout."""
import hashlib
import hmac
import ipaddress
import json
import logging
import secrets
from datetime import timedelta

from axes.helpers import get_client_ip_address, get_failure_limit
from axes.models import AccessAttempt
from axes.utils import reset as reset_attempts
from django import forms
from django.conf import settings
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Sum
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods, require_safe

from apps.accounts.models import AccountUnlockChallenge, AccountUnlockThrottle


logger = logging.getLogger(__name__)
SESSION_KEY = "eduguard_unlock_otp"
SUCCESS_KEY = "eduguard_unlock_complete"
OTP_SECONDS = 300
RESEND_SECONDS = 60
MAX_ATTEMPTS = 5
MAX_ACCOUNT_SENDS_PER_HOUR = 5
MAX_IP_REQUESTS_PER_HOUR = 15
INVALID_CODE_MESSAGE = "The code is invalid or expired. Check the latest unlock email or request a new code."
TOO_MANY_MESSAGE = "Too many incorrect codes. Request a new unlock code after the resend cooldown."


class UnlockRequestForm(forms.Form):
    username = forms.CharField(max_length=150, widget=forms.TextInput(attrs={"class": "recovery-input", "autocomplete": "username", "placeholder": "e.g. admin or ict_coordinator", "autofocus": True}))
    email = forms.EmailField(max_length=254, label="Registered email", widget=forms.EmailInput(attrs={"class": "recovery-input", "autocomplete": "email", "placeholder": "Your account's registered email"}))


class UnlockCodeForm(forms.Form):
    code = forms.CharField(min_length=6, max_length=6, label="Unlock verification code", widget=forms.TextInput(attrs={
        "class": "recovery-input recovery-otp-input", "inputmode": "numeric", "pattern": "[0-9]{6}",
        "autocomplete": "one-time-code", "placeholder": "6-digit code", "autofocus": True,
    }))

    def clean_code(self):
        code = self.cleaned_data["code"]
        if not code.isascii() or not code.isdigit():
            raise forms.ValidationError("Enter the six digits from your unlock email.")
        return code


def _digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _code_hash(token, code):
    return salted_hmac("eduguard.account.unlock.code", token + ":" + code, algorithm="sha256").hexdigest()


def _fingerprint(user):
    value = json.dumps([user.pk, user.username, user.email.casefold(), user.password,
                        user.role, user.is_active, user.is_superuser], separators=(",", ":"))
    return salted_hmac("eduguard.account.unlock.identity", value, algorithm="sha256").hexdigest()


def _client_ip(request):
    try:
        return str(ipaddress.ip_address(get_client_ip_address(request)))
    except (ValueError, TypeError):
        return None


def _consume_limit(key, limit, *, cooldown=0):
    now = timezone.now()
    with transaction.atomic():
        bucket, _ = AccountUnlockThrottle.objects.select_for_update().get_or_create(key=key)
        if now - bucket.window_started_at >= timedelta(hours=1):
            bucket.window_started_at = now
            bucket.requests = 0
        if bucket.requests >= limit or (bucket.last_attempt_at and now < bucket.last_attempt_at + timedelta(seconds=cooldown)):
            return False
        bucket.requests += 1
        bucket.last_attempt_at = now
        bucket.save(update_fields=["window_started_at", "requests", "last_attempt_at"])
        return True


def _locked(request, user, ip):
    attempts = AccessAttempt.objects.filter(username__iexact=user.username, ip_address=ip)
    if getattr(settings, "AXES_USE_ATTEMPT_EXPIRATION", False):
        attempts = attempts.filter(expiration__expires_at__gt=timezone.now())
    failures = attempts.aggregate(total=Sum("failures_since_start"))["total"] or 0
    return failures >= get_failure_limit(request, {"username": user.username})


def _request_code(request, username, email):
    ip = _client_ip(request)
    request_key = _digest(json.dumps([username.casefold(), email.casefold(), ip]))
    previous = request.session.get(SESSION_KEY, {})
    # A premature resend must not discard the code already sent to this browser.
    state = previous if isinstance(previous, dict) and previous.get("request_key") == request_key else {
        "request_key": request_key, "username": username, "email": email, "fake_attempts": 0,
        "resend_at": int(timezone.now().timestamp()) + RESEND_SECONDS,
    }
    issued = None
    if ip and _consume_limit("ip:" + _digest(ip), MAX_IP_REQUESTS_PER_HOUR):
        with transaction.atomic():
            user = get_user_model().objects.select_for_update().filter(username__iexact=username, email__iexact=email, is_active=True).first()
            eligible = user and user.has_usable_password() and (user.is_superuser or user.role in {"ADMIN", "ICT", "TEACHER", "GUIDANCE"})
            if eligible and not get_user_model().objects.filter(email__iexact=email).exclude(pk=user.pk).exists() and _locked(request, user, ip):
                if _consume_limit("account:" + str(user.pk), MAX_ACCOUNT_SENDS_PER_HOUR, cooldown=RESEND_SECONDS):
                    code = f"{secrets.randbelow(1000000):06d}"
                    token = secrets.token_urlsafe(32)
                    now = timezone.now()
                    challenge, _ = AccountUnlockChallenge.objects.select_for_update().update_or_create(user=user, ip_address=ip, defaults={
                        "token_hash": _digest(token), "code_hash": _code_hash(token, code), "account_fingerprint": _fingerprint(user),
                        "requested_at": now, "expires_at": now + timedelta(seconds=OTP_SECONDS), "attempts": 0, "consumed_at": None,
                    })
                    issued = (challenge.pk, token, code, user.email)
    if issued:
        challenge_id, token, code, recipient = issued
        try:
            sent = send_mail("EduGuard JRHIS - Account unlock verification code",
                             render_to_string("eduguard/emails/account_unlock_code.txt", {"code": code, "minutes": OTP_SECONDS // 60}),
                             settings.DEFAULT_FROM_EMAIL, [recipient], fail_silently=False)
        except Exception:
            logger.warning("Account unlock email delivery failed.")
            sent = 0
        if sent == 1:
            state = {"id": challenge_id, "token": token, "request_key": request_key, "username": username, "email": email,
                     "fake_attempts": 0, "resend_at": int(timezone.now().timestamp()) + RESEND_SECONDS}
        else:
            AccountUnlockChallenge.objects.filter(pk=challenge_id, token_hash=_digest(token)).update(consumed_at=timezone.now())
    request.session[SESSION_KEY] = state
    request.session.pop(SUCCESS_KEY, None)


@never_cache
@sensitive_post_parameters("email")
@require_http_methods(["GET", "POST"])
def unlock_request(request):
    form = UnlockRequestForm(request.POST if request.method == "POST" else None)
    if request.method == "POST":
        if form.is_valid():
            _request_code(request, form.cleaned_data["username"], form.cleaned_data["email"].lower())
            return redirect("academic:unlock_verify")
        return render(request, "eduguard/account_unlock_request.html", {"form": form}, status=400)
    return render(request, "eduguard/account_unlock_request.html", {"form": form})


def _verification_page(request, form=None, error=None, status=200):
    state = request.session.get(SESSION_KEY, {})
    state = state if isinstance(state, dict) else {}
    return render(request, "eduguard/account_unlock_verify.html", {
        "form": form if form is not None else UnlockCodeForm(), "error": error,
        "resend_username": state.get("username", ""), "resend_email": state.get("email", ""),
        "resend_seconds": max(0, state.get("resend_at", 0) - int(timezone.now().timestamp())),
    }, status=status)


def _invalid_state(request, form):
    state = request.session.get(SESSION_KEY, {})
    if not isinstance(state, dict):
        state = {}
    state["fake_attempts"] = min(MAX_ATTEMPTS, state.get("fake_attempts", 0) + 1)
    request.session[SESSION_KEY] = state
    status = 429 if state["fake_attempts"] >= MAX_ATTEMPTS else 400
    return _verification_page(request, form, TOO_MANY_MESSAGE if status == 429 else INVALID_CODE_MESSAGE, status)


@never_cache
@sensitive_post_parameters("code")
@require_http_methods(["GET", "POST"])
def unlock_verify(request):
    state = request.session.get(SESSION_KEY)
    if request.method == "GET":
        return _verification_page(request) if isinstance(state, dict) else redirect("academic:unlock_request")
    form = UnlockCodeForm(request.POST)
    if not isinstance(state, dict) or not isinstance(state.get("id"), int) or not isinstance(state.get("token"), str):
        return _invalid_state(request, form)
    user_id = AccountUnlockChallenge.objects.filter(pk=state["id"]).values_list("user_id", flat=True).first()
    if not user_id:
        return _invalid_state(request, form)
    # Requests and verification lock the user before the challenge to serialize resends.
    with transaction.atomic():
        user = get_user_model().objects.select_for_update().filter(pk=user_id).first()
        challenge = AccountUnlockChallenge.objects.select_for_update().filter(pk=state["id"], user_id=user_id).first()
        if not user or not challenge or challenge.consumed_at or challenge.expires_at <= timezone.now():
            return _invalid_state(request, form)
        current_ip = _client_ip(request)
        if (not hmac.compare_digest(challenge.token_hash, _digest(state["token"])) or not current_ip
                or ipaddress.ip_address(challenge.ip_address) != ipaddress.ip_address(current_ip)):
            return _invalid_state(request, form)
        if not user.is_active or not user.has_usable_password() or not hmac.compare_digest(challenge.account_fingerprint, _fingerprint(user)):
            challenge.consumed_at = timezone.now()
            challenge.save(update_fields=["consumed_at"])
            return _invalid_state(request, form)
        if challenge.attempts >= MAX_ATTEMPTS:
            return _verification_page(request, form, TOO_MANY_MESSAGE, 429)
        challenge.attempts += 1
        if not form.is_valid() or not hmac.compare_digest(challenge.code_hash, _code_hash(state["token"], form.cleaned_data["code"])):
            challenge.save(update_fields=["attempts"])
            status = 429 if challenge.attempts >= MAX_ATTEMPTS else 400
            return _verification_page(request, form, TOO_MANY_MESSAGE if status == 429 else INVALID_CODE_MESSAGE, status)
        names = list(AccessAttempt.objects.filter(username__iexact=user.username, ip_address=challenge.ip_address).values_list("username", flat=True).distinct())
        for username in names:
            reset_attempts(username=username, ip=challenge.ip_address, ip_or_username=False)
        challenge.consumed_at = timezone.now()
        challenge.code_hash = ""
        challenge.save(update_fields=["attempts", "consumed_at", "code_hash"])
        LogEntry.objects.create(user=user, content_type=ContentType.objects.get_for_model(user), object_id=str(user.pk),
                                object_repr=str(user)[:200], action_flag=CHANGE,
                                change_message=f"Verified email OTP self-unlock for {user.username} at {challenge.ip_address}. Normal password sign-in is still required.")
    request.session.pop(SESSION_KEY, None)
    request.session[SUCCESS_KEY] = True
    request.session.cycle_key()
    return redirect("academic:unlock_complete")


@never_cache
@require_safe
def unlock_complete(request):
    if not request.session.get(SUCCESS_KEY):
        return redirect("academic:unlock_request")
    return render(request, "eduguard/account_unlock_complete.html")
