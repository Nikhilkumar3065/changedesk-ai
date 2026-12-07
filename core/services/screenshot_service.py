import shutil
import mimetypes
import uuid

from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote, unquote, urlsplit

from django.conf import settings
from django.db import transaction

from playwright.sync_api import sync_playwright

from core.models import AIRun, Screenshot

from core.services.preview_service import (
    create_website_snapshots,
    ALLOWED_EXTENSIONS,
)

from core.services.validation_service import (
    get_validation_pages,
)

from core.services.validation_context import (
    build_validation_context,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


VIEWPORT_WIDTH = 1440
VIEWPORT_HEIGHT = 900

BROWSER_TIMEOUT = 30000

SNAPSHOT_ORIGIN = "https://changedesk-snapshot.invalid"


# ==========================================
# Private screenshot storage
# ==========================================

def get_screenshot_root():

    root = (
        Path(settings.BASE_DIR)
        / "screenshots"
    ).resolve()

    root.mkdir(
        parents=True,
        exist_ok=True,
    )

    return root


# ==========================================
# Build permitted snapshot file mapping
# ==========================================

def get_snapshot_assets(directory):

    root = Path(directory).resolve()

    assets = {}

    for file in root.rglob("*"):

        if not file.is_file():
            continue

        if file.is_symlink():
            continue

        if (
            file.suffix.lower()
            not in ALLOWED_EXTENSIONS
        ):
            continue

        resolved = file.resolve()

        if not resolved.is_relative_to(root):
            continue

        relative_path = (
            file.relative_to(root).as_posix()
        )

        assets[relative_path] = resolved

    return assets


# ==========================================
# Capture one isolated website page
# ==========================================

def capture_snapshot_page(
    browser,
    directory,
    page_path,
    output_path,
):

    assets = get_snapshot_assets(directory)

    if page_path not in assets:

        raise GitHubServiceError(
            "Screenshot target page not found."
        )

    target_url = (
        f"{SNAPSHOT_ORIGIN}/"
        f"{quote(page_path, safe='/')}"
    )

    browser_context = browser.new_context(
        viewport={
            "width": VIEWPORT_WIDTH,
            "height": VIEWPORT_HEIGHT,
        },
        device_scale_factor=1,
        locale="en-IN",
        timezone_id="Asia/Kolkata",
        color_scheme="light",
        reduced_motion="reduce",
        java_script_enabled=False,
        service_workers="block",
        accept_downloads=False,
    )

    try:

        # Serve only files belonging to
        # this exact website snapshot.

        def handle_route(route):

            request = route.request

            parsed = urlsplit(
                request.url
            )

            if (
                parsed.scheme != "https"
                or parsed.netloc
                != "changedesk-snapshot.invalid"
                or request.method != "GET"
            ):

                route.abort()
                return

            relative_path = unquote(
                parsed.path
            ).lstrip("/")

            target = assets.get(relative_path)

            if target is None:

                route.fulfill(
                    status=404,
                    content_type="text/plain",
                    body="Snapshot asset not found.",
                )

                return

            content_type = {
                ".html": "text/html; charset=utf-8",
                ".htm": "text/html; charset=utf-8",
                ".css": "text/css; charset=utf-8",
                ".js": "application/javascript",
                ".svg": "image/svg+xml",
            }.get(
                target.suffix.lower()
            )

            if not content_type:

                content_type = (
                    mimetypes.guess_type(
                        str(target)
                    )[0]
                    or "application/octet-stream"
                )

            route.fulfill(
                status=200,
                path=str(target),
                content_type=content_type,
                headers={
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                    "Referrer-Policy": "no-referrer",
                    "Content-Security-Policy": (
                        "default-src 'none'; "
                        "script-src 'none'; "
                        f"style-src {SNAPSHOT_ORIGIN} "
                        "'unsafe-inline'; "
                        f"img-src {SNAPSHOT_ORIGIN} data:; "
                        f"font-src {SNAPSHOT_ORIGIN} data:; "
                        "connect-src 'none'; "
                        "frame-src 'none'; "
                        "object-src 'none'; "
                        "form-action 'none'; "
                        "base-uri 'none';"
                    ),
                },
            )

        browser_context.route(
            "**/*",
            handle_route,
        )

        page = browser_context.new_page()

        page.set_default_timeout(
            BROWSER_TIMEOUT
        )

        response = page.goto(
            target_url,
            wait_until="load",
            timeout=BROWSER_TIMEOUT,
        )

        if (
            response is None
            or response.status != 200
            or page.url != target_url
        ):

            raise GitHubServiceError(
                "Screenshot page failed to load."
            )

        # Allow the static layout to settle.

        page.wait_for_timeout(500)

        output_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        page.screenshot(
            path=str(output_path),
            full_page=True,
            animations="disabled",
            caret="hide",
            timeout=BROWSER_TIMEOUT,
        )

        if (
            not output_path.is_file()
            or output_path.stat().st_size == 0
        ):

            raise GitHubServiceError(
                "Screenshot capture failed."
            )

    finally:

        browser_context.close()


# ==========================================
# Generate before-and-after screenshots
# ==========================================

def run_screenshot_capture(
    workspace_id,
    run_id,
):

    screenshot_root = get_screenshot_root()

    with create_website_snapshots(
        workspace_id=workspace_id,
        run_id=run_id,
    ) as snapshots:

        context = snapshots["context"]

        pages = get_validation_pages(context)

        if not pages:

            raise GitHubServiceError(
                "No HTML pages available for screenshots."
            )

        with TemporaryDirectory(
            prefix=".capture-",
            dir=screenshot_root,
        ) as temporary_directory:

            temporary_root = Path(
                temporary_directory
            )

            captures = []

            with sync_playwright() as playwright:

                browser = playwright.chromium.launch(
                    headless=True,
                    chromium_sandbox=True,
                )

                try:

                    for page_number, page_path in enumerate(
                        pages,
                        start=1,
                    ):

                        for version in (
                            "before",
                            "after",
                        ):

                            directory = snapshots[
                                f"{version}_directory"
                            ]

                            commit_sha = context[
                                "base_commit_sha"
                                if version == "before"
                                else "head_commit_sha"
                            ]

                            output_path = (
                                temporary_root
                                / f"{page_number}-{version}.png"
                            )

                            capture_snapshot_page(
                                browser=browser,
                                directory=directory,
                                page_path=page_path,
                                output_path=output_path,
                            )

                            captures.append({
                                "page_path": page_path,
                                "screenshot_type": version,
                                "commit_sha": commit_sha,
                                "temporary_path": output_path,
                            })

                finally:

                    browser.close()

            # Confirm the PR still matches
            # the captured website versions.

            fresh_context = build_validation_context(
                workspace_id=workspace_id,
                run_id=run_id,
            )

            if fresh_context != context:

                raise GitHubSecurityError(
                    "Screenshot validation context changed."
                )

            saved_records = []
            created_files = []

            try:

                with transaction.atomic():

                    run = AIRun.objects.select_for_update().filter(
                        pk=run_id,
                        workspace_id=workspace_id,
                        status="checking",
                        change_request__workspace_id=workspace_id,
                        change_request__status="checking",
                        base_commit_sha=context["base_commit_sha"],
                        head_commit_sha=context["head_commit_sha"],
                    ).first()

                    if not run:

                        raise GitHubSecurityError(
                            "Screenshot context is no longer valid."
                        )

                    for capture in captures:

                        # Prevent duplicate screenshot records.

                        existing = Screenshot.objects.filter(
                            workspace_id=workspace_id,
                            ai_run=run,
                            page_path=capture["page_path"],
                            screenshot_type=capture["screenshot_type"],
                            commit_sha=capture["commit_sha"],
                            viewport_width=VIEWPORT_WIDTH,
                            viewport_height=VIEWPORT_HEIGHT,
                        ).first()

                        if existing:

                            existing_file = (
                                Path(settings.BASE_DIR)
                                / existing.storage_path
                            ).resolve()

                            expected_directory = (
                                screenshot_root
                                / f"workspace-{workspace_id}"
                                / f"run-{run_id}"
                            ).resolve()

                            if (
                                not existing_file.is_relative_to(
                                    expected_directory
                                )
                                or not existing_file.is_file()
                                or existing_file.stat().st_size == 0
                            ):

                                raise GitHubServiceError(
                                    "Existing screenshot file unavailable."
                                )

                            saved_records.append(existing)

                            continue

                        destination_directory = (
                            screenshot_root
                            / f"workspace-{workspace_id}"
                            / f"run-{run_id}"
                            / capture["commit_sha"]
                        )

                        destination_directory.mkdir(
                            parents=True,
                            exist_ok=True,
                        )

                        filename = (
                            f"{capture['screenshot_type']}-"
                            f"{uuid.uuid4().hex}.png"
                        )

                        destination = (
                            destination_directory
                            / filename
                        )

                        shutil.move(
                            str(capture["temporary_path"]),
                            str(destination),
                        )

                        created_files.append(destination)

                        storage_path = destination.relative_to(
                            Path(settings.BASE_DIR).resolve()
                        ).as_posix()

                        record = Screenshot.objects.create(
                            workspace_id=workspace_id,
                            ai_run=run,
                            page_path=capture["page_path"],
                            screenshot_type=capture["screenshot_type"],
                            storage_path=storage_path,
                            commit_sha=capture["commit_sha"],
                            viewport_width=VIEWPORT_WIDTH,
                            viewport_height=VIEWPORT_HEIGHT,
                        )

                        saved_records.append(record)

            except Exception:

                # Clean up new files if saving fails.

                for file in created_files:

                    file.unlink(
                        missing_ok=True
                    )

                raise

            return saved_records