"""File path policy shared by repository readers and execution tools."""

import re
from pathlib import PurePosixPath, PureWindowsPath

from core.services.image_assets import IMAGE_FORMATS

ALLOWED_EXTENSIONS = {".html", ".css", ".js"} | IMAGE_FORMATS.keys()
PROTECTED_DIRECTORIES = {"config", "credentials", "secrets", "node_modules", "vendor"}
PROTECTED_NAMES = {
    "config", "configuration", "credential", "credentials", "env", "key", "keys",
    "password", "passwords", "privatekey", "secret", "secrets", "setting", "settings", "token", "tokens",
}


def is_safe_repository_path(path):
    if (
        not isinstance(path, str) or not path or len(path) > 500
        or re.search(r'[\\:<>|?*"\x00-\x1f\x7f]|%[0-9a-fA-F]{2}', path)
    ):
        return False
    parts = path.casefold().split("/")
    if any(
        not part or part.startswith(".") or part.endswith((" ", ".")) or PureWindowsPath(part).is_reserved()
        for part in parts
    ):
        return False
    if PROTECTED_DIRECTORIES.intersection(parts[:-1]):
        return False
    stem = PurePosixPath(parts[-1]).stem
    return not PROTECTED_NAMES.intersection(re.split(r"[^a-z0-9]+", stem))


def is_allowed_path(path):
    return is_safe_repository_path(path) and PurePosixPath(path).suffix.lower() in ALLOWED_EXTENSIONS
