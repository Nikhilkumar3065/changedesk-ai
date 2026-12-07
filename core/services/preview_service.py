import re
import stat
import zipfile
import requests

from pathlib import Path, PureWindowsPath
from tempfile import TemporaryDirectory
from contextlib import contextmanager
from urllib.parse import quote, urlsplit

from core.models import GitHubCredential
from core.encryption import decrypt_credential

from core.services.validation_context import (
    build_validation_context,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


GITHUB_API = "https://api.github.com"

MAX_ARCHIVE_SIZE = 64 * 1024 * 1024
MAX_EXTRACTED_SIZE = 128 * 1024 * 1024
MAX_FILE_SIZE = 16 * 1024 * 1024
MAX_ARCHIVE_ENTRIES = 5000


ALLOWED_EXTENSIONS = {
    ".html",
    ".htm",
    ".css",
    ".js",
    ".mjs",
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".gif",
    ".svg",
    ".ico",
    ".avif",
    ".woff",
    ".woff2",
    ".ttf",
    ".otf",
}


# ==========================================
# Retrieve agency-specific credentials
# ==========================================

def _get_token(context):

    credential = GitHubCredential.objects.filter(
        workspace_id=context["workspace_id"],
        is_active=True,
        connection_status="connected",
        github_owner__iexact=context["owner"],
    ).first()

    if not credential or not credential.encrypted_token:
        raise GitHubSecurityError(
            "Authorized GitHub credentials required."
        )

    return decrypt_credential(
        credential.encrypted_token
    )


# ==========================================
# Download exact repository commit
# ==========================================

def _download_archive(context, commit_sha, destination):

    if commit_sha not in {
        context["base_commit_sha"],
        context["head_commit_sha"],
    }:
        raise GitHubSecurityError(
            "Unauthorized snapshot commit."
        )

    token = _get_token(context)

    owner = quote(context["owner"], safe="")
    repository = quote(context["repository"], safe="")

    url = (
        f"{GITHUB_API}/repos/"
        f"{owner}/{repository}/zipball/{commit_sha}"
    )

    try:

        with requests.get(
            url,
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            timeout=(5, 30),
            allow_redirects=False,
            stream=True,
        ) as response:

            if response.status_code != 302:
                raise GitHubServiceError(
                    "GitHub archive request failed: "
                    f"HTTP {response.status_code}"
                )

            download_url = response.headers.get(
                "Location", ""
            )

        # Only trust the expected GitHub archive host.

        parsed = urlsplit(download_url)

        if (
            parsed.scheme != "https"
            or parsed.netloc.lower()
            != "codeload.github.com"
        ):
            raise GitHubSecurityError(
                "Unsafe GitHub archive redirect."
            )

        # Do not forward the agency's GitHub token.

        with requests.get(
            download_url,
            stream=True,
            timeout=(5, 30),
            allow_redirects=False,
        ) as response:

            if response.status_code != 200:
                raise GitHubServiceError(
                    "Archive download failed: "
                    f"HTTP {response.status_code}"
                )

            downloaded = 0

            with destination.open("wb") as output:

                for chunk in response.iter_content(
                    chunk_size=64 * 1024
                ):
                    if not chunk:
                        continue

                    downloaded += len(chunk)

                    if downloaded > MAX_ARCHIVE_SIZE:
                        raise GitHubSecurityError(
                            "Archive exceeds size limit."
                        )

                    output.write(chunk)

    except requests.RequestException:
        raise GitHubServiceError(
            "Website snapshot download failed."
        ) from None


# ==========================================
# Validate archive paths
# ==========================================

def _safe_path_parts(filename):

    if (
        not filename
        or filename.startswith("/")
        or "\\" in filename
        or ":" in filename
    ):
        raise GitHubSecurityError(
            "Unsafe archive path."
        )

    parts = filename.rstrip("/").split("/")

    for part in parts:

        if (
            part in {"", ".", ".."}
            or part.endswith((" ", "."))
            or PureWindowsPath(part).is_reserved()
            or re.search(r'[<>:"|?*\x00-\x1f]', part)
        ):
            raise GitHubSecurityError(
                "Unsafe archive path component."
            )

    return parts


# ==========================================
# Extract permitted website assets
# ==========================================

def _extract_archive(archive_path, destination):

    destination.mkdir(
        parents=True,
        exist_ok=False,
    )

    root = destination.resolve()

    extracted_size = 0
    extracted_files = []
    seen_paths = set()
    archive_roots = set()

    try:

        with zipfile.ZipFile(archive_path) as archive:

            entries = archive.infolist()

            if len(entries) > MAX_ARCHIVE_ENTRIES:
                raise GitHubSecurityError(
                    "Archive contains too many entries."
                )

            for entry in entries:

                parts = _safe_path_parts(
                    entry.filename
                )

                archive_roots.add(parts[0])

                if len(archive_roots) != 1:
                    raise GitHubSecurityError(
                        "Unexpected archive structure."
                    )

                mode = (
                    entry.external_attr >> 16
                ) & 0xFFFF

                file_type = stat.S_IFMT(mode)

                if file_type not in {
                    0,
                    stat.S_IFREG,
                    stat.S_IFDIR,
                }:
                    raise GitHubSecurityError(
                        "Unsupported archive entry."
                    )

                if entry.is_dir():
                    continue

                # Remove GitHub's outer archive folder.

                relative_parts = parts[1:]

                if not relative_parts:
                    raise GitHubSecurityError(
                        "Unexpected archive file."
                    )

                # Exclude hidden files and directories.

                if any(
                    part.startswith(".")
                    for part in relative_parts
                ):
                    continue

                relative_path = Path(*relative_parts)

                if (
                    relative_path.suffix.lower()
                    not in ALLOWED_EXTENSIONS
                ):
                    continue

                if entry.file_size > MAX_FILE_SIZE:
                    raise GitHubSecurityError(
                        "Website asset exceeds size limit."
                    )

                extracted_size += entry.file_size

                if extracted_size > MAX_EXTRACTED_SIZE:
                    raise GitHubSecurityError(
                        "Extracted website exceeds size limit."
                    )

                path_key = (
                    relative_path.as_posix().casefold()
                )

                if path_key in seen_paths:
                    raise GitHubSecurityError(
                        "Duplicate archive file path."
                    )

                seen_paths.add(path_key)

                target = (
                    root / relative_path
                ).resolve()

                if not target.is_relative_to(root):
                    raise GitHubSecurityError(
                        "Archive path traversal detected."
                    )

                target.parent.mkdir(
                    parents=True,
                    exist_ok=True,
                )

                with archive.open(entry) as source:
                    with target.open("xb") as output:

                        written = 0

                        while True:

                            chunk = source.read(
                                64 * 1024
                            )

                            if not chunk:
                                break

                            written += len(chunk)

                            if (
                                written > MAX_FILE_SIZE
                                or written > entry.file_size
                            ):
                                raise GitHubSecurityError(
                                    "Unsafe extracted file size."
                                )

                            output.write(chunk)

                        if written != entry.file_size:
                            raise GitHubSecurityError(
                                "Incomplete extracted file."
                            )

                extracted_files.append(
                    relative_path.as_posix()
                )

    except (zipfile.BadZipFile, OSError, RuntimeError):
        raise GitHubServiceError(
            "Website archive extraction failed."
        ) from None

    if not extracted_files:
        raise GitHubServiceError(
            "No permitted website files found."
        )

    return sorted(extracted_files)


# ==========================================
# Verify required website pages
# ==========================================

def _verify_pages(context, before_files, after_files):

    before_set = set(before_files)
    after_set = set(after_files)

    required_paths = set(
        context["target_pages"]
    ) | set(
        context["changed_files"]
    )

    for path in required_paths:

        if (
            path not in before_set
            or path not in after_set
        ):
            raise GitHubServiceError(
                f"Required snapshot file missing: {path}"
            )


# ==========================================
# Main snapshot service
# ==========================================

@contextmanager
def create_website_snapshots(workspace_id, run_id, *, for_preview=False):

    context = build_validation_context(
        workspace_id=workspace_id,
        run_id=run_id,
        for_preview=for_preview,
    )

    with TemporaryDirectory(
        prefix=f"changedesk-run-{run_id}-"
    ) as temporary_directory:

        root = Path(temporary_directory)

        before_archive = root / "before.zip"
        after_archive = root / "after.zip"

        before_directory = root / "before"
        after_directory = root / "after"

        # Download original website.

        _download_archive(
            context,
            context["base_commit_sha"],
            before_archive,
        )

        # Download AI-modified website.

        _download_archive(
            context,
            context["head_commit_sha"],
            after_archive,
        )

        # Extract permitted website assets.

        before_files = _extract_archive(
            before_archive,
            before_directory,
        )

        after_files = _extract_archive(
            after_archive,
            after_directory,
        )

        # Verify required files are present.

        _verify_pages(
            context,
            before_files,
            after_files,
        )

        # Remove downloaded ZIP archives.

        before_archive.unlink()
        after_archive.unlink()

        # Return temporary snapshot information.

        yield {
            "context": context,
            "before_directory": before_directory,
            "after_directory": after_directory,
            "before_files": before_files,
            "after_files": after_files,
        }

    # Temporary files are automatically cleaned up.
