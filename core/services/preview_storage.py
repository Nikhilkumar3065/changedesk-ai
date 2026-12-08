import mimetypes
import re
import time
import uuid
import shutil

from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from django.conf import settings
from django.core import signing

from core.services.storage_service import (
    discard_objects,
    download_object,
    upload_object,
)
from core.services.repository_paths import is_safe_repository_path

from core.services.preview_service import (
    create_website_snapshots,
    ALLOWED_EXTENSIONS,
    MAX_FILE_SIZE,
)


PREVIEW_SIGNING_SALT = "changedesk.website.preview.v1"


# ==========================================
# Preview storage directory
# ==========================================

def get_preview_root():

    root = Path(
        settings.PREVIEW_CACHE_ROOT
    ).resolve()

    root.mkdir(
        parents=True,
        exist_ok=True,
    )

    return root


# ==========================================
# Remove expired previews
# ==========================================

def cleanup_expired_previews():

    root = get_preview_root()

    expiry = (
        settings.PREVIEW_TTL_SECONDS + 300
    )

    now = time.time()

    for directory in root.iterdir():

        if (
            not directory.is_dir()
            or directory.is_symlink()
            or not re.fullmatch(
                r"[a-f0-9]{32}",
                directory.name
            )
        ):
            continue

        try:

            age = now - directory.stat().st_mtime

            if age > expiry:
                shutil.rmtree(directory)

        except FileNotFoundError:
            continue


def preview_content_type(asset):
    return {
        ".html": "text/html; charset=utf-8",
        ".htm": "text/html; charset=utf-8",
        ".css": "text/css; charset=utf-8",
        ".js": "application/javascript",
        ".mjs": "application/javascript",
        ".svg": "image/svg+xml",
    }.get(Path(asset).suffix.lower()) or mimetypes.guess_type(asset)[0] or "application/octet-stream"


def preview_prefix(workspace_id, run_id, bundle_id):
    return f"workspace-{workspace_id}/run-{run_id}/{bundle_id}"


def upload_preview_bundle(snapshots, prefix, page):
    uploaded = []
    try:
        for version in ("before", "after"):
            root = Path(snapshots[f"{version}_directory"])
            if not (root / page).is_file():
                raise FileNotFoundError("Preview target page not found.")
            for source in root.rglob("*"):
                if source.is_symlink() or not source.is_file():
                    continue
                asset = source.relative_to(root).as_posix()
                if not is_safe_repository_path(asset) or source.suffix.lower() not in ALLOWED_EXTENSIONS:
                    continue
                key = f"{prefix}/{version}/{asset}"
                upload_object("previews", key, source, preview_content_type(asset))
                uploaded.append(key)
    except Exception:
        discard_objects("previews", uploaded)
        raise


# ==========================================
# Create signed preview URLs
# ==========================================

def create_preview_bundle(workspace_id, run_id):

    backend = settings.CHANGEDESK_STORAGE_BACKEND
    if backend == "local":
        cleanup_expired_previews()

    bundle_id = uuid.uuid4().hex

    with create_website_snapshots(
        workspace_id=workspace_id,
        run_id=run_id,
        for_preview=True,
    ) as snapshots:

        context = snapshots["context"]

        target_pages = context["target_pages"]

        if not target_pages:
            raise ValueError(
                "No preview target page found."
            )

        page = target_pages[0]

        if backend == "supabase":
            prefix = preview_prefix(workspace_id, run_id, bundle_id)
            upload_preview_bundle(snapshots, prefix, page)
        else:
            root = get_preview_root()
            with TemporaryDirectory(prefix=".building-", dir=root) as temporary_directory:
                staging = Path(temporary_directory) / "bundle"
                staging.mkdir()
                shutil.copytree(snapshots["before_directory"], staging / "before")
                shutil.copytree(snapshots["after_directory"], staging / "after")
                staging.rename(root / bundle_id)

        token = signing.dumps(
            {
                "bundle_id": bundle_id,
                "storage_backend": backend,
                "workspace_id": workspace_id,
                "run_id": run_id,
                "head_commit": context[
                    "head_commit_sha"
                ],
            },
            salt=PREVIEW_SIGNING_SALT,
        )

        encoded_page = quote(page, safe="/")

        base_url = (
            f"{settings.PREVIEW_ORIGIN}"
            f"/p/{token}"
        )

        return {
            "run_id": run_id,
            "head_commit_sha": context["head_commit_sha"],
            "site_name": context["site_name"],
            "before_url": (
                f"{base_url}/before/{encoded_page}"
            ),
            "after_url": (
                f"{base_url}/after/{encoded_page}"
            ),
            "expires_in": (
                settings.PREVIEW_TTL_SECONDS
            ),
        }


# ==========================================
# Resolve authorized preview files
# ==========================================

def open_preview_asset(token, version, asset):

    if version not in {"before", "after"}:
        raise ValueError("Invalid preview version.")

    payload = signing.loads(
        token,
        salt=PREVIEW_SIGNING_SALT,
        max_age=settings.PREVIEW_TTL_SECONDS,
    )

    bundle_id = payload.get("bundle_id", "")

    if not re.fullmatch(
        r"[a-f0-9]{32}",
        bundle_id
    ):
        raise ValueError("Invalid preview identifier.")

    if (
        not is_safe_repository_path(asset)
        or Path(asset).suffix.lower() not in ALLOWED_EXTENSIONS
    ):
        raise ValueError("Invalid preview path.")

    backend = payload.get("storage_backend", "local")
    if backend == "supabase":
        workspace_id = payload.get("workspace_id")
        run_id = payload.get("run_id")
        if any(type(value) is not int or value < 1 for value in (workspace_id, run_id)):
            raise ValueError("Invalid preview scope.")
        prefix = preview_prefix(workspace_id, run_id, bundle_id)
        return download_object("previews", f"{prefix}/{version}/{asset}", MAX_FILE_SIZE)
    if backend != "local":
        raise ValueError("Invalid preview storage backend.")

    cache_root = Path(settings.PREVIEW_CACHE_ROOT).resolve()
    root = cache_root / bundle_id / version
    target = (root / asset).resolve()
    if not target.is_relative_to(root) or not target.is_file():
        raise FileNotFoundError("Preview file not found.")
    return target.open("rb")
