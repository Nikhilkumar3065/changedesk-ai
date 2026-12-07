from collections import Counter

from core.services.validation_context import (
    build_validation_context,
)

from core.services.validation_service import (
    run_html_checks,
    get_validation_pages,
)

from core.services.screenshot_service import (
    run_screenshot_capture,
    VIEWPORT_WIDTH,
    VIEWPORT_HEIGHT,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


REQUIRED_CHECK_TYPES = {
    "broken_link",
    "missing_alt",
    "missing_image",
    "missing_title",
}


# ==========================================
# Verify HTML validation evidence
# ==========================================

def verify_check_records(
    context,
    checks,
    pages,
    attempt_number,
):

    expected = {
        (page, check_type)
        for page in pages
        for check_type in REQUIRED_CHECK_TYPES
    }

    actual = {
        (check.page_path, check.check_type)
        for check in checks
    }

    if (
        actual != expected
        or len(checks) != len(expected)
    ):

        raise GitHubServiceError(
            "Incomplete HTML validation results."
        )

    for check in checks:

        if (
            check.workspace_id
            != context["workspace_id"]

            or check.ai_run_id
            != context["run_id"]

            or check.attempt_number
            != attempt_number

            or check.details.get("commit_sha")
            != context["head_commit_sha"]
        ):

            raise GitHubSecurityError(
                "Validation evidence does not match "
                "the authorized AI run."
            )


# ==========================================
# Verify screenshot evidence
# ==========================================

def verify_screenshot_records(
    context,
    screenshots,
    pages,
):

    expected = {
        (page, version)
        for page in pages
        for version in ("before", "after")
    }

    actual = {
        (
            screenshot.page_path,
            screenshot.screenshot_type,
        )
        for screenshot in screenshots
    }

    if (
        actual != expected
        or len(screenshots) != len(expected)
    ):

        raise GitHubServiceError(
            "Incomplete screenshot results."
        )

    for screenshot in screenshots:

        expected_commit = context[
            "base_commit_sha"
            if screenshot.screenshot_type == "before"
            else "head_commit_sha"
        ]

        if (
            screenshot.workspace_id
            != context["workspace_id"]

            or screenshot.ai_run_id
            != context["run_id"]

            or screenshot.commit_sha
            != expected_commit

            or screenshot.viewport_width
            != VIEWPORT_WIDTH

            or screenshot.viewport_height
            != VIEWPORT_HEIGHT
        ):

            raise GitHubSecurityError(
                "Screenshot evidence does not match "
                "the authorized AI run."
            )


# ==========================================
# Complete validation workflow
# ==========================================

def run_validation_workflow(
    workspace_id,
    run_id,
    attempt_number=1,
):

    if attempt_number < 1:

        raise ValueError(
            "Invalid validation attempt."
        )

    # 1. Verify authorized AI execution context.

    context = build_validation_context(
        workspace_id=workspace_id,
        run_id=run_id,
    )

    pages = get_validation_pages(context)

    if not pages:

        raise GitHubServiceError(
            "No HTML pages available for validation."
        )

    # 2. Run all HTML validation checks.

    checks = run_html_checks(
        workspace_id=workspace_id,
        run_id=run_id,
        attempt_number=attempt_number,
    )

    verify_check_records(
        context=context,
        checks=checks,
        pages=pages,
        attempt_number=attempt_number,
    )

    # 3. Generate before-and-after screenshots.

    screenshots = run_screenshot_capture(
        workspace_id=workspace_id,
        run_id=run_id,
    )

    verify_screenshot_records(
        context=context,
        screenshots=screenshots,
        pages=pages,
    )

    # 4. Confirm the PR and commits are unchanged.

    fresh_context = build_validation_context(
        workspace_id=workspace_id,
        run_id=run_id,
    )

    if fresh_context != context:

        raise GitHubSecurityError(
            "Validation context changed during execution."
        )

    # 5. Calculate validation summary.

    counts = Counter(
        check.status
        for check in checks
    )

    passed = counts.get("passed", 0)
    failed = counts.get("failed", 0)
    warnings = counts.get("warning", 0)
    errors = counts.get("error", 0)

    all_checks_passed = (
        passed == len(checks)
    )

    # 6. Prepare failed-check information.

    failed_checks = []

    for check in checks:

        if check.status != "passed":

            failed_checks.append({
                "check_id": check.id,
                "page_path": check.page_path,
                "check_type": check.check_type,
                "status": check.status,
                "details": check.details,
            })

    # 7. Return complete validation evidence.

    return {
        "workspace_id": workspace_id,

        "request_id": context["request_id"],

        "run_id": run_id,

        "site_name": context["site_name"],

        "attempt_number": attempt_number,

        "base_commit_sha": context["base_commit_sha"],

        "head_commit_sha": context["head_commit_sha"],

        "pull_request_number": context[
            "pull_request_number"
        ],

        "pull_request_url": context[
            "pull_request_url"
        ],

        "validated_pages": pages,

        "total_pages": len(pages),

        "total_checks": len(checks),

        "passed_checks": passed,

        "failed_checks_count": failed,

        "warning_checks": warnings,

        "error_checks": errors,

        "all_checks_passed": all_checks_passed,

        "failed_checks": failed_checks,

        "check_ids": [
            check.id
            for check in checks
        ],

        "total_screenshots": len(screenshots),

        "screenshot_ids": [
            screenshot.id
            for screenshot in screenshots
        ],

        "validation_status": (
            "passed"
            if all_checks_passed
            else "issues_detected"
        ),
    }