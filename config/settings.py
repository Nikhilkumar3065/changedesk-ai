import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured
from dotenv import load_dotenv


# ==========================================
# Base Directory
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent

# Use platform-provided flags for the HTTPS proxy trust decision.
VERCEL_PRODUCTION = (
    os.getenv("VERCEL") == "1" and os.getenv("VERCEL_ENV") == "production"
)

load_dotenv(BASE_DIR / ".env")


# ==========================================
# Security Configuration
# ==========================================

SECRET_KEY = os.environ["DJANGO_SECRET_KEY"]

DEBUG = not VERCEL_PRODUCTION and os.getenv(
    "DJANGO_DEBUG", "False"
).lower() == "true"

ALLOWED_HOSTS = [
    host.strip()
    for host in os.getenv(
        "DJANGO_ALLOWED_HOSTS",
        "" if VERCEL_PRODUCTION else "localhost,127.0.0.1"
    ).split(",")
    if host.strip()
]

if VERCEL_PRODUCTION and (
    not ALLOWED_HOSTS
    or any("*" in host or host.startswith(".") for host in ALLOWED_HOSTS)
):
    raise ImproperlyConfigured(
        "Set DJANGO_ALLOWED_HOSTS to explicit hostnames for Vercel production."
    )

CSRF_TRUSTED_ORIGINS = [
    origin.strip()
    for origin in os.getenv(
        "DJANGO_CSRF_TRUSTED_ORIGINS", ""
    ).split(",")
    if origin.strip()
]


# ==========================================
# Installed Applications
# ==========================================

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'django.contrib.staticfiles',

    # ChangeDesk AI
    'core',
]


# ==========================================
# Middleware
# ==========================================

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]


# ==========================================
# URL Configuration
# ==========================================

ROOT_URLCONF = 'config.urls'


# ==========================================
# Templates
# ==========================================

TEMPLATES = [
    {
        'BACKEND': (
            'django.template.backends.django.DjangoTemplates'
        ),

        'DIRS': [
            BASE_DIR / 'templates'
        ],

        'APP_DIRS': True,

        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'core.permissions.report_navigation',
            ],
        },
    },
]


WSGI_APPLICATION = 'config.wsgi.application'

ASGI_APPLICATION = 'config.asgi.application'


# ==========================================
# Supabase PostgreSQL Database
# ==========================================

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.postgresql',

        'NAME': os.getenv('DB_NAME', 'postgres'),

        'USER': os.environ['DB_USER'],

        'PASSWORD': os.environ['DB_PASSWORD'],

        'HOST': os.environ['DB_HOST'],

        'PORT': os.getenv('DB_PORT', '5432'),

        'CONN_MAX_AGE': 0,

        'OPTIONS': {
            'sslmode': os.getenv(
                'DB_SSLMODE', 'require'
            ),
            'connect_timeout': 15,
        },
    }
}


# ==========================================
# Password Validation
# ==========================================

AUTH_PASSWORD_VALIDATORS = [
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'UserAttributeSimilarityValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'MinimumLengthValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'CommonPasswordValidator'
        ),
    },
    {
        'NAME': (
            'django.contrib.auth.password_validation.'
            'NumericPasswordValidator'
        ),
    },
]


# ==========================================
# Language and Time Zone
# ==========================================

LANGUAGE_CODE = 'en-us'

TIME_ZONE = 'Asia/Kolkata'

USE_I18N = True

USE_TZ = True


# ==========================================
# Static and Media Files
# ==========================================

STATIC_URL = '/static/'

STATIC_ROOT = BASE_DIR / 'staticfiles'

STATICFILES_DIRS = [
    BASE_DIR / 'static'
] if (BASE_DIR / 'static').exists() else []

MEDIA_URL = '/media/'

MEDIA_ROOT = BASE_DIR / 'media'


# ==========================================
# Authentication Configuration
# ==========================================

LOGIN_URL = '/login/'

LOGIN_REDIRECT_URL = '/'

LOGOUT_REDIRECT_URL = '/login/'


# ==========================================
# Email Configuration
# ==========================================

EMAIL_BACKEND = (
    'django.core.mail.backends.smtp.EmailBackend'
)

EMAIL_HOST = os.getenv(
    'EMAIL_HOST', 'smtp.gmail.com'
)

EMAIL_PORT = int(
    os.getenv('EMAIL_PORT', '465')
)

EMAIL_HOST_USER = os.getenv(
    'EMAIL_HOST_USER', ''
)

EMAIL_HOST_PASSWORD = os.getenv(
    'EMAIL_HOST_PASSWORD', ''
)

EMAIL_USE_SSL = True

EMAIL_USE_TLS = False

EMAIL_TIMEOUT = 20

DEFAULT_FROM_EMAIL = EMAIL_HOST_USER


# ==========================================
# Production Security
# ==========================================

SESSION_COOKIE_HTTPONLY = True

CSRF_COOKIE_SECURE = not DEBUG

SESSION_COOKIE_SECURE = not DEBUG

SECURE_SSL_REDIRECT = not DEBUG
SECURE_PROXY_SSL_HEADER = (
    ("HTTP_X_FORWARDED_PROTO", "https") if VERCEL_PRODUCTION else None
)

X_FRAME_OPTIONS = 'DENY'


# ==========================================
# Primary Key Configuration
# ==========================================

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'
SECURE_REFERRER_POLICY = 'same-origin'
# Demo GitHub repository permissions

DEMO_GITHUB_OWNER = "Nikhilkumar3065"

DEMO_SITE_REPOSITORIES = {
    1: [
        "careplus-clinic",
        "fitzone-gym",
    ],
    2: [
        "spice-garden-restaurant",
    ],
}
# ==========================================
# Website Preview Configuration
# ==========================================

PREVIEW_ORIGIN = os.getenv(
    "PREVIEW_ORIGIN",
    "http://localhost:8001"
).rstrip("/")

PREVIEW_CACHE_ROOT = Path(
    os.getenv(
        "PREVIEW_CACHE_ROOT",
        str(BASE_DIR / ".preview_cache")
    )
)

PREVIEW_TTL_SECONDS = 3600
