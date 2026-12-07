from urllib.parse import urlsplit

from .settings import *


# ==========================================
# Separate preview server configuration
# ==========================================

parsed_origin = urlsplit(PREVIEW_ORIGIN)

if (
    parsed_origin.scheme not in {"http", "https"}
    or not parsed_origin.hostname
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
    and parsed_origin.hostname != "localhost"
):
    raise ValueError(
        "Hosted previews require HTTPS."
    )


ROOT_URLCONF = "config.preview_urls"

ALLOWED_HOSTS = [
    parsed_origin.hostname
]

DEBUG = False

APPEND_SLASH = False

SECURE_SSL_REDIRECT = (
    parsed_origin.scheme == "https"
)

SECURE_REFERRER_POLICY = "no-referrer"

INSTALLED_APPS = [
    app for app in INSTALLED_APPS
    if app != "django.contrib.admin"
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]