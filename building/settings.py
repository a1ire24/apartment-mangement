import os
from pathlib import Path
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
DEBUG = os.getenv("DJANGO_DEBUG") == "1"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if DEBUG and not SECRET_KEY:
    SECRET_KEY = "local-development-only"
if not SECRET_KEY:
    raise ImproperlyConfigured("Set DJANGO_SECRET_KEY or enable local DJANGO_DEBUG=1.")
ALLOWED_HOSTS = os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,[::1]").split(",")
MANAGER_PHONE = os.getenv("MANAGER_PHONE", "")
SMS_KEY = os.getenv("KAVENEGAR_API_KEY", "")
SMS_TEMPLATE = os.getenv("KAVENEGAR_TEMPLATE", "")
ROOT_URLCONF = "building.urls"
WSGI_APPLICATION = "building.wsgi.application"
MANAGER_USERNAME = os.getenv("MANAGER_USERNAME", "alireza")
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "django.contrib.staticfiles", "ledger"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware",
              "django.contrib.auth.middleware.AuthenticationMiddleware", "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware",
              "django.middleware.clickjacking.XFrameOptionsMiddleware"]
TEMPLATES = [{"BACKEND": "django.template.backends.django.DjangoTemplates", "APP_DIRS": True,
              "OPTIONS": {"context_processors": ["django.template.context_processors.request"]}}]
DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3",
                         "NAME": os.getenv("LEDGER_DB", BASE_DIR / "ledger.sqlite3"),
                         "OPTIONS": {"transaction_mode": "IMMEDIATE", "timeout": 10}}}
TIME_ZONE = "Asia/Tehran"
USE_TZ = True
LANGUAGE_CODE = "fa"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
SESSION_COOKIE_SECURE = CSRF_COOKIE_SECURE = not DEBUG
SESSION_COOKIE_AGE = 86400
STATIC_URL = "/static/"
STATIC_ROOT = BASE_DIR / ".static"
