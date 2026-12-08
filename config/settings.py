
import os
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DEBUG = os.getenv("DJANGO_DEBUG", "False").lower() == "true"

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv("DJANGO_ALLOWED_HOSTS", "127.0.0.1,localhost").split(",")
    if host.strip()
]

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "axes",
    "apps.accounts.apps.AccountsConfig",
    "apps.academic.apps.AcademicConfig",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
    "axes.middleware.AxesMiddleware",
]

AUTHENTICATION_BACKENDS = [
    "axes.backends.AxesStandaloneBackend",
    "django.contrib.auth.backends.ModelBackend",
]

AXES_FAILURE_LIMIT = 5
AXES_COOLOFF_TIME = timedelta(minutes=5)
AXES_USE_ATTEMPT_EXPIRATION = True
AXES_RESET_COOL_OFF_ON_FAILURE_DURING_LOCKOUT = False
AXES_LOCKOUT_PARAMETERS = [["username", "ip_address"]]
AXES_HTTP_RESPONSE_CODE = 429
AXES_ENABLE_RETRY_AFTER_HEADER = True
AXES_LOCKOUT_TEMPLATE = "eduguard/account_locked.html"

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.mysql",
        "NAME": os.environ["DB_NAME"],
        "USER": os.environ["DB_USER"],
        "PASSWORD": os.environ["DB_PASSWORD"],
        "HOST": os.getenv("DB_HOST", "localhost"),
        "PORT": os.getenv("DB_PORT", "3306"),
        "OPTIONS": {
            "charset": "utf8mb4",
            "init_command": "SET default_storage_engine=INNODB",
            "sql_mode": "STRICT_TRANS_TABLES",
        },
    }
}

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 12},
    },
    {
        "NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"
    },
    {
        "NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"
    },
]

LANGUAGE_CODE = "en-us"
TIME_ZONE = "Asia/Manila"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
# Uploaded materials are served only through the authorized download view.
MEDIA_ROOT = BASE_DIR / "private_media"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

# Research model integration. Every school input still passes cutoff/evidence checks.
EARLY_WARNING_INTEGRATION_ENABLED = True
# Optional Android Local Server gateway; credentials stay in the private .env.
SMS_GATEWAY = None
SMS_GATEWAY_BACKEND = os.getenv('SMS_GATEWAY_BACKEND', '')
SMSGATE_LOCAL_URL = os.getenv('SMSGATE_LOCAL_URL', '')
SMSGATE_USERNAME = os.getenv('SMSGATE_USERNAME', '')
SMSGATE_PASSWORD = os.getenv('SMSGATE_PASSWORD', '')
SMSGATE_SIM_NUMBER = os.getenv('SMSGATE_SIM_NUMBER', '')
TRACCAR_LOCAL_URL = os.getenv('TRACCAR_LOCAL_URL', '')
TRACCAR_LOCAL_TOKEN = os.getenv('TRACCAR_LOCAL_TOKEN', '')
TRACCAR_SIM_NUMBER = os.getenv('TRACCAR_SIM_NUMBER', '')
SMS_TEST_NUMBER = os.getenv('SMS_TEST_NUMBER','')
SMS_MODE = os.getenv('SMS_MODE','test')
SMS_AUTO_SEND = os.getenv('SMS_AUTO_SEND','False').lower() == 'true'
SMS_ATTENDANCE_AUTO_SEND = os.getenv('SMS_ATTENDANCE_AUTO_SEND','False').lower() == 'true'
SMS_EARLY_WARNING_AUTO_SEND = os.getenv('SMS_EARLY_WARNING_AUTO_SEND','False').lower() == 'true'

AUTH_USER_MODEL = "accounts.User"

LOGIN_URL = "academic:login"
LOGIN_REDIRECT_URL = "academic:dashboard"

SESSION_COOKIE_AGE = 3600
SESSION_EXPIRE_AT_BROWSER_CLOSE = True
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"

CSRF_COOKIE_SAMESITE = "Lax"
CSRF_COOKIE_HTTPONLY = True

SESSION_COOKIE_SECURE = not DEBUG
CSRF_COOKIE_SECURE = not DEBUG
SECURE_SSL_REDIRECT = not DEBUG
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
SECURE_HSTS_SECONDS = 0

PASSWORD_RESET_TIMEOUT = 20 * 60

EMAIL_BACKEND = os.getenv(
    "EMAIL_BACKEND",
    "django.core.mail.backends.console.EmailBackend"
    if DEBUG
    else "django.core.mail.backends.smtp.EmailBackend",
)

EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
EMAIL_PORT = int(os.getenv("EMAIL_PORT", "587"))
EMAIL_USE_TLS = os.getenv("EMAIL_USE_TLS", "True").lower() == "true"
EMAIL_USE_SSL = False
EMAIL_HOST_USER = os.getenv("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD", "")

DEFAULT_FROM_EMAIL = os.getenv(
    "DEFAULT_FROM_EMAIL",
    EMAIL_HOST_USER or "EduGuard <no-reply@localhost>",
)

EMAIL_TIMEOUT = 15

# Gate emails have a separate ceiling so attendance does not consume the entire
# Brevo Free allowance. Other account usage still counts at the provider.
GATE_EMAIL_ENABLED = os.getenv('GATE_EMAIL_ENABLED', 'True').lower() == 'true'
GATE_EMAIL_DAILY_LIMIT = int(os.getenv('GATE_EMAIL_DAILY_LIMIT', '200'))
