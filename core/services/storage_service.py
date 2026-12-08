"""Server-side access to ChangeDesk's private Supabase buckets."""

import re
from io import BytesIO
from urllib.parse import quote, urlsplit

import requests
from django.conf import settings
from django.views.decorators.debug import sensitive_variables


class StorageError(OSError):
    """Storage failed without exposing upstream response or request details."""

    def __init__(self, message, *, reason="storage_request", http_status=None):
        super().__init__(message)
        self.reason = reason
        self.http_status = http_status


@sensitive_variables("secret", "headers", "kwargs", "response")
def _request(method, category, key, *, max_bytes=None, **kwargs):
    try:
        origin = urlsplit(settings.SUPABASE_URL)
        bucket = {
            "screenshots": settings.SUPABASE_SCREENSHOTS_BUCKET,
            "previews": settings.SUPABASE_PREVIEWS_BUCKET,
        }[category]
        secret = settings.SUPABASE_SECRET_KEY
        if (
            settings.CHANGEDESK_STORAGE_BACKEND != "supabase"
            or origin.scheme != "https" or not origin.hostname
            or origin.username is not None or origin.password is not None
            or origin.path or origin.query or origin.fragment
            or not re.fullmatch(r"[A-Za-z0-9_-]+", bucket)
            or not secret
        ):
            raise StorageError("Private storage is unavailable.", reason="storage_configuration")

        endpoint = "object/authenticated" if method == "GET" else "object"
        url = f"{origin.geturl()}/storage/v1/{endpoint}/{bucket}/{quote(key, safe='/')}"
        headers = {"apikey": secret, **kwargs.pop("headers", {})}
        with requests.request(
            method, url, headers=headers, timeout=(5, 20),
            allow_redirects=False, stream=True, **kwargs,
        ) as response:
            if not 200 <= response.status_code < 300:
                raise StorageError(
                    "Private storage request failed.", reason="storage_http",
                    http_status=response.status_code,
                )
            if method == "GET":
                data = BytesIO()
                for chunk in response.iter_content(chunk_size=64 * 1024):
                    if data.tell() + len(chunk) > max_bytes:
                        raise StorageError("Private storage object exceeds its size limit.", reason="storage_size_limit")
                    data.write(chunk)
                data.seek(0)
                return data
    except requests.Timeout:
        raise StorageError("Private storage request failed.", reason="storage_timeout") from None
    except requests.RequestException:
        raise StorageError("Private storage request failed.", reason="storage_transport") from None
    except ValueError:
        raise StorageError("Private storage request failed.", reason="storage_configuration") from None


def upload_object(category, key, source, content_type):
    with source.open("rb") as data:
        _request("POST", category, key, data=data, headers={
            "Content-Type": content_type,
            "x-upsert": "false",
        })


def download_object(category, key, max_bytes):
    return _request("GET", category, key, max_bytes=max_bytes)


def discard_objects(category, keys):
    """Best-effort rollback of objects successfully uploaded by this operation."""
    for key in keys:
        try:
            _request("DELETE", category, key)
        except StorageError:
            pass
