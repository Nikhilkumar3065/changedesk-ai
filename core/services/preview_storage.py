import re
import time
import uuid
import shutil

from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from django.conf import settings
from django.core import signing

from core.services.preview_service import (
    create_website_snapshots,
    ALLOWED_EXTENSIONS,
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


# ==========================================
# Create signed preview URLs
# ==========================================

def create_preview_bundle(workspace_id, run_id):

    cleanup_expired_previews()

    root = get_preview_root()
    bundle_id = uuid.uuid4().hex
    destination = root / bundle_id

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

        # Copy snapshots before temporary cleanup.

        with TemporaryDirectory(
            prefix=".building-",
            dir=root,
        ) as temporary_directory:

            staging = (
                Path(temporary_directory) / "bundle"
            )

            staging.mkdir()

            shutil.copytree(
                snapshots["before_directory"],
                staging / "before",
            )

            shutil.copytree(
                snapshots["after_directory"],
                staging / "after",
            )

            staging.rename(destination)

        token = signing.dumps(
            {
                "bundle_id": bundle_id,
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

def resolve_preview_file(token, version, asset):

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
        not asset
        or "\\" in asset
        or ":" in asset
        or "\x00" in asset
    ):
        raise ValueError("Invalid preview path.")

    parts = asset.split("/")

    if any(
        part in {"", ".", ".."}
        or part.startswith(".")
        for part in parts
    ):
        raise ValueError("Unsafe preview path.")

    root = (
        get_preview_root()
        / bundle_id
        / version
    ).resolve()

    target = (
        root / Path(*parts)
    ).resolve()

    if not target.is_relative_to(root):
        raise ValueError("Unsafe preview file.")

    if (
        not target.is_file()
        or target.suffix.lower()
        not in ALLOWED_EXTENSIONS
    ):
        raise FileNotFoundError(
            "Preview file not found."
        )

    return target
