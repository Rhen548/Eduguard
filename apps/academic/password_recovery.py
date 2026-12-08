import hashlib
import hmac
import logging
import secrets
import time

from django.conf import settings
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import SetPasswordForm
from django.core.cache import cache
from django.core.mail import send_mail
from django.http import HttpResponseNotAllowed
from django.shortcuts import redirect, render
from django.template.loader import render_to_string
from django.urls import reverse
from django.utils.crypto import salted_hmac
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods


logger = logging.getLogger(__name__)
SESSION_KEY = "eduguard_password_otp"
OTP_SECONDS = 600
VERIFIED_SECONDS = 300
MAX_ATTEMPTS = 5
MAX_EMAIL_SENDS_PER_HOUR = 5
MAX_IP_SENDS_PER_HOUR = 15


def _digest(value):
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _code_hash(nonce, code):
    return salted_hmac("eduguard.email.otp", f"{nonce}:{code}").hexdigest()


def _remove_state(request):
    request.session.pop(SESSION_KEY, None)
    request.session.modified = True


def _state(request):
    state = request.session.get(SESSION_KEY)
    if not isinstance(state, dict):
        return None
    now = int(time.time())
    if now >= state.get("expires", 0):
        _remove_state(request)
        return None
    return state


def _user_from_state(state):
    if not state or not state.get("user_id"):
        return None
    user = get_user_model().objects.filter(pk=state["user_id"], is_active=True).first()
    if not user or not user.has_usable_password():
        return None
    if not hmac.compare_digest(_digest(user.password), state.get("password_hash", "")):
        return None
    return user


def _limited(email, ip):
    email_key = _digest(email)
    ip_key = _digest(ip)
    for key, limit in ((f"eduguard:otp:email:{email_key}", MAX_EMAIL_SENDS_PER_HOUR), (f"eduguard:otp:ip:{ip_key}", MAX_IP_SENDS_PER_HOUR)):
        if cache.get(key, 0) >= limit:
            return True
    if cache.get(f"eduguard:otp:cooldown:{email_key}"):
        return True
    return False


def _track_send(email, ip):
    email_key = _digest(email)
    ip_key = _digest(ip)
    cache.set(f"eduguard:otp:cooldown:{email_key}", 1, 60)
    for key in (f"eduguard:otp:email:{email_key}", f"eduguard:otp:ip:{ip_key}"):
        if cache.add(key, 1, 3600):
            continue
        try:
            cache.incr(key)
        except ValueError:
            cache.add(key, 1, 3600)


@never_cache
@require_http_methods(["GET", "POST"])
def forgot_password(request):
    if request.method == "GET":
        return render(request, "eduguard/forgot_password.html")

    email = request.POST.get("email", "").strip().lower()
    if not email or len(email) > 254 or "@" not in email:
        return render(request, "eduguard/forgot_password.html", {
            "error": "Enter a valid email address.",
            "email": email,
        }, status=400)

    ip = request.META.get("REMOTE_ADDR", "unknown")
    if not _limited(email, ip):
        users = list(get_user_model().objects.filter(email__iexact=email, is_active=True).order_by("pk")[:2])
        if len(users) == 1 and users[0].has_usable_password():
            user = users[0]
            code = f"{secrets.randbelow(1000000):06d}"
            nonce = secrets.token_urlsafe(24)
            message = render_to_string("eduguard/emails/password_otp_email.txt", {
                "code": code,
                "minutes": OTP_SECONDS // 60,
                "school_name": "Julio R. Hernandez Integrated School",
            })
            try:
                sent = send_mail(
                    "EduGuard JRHIS - Password verification code",
                    message,
                    settings.DEFAULT_FROM_EMAIL,
                    [user.email],
                    fail_silently=False,
                )
            except Exception:
                logger.exception("EduGuard recovery email delivery failed")
                sent = 0
            if sent == 1:
                now = int(time.time())
                request.session[SESSION_KEY] = {
                    "user_id": user.pk,
                    "password_hash": _digest(user.password),
                    "nonce": nonce,
                    "code_hash": _code_hash(nonce, code),
                    "attempts": 0,
                    "expires": now + OTP_SECONDS,
                    "verified_at": None,
                }
                request.session.modified = True
                _track_send(email, ip)
    return redirect("academic:password_reset_done")


@never_cache
@require_http_methods(["GET", "POST"])
def verify_password_code(request):
    state = _state(request)
    if request.method == "GET":
        return render(request, "eduguard/password_reset_done.html")

    if not state or not _user_from_state(state):
        _remove_state(request)
        return render(request, "eduguard/password_reset_done.html", {
            "error": "The code is invalid or expired. Request a new verification code."
        }, status=400)

    if state.get("verified_at"):
        return redirect("academic:password_reset_create")

    code = request.POST.get("code", "").strip()
    if not (len(code) == 6 and code.isascii() and code.isdigit()):
        return render(request, "eduguard/password_reset_done.html", {
            "error": "Enter the 6-digit code from your email."
        }, status=400)

    state["attempts"] += 1
    if state["attempts"] > MAX_ATTEMPTS:
        _remove_state(request)
        return redirect("academic:forgot_password")

    if not hmac.compare_digest(_code_hash(state["nonce"], code), state["code_hash"]):
        if state["attempts"] >= MAX_ATTEMPTS:
            _remove_state(request)
            return render(request, "eduguard/password_reset_done.html", {
                "error": "Too many incorrect attempts. Request a new code."
            }, status=429)
        request.session[SESSION_KEY] = state
        request.session.modified = True
        return render(request, "eduguard/password_reset_done.html", {
            "error": "Invalid verification code. Please try again."
        }, status=400)

    state["verified_at"] = int(time.time())
    state.pop("code_hash", None)
    state.pop("nonce", None)
    request.session[SESSION_KEY] = state
    request.session.modified = True
    return redirect("academic:password_reset_create")


@never_cache
@require_http_methods(["GET", "POST"])
def create_new_password(request):
    state = _state(request)
    now = int(time.time())
    if not state or not state.get("verified_at") or now - state["verified_at"] >= VERIFIED_SECONDS:
        _remove_state(request)
        return redirect("academic:forgot_password")
    user = _user_from_state(state)
    if user is None:
        _remove_state(request)
        return redirect("academic:forgot_password")

    form = SetPasswordForm(user, request.POST or None)
    if request.method == "POST" and form.is_valid():
        form.save()
        _remove_state(request)
        request.session.cycle_key()
        return redirect("academic:password_reset_complete")
    return render(request, "eduguard/password_reset_confirm.html", {
        "validlink": True,
        "form": form,
    })


@never_cache
@require_http_methods(["GET"])
def password_reset_complete(request):
    return render(request, "eduguard/password_reset_complete.html")


@never_cache
@require_http_methods(["GET"])
def obsolete_password_reset_link(request, uidb64, token):
    return redirect("academic:forgot_password")
