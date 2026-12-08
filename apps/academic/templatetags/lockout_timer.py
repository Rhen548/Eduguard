import math

from axes.models import AccessAttempt
from django import template
from django.conf import settings
from django.utils import timezone


register = template.Library()


@register.simple_tag
def lockout_remaining_seconds(request, username):
    ip_address = getattr(request, "axes_ip_address", None)
    if not username or not ip_address:
        return None

    attempts = AccessAttempt.objects.filter(
        username=username,
        ip_address=ip_address,
    )

    if getattr(settings, "AXES_USE_ATTEMPT_EXPIRATION", False):
        expiry = (
            attempts.filter(expiration__expires_at__gt=timezone.now())
            .order_by("-expiration__expires_at")
            .values_list("expiration__expires_at", flat=True)
            .first()
        )
    else:
        last_attempt = attempts.order_by("-attempt_time").first()
        expiry = (
            last_attempt.attempt_time + settings.AXES_COOLOFF_TIME
            if last_attempt and settings.AXES_COOLOFF_TIME
            else None
        )

    if expiry is None:
        return None

    return max(0, math.ceil((expiry - timezone.now()).total_seconds()))
