"""Isolated local tests: no live MySQL writes and no external email delivery."""
from .settings import *
EARLY_WARNING_INTEGRATION_ENABLED = False
SMS_AUTO_SEND = False
SMS_ATTENDANCE_AUTO_SEND = False
SMS_EARLY_WARNING_AUTO_SEND = False
SMS_GATEWAY = None
SMS_GATEWAY_BACKEND = ''
SMSGATE_LOCAL_URL = ''
SMSGATE_USERNAME = ''
SMSGATE_PASSWORD = ''
SMSGATE_SIM_NUMBER = ''
TRACCAR_LOCAL_URL = ''
TRACCAR_LOCAL_TOKEN = ''
TRACCAR_SIM_NUMBER = ''
SMS_TEST_NUMBER = ''

DATABASES = {'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': ':memory:'}}
EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
PASSWORD_HASHERS = ['django.contrib.auth.hashers.MD5PasswordHasher']
