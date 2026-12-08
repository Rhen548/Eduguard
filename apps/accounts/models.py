
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.utils import timezone


class User(AbstractUser):
    class Role(models.TextChoices):
        ADMIN = "ADMIN", "Principal / Super Admin"
        ICT = "ICT", "ICT Coordinator / System Admin"
        TEACHER = "TEACHER", "Teacher"
        GUIDANCE = "GUIDANCE", "Guidance Staff"

    role = models.CharField(
        max_length=20,
        choices=Role.choices,
        default=Role.TEACHER,
    )

    def __str__(self):
        return self.get_full_name() or self.username


class AccountUnlockChallenge(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="unlock_challenges")
    ip_address = models.GenericIPAddressField()
    token_hash = models.CharField(max_length=64)
    code_hash = models.CharField(max_length=64)
    account_fingerprint = models.CharField(max_length=64)
    requested_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "ip_address"], name="unique_user_ip_unlock_challenge")]


class AccountUnlockThrottle(models.Model):
    key = models.CharField(max_length=80, primary_key=True)
    window_started_at = models.DateTimeField(default=timezone.now)
    requests = models.PositiveSmallIntegerField(default=0)
    last_attempt_at = models.DateTimeField(null=True, blank=True)
