import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured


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
        str(Path(__file__).resolve().parent.parent / ".preview_cache")
    )
)

PREVIEW_TTL_SECONDS = 3600


# Private artifact storage is selected independently of Django debug mode.
CHANGEDESK_STORAGE_BACKEND = os.getenv("CHANGEDESK_STORAGE_BACKEND", "local")
if CHANGEDESK_STORAGE_BACKEND not in {"local", "supabase"}:
    raise ImproperlyConfigured("CHANGEDESK_STORAGE_BACKEND must be local or supabase.")

SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_SECRET_KEY = os.getenv("SUPABASE_SECRET_KEY", "")
SUPABASE_SCREENSHOTS_BUCKET = os.getenv("SUPABASE_SCREENSHOTS_BUCKET", "")
SUPABASE_PREVIEWS_BUCKET = os.getenv("SUPABASE_PREVIEWS_BUCKET", "")
