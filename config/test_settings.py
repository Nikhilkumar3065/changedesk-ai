from .settings import *


# Isolated database for automated testing

DATABASES = {
    'default': {
        'ENGINE': 'django.db.backends.sqlite3',
        'NAME': ':memory:',
    }
}


# Prevent real emails during tests

EMAIL_BACKEND = (
    'django.core.mail.backends.locmem.EmailBackend'
)


# Local testing configuration

DEBUG = False

ALLOWED_HOSTS = ['testserver', 'localhost']

SECURE_SSL_REDIRECT = False

SESSION_COOKIE_SECURE = False

CSRF_COOKIE_SECURE = False


# Faster password hashing during tests

PASSWORD_HASHERS = [
    'django.contrib.auth.hashers.MD5PasswordHasher'
]

# Only tests with mocked storage responses opt into the remote backend.
CHANGEDESK_STORAGE_BACKEND = "local"
