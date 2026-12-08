import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv


VERCEL_PRODUCTION = os.getenv("VERCEL") == "1" and os.getenv("VERCEL_ENV") == "production"
BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

from .artifact_settings import (
    CHANGEDESK_STORAGE_BACKEND,
    PREVIEW_CACHE_ROOT,
    PREVIEW_ORIGIN,
    PREVIEW_TTL_SECONDS,
    SUPABASE_PREVIEWS_BUCKET,
    SUPABASE_SCREENSHOTS_BUCKET,
    SUPABASE_SECRET_KEY,
    SUPABASE_URL,
)



# ==========================================
# Separate preview server configuration
# ==========================================

parsed_origin = urlsplit(PREVIEW_ORIGIN)

if (
    parsed_origin.scheme not in {"http", "https"}
    or not re.fullmatch(r"[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?", parsed_origin.hostname or "")
    or parsed_origin.username
    or parsed_origin.password
    or parsed_origin.path
    or parsed_origin.query
    or parsed_origin.fragment
    or any(
        character.isspace()
        for character in PREVIEW_ORIGIN
    )
    or ";" in PREVIEW_ORIGIN
):
    raise ValueError(
        "Invalid PREVIEW_ORIGIN configuration."
    )

if (
    parsed_origin.scheme == "http"
    and (VERCEL_PRODUCTION or parsed_origin.hostname != "localhost")
):
    raise ValueError(
        "Hosted previews require HTTPS."
    )


SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]
DATABASES = {"default": {"ENGINE": "django.db.backends.dummy"}}
WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

ROOT_URLCONF = "config.preview_urls"

ALLOWED_HOSTS = [
    parsed_origin.hostname
]

DEBUG = False

APPEND_SLASH = False

SECURE_SSL_REDIRECT = (
    parsed_origin.scheme == "https"
)

SECURE_PROXY_SSL_HEADER = (
    ("HTTP_X_FORWARDED_PROTO", "https") if VERCEL_PRODUCTION else None
)

SECURE_REFERRER_POLICY = "no-referrer"

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "core",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]