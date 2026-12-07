from pathlib import Path

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from core.models import (
    AIRun,
    ChangeRequest,
    CheckResult,
    Screenshot,
    ToolCallLog,
)

from core.services.validation_context import (
    build_validation_context,
)

from core.services.validation_service import (
    get_validation_pages,
)

from core.services.validation_workflow import (
    REQUIRED_CHECK_TYPES,
    verify_check_records,
    verify_screenshot_records,
)

from core.services.repair_execution import (
    validate_with_automatic_repair,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


# ==========================================
# Determine final validation status
# ==========================================

def determine_validation_status(
    check_statuses,
    security_violation=False,
):

    if security_violation:

        return {
            "request_status": "needs_human",
            "run_status": "needs_human",
            "termination_reason": "security_violation",
            "security_blocked": True,
        }

    if not check_statuses:

        raise GitHubServiceError(
            "Validation evidence is missing."
        )

    valid_statuses = {
        "passed",
        "failed",
        "warning",
        "error",
    }

    if not set(check_statuses).issubset(
        valid_statuses
    ):

        raise GitHubServiceError(
            "Unknown validation status."
        )

    if all(
        status == "passed"
        for status in check_statuses
    ):

        return {
            "request_status": "needs_human_review",
            "run_status": "completed",
            "termination_reason": "validation_passed",
            "security_blocked": False,
        }

    return {
        "request_status": "needs_human",
        "run_status": "needs_human",
        "termination_reason": "validation_issues_remain",
        "security_blocked": False,
    }


# ==========================================
# Verify screenshot files still exist
# ==========================================

def verify_screenshot_files(screenshots):

    root = (
        Path(settings.BASE_DIR)
        / "screenshots"
    ).resolve()

    for screenshot in screenshots:

        expected_directory = (
            root
            / f"workspace-{screenshot.workspace_id}"
            / f"run-{screenshot.ai_run_id}"
            / screenshot.commit_sha
        ).resolve()

        file = (
            Path(settings.BASE_DIR)
            / screenshot.storage_path
        ).resolve()

        if (
            not expected_directory.is_relative_to(root)
            or file.parent != expected_directory
            or file.suffix.lower() != ".png"
            or not file.is_file()
        ):

            raise GitHubServiceError(
                "Screenshot evidence is unavailable."
            )

        with file.open("rb") as image:

            if image.read(8) != b"\x89PNG\r\n\x1a\n":

                raise GitHubServiceError(
                    "Invalid screenshot evidence."
                )


# ==========================================
# Finalize a validated AI Run
# ==========================================

def finalize_validation(
    workspace_id,
    run_id,
    result,
):

    # Verify the actual GitHub context again.

    context = build_validation_context(
        workspace_id=workspace_id,
        run_id=run_id,
    )

    if (
        result["workspace_id"] != workspace_id
        or result["run_id"] != run_id
        or result["request_id"] != context["request_id"]
        or result["base_commit_sha"] != context["base_commit_sha"]
        or result["head_commit_sha"] != context["head_commit_sha"]
    ):

        raise GitHubSecurityError(
            "Validation result context changed."
        )

    pages = get_validation_pages(context)

    attempt_number = result["attempt_number"]

    with transaction.atomic():

        # Lock the request and AI Run.

        change_request = (
            ChangeRequest.objects.select_for_update()
            .filter(
                pk=context["request_id"],
                workspace_id=workspace_id,
                site_id=context["site_id"],
                status="checking",
            )
            .first()
        )

        if not change_request:

            raise GitHubSecurityError(
                "Request is no longer ready for finalization."
            )

        run = (
            AIRun.objects.select_for_update()
            .filter(
                pk=run_id,
                workspace_id=workspace_id,
                change_request=change_request,
                change_plan__workspace_id=workspace_id,
                change_plan__status="approved",
                status="checking",
                base_commit_sha=context["base_commit_sha"],
                head_commit_sha=context["head_commit_sha"],
            )
            .first()
        )

        if not run:

            raise GitHubSecurityError(
                "AI Run context changed."
            )

        if (
            run.change_plan.change_request_id
            != change_request.id
        ):

            raise GitHubSecurityError(
                "Invalid approved plan."
            )

        # Never finalize an active repair.

        if run.termination_reason == "repair_in_progress":

            raise GitHubServiceError(
                "Automatic repair is still running."
            )

        latest_run = AIRun.objects.filter(
            workspace_id=workspace_id,
            change_request=change_request,
        ).order_by(
            "-attempt_number",
            "-id",
        ).first()

        if latest_run.id != run.id:

            raise GitHubSecurityError(
                "Cannot finalize an outdated AI Run."
            )

        # Retrieve current validation evidence.

        check_queryset = CheckResult.objects.filter(
            workspace_id=workspace_id,
            ai_run=run,
            details__commit_sha=run.head_commit_sha,
            check_type__in=REQUIRED_CHECK_TYPES,
        )

        latest_check = check_queryset.order_by(
            "-attempt_number",
            "-id",
        ).first()

        if (
            not latest_check
            or latest_check.attempt_number != attempt_number
        ):

            raise GitHubServiceError(
                "Latest validation evidence is required."
            )

        checks = list(
            check_queryset.filter(
                attempt_number=attempt_number
            )
        )

        verify_check_records(
            context=context,
            checks=checks,
            pages=pages,
            attempt_number=attempt_number,
        )

        if (
            set(check.id for check in checks)
            != set(result["check_ids"])
        ):

            raise GitHubSecurityError(
                "Validation evidence changed."
            )

        # Verify before-and-after screenshots.

        screenshots = list(
            Screenshot.objects.filter(
                workspace_id=workspace_id,
                ai_run=run,
                id__in=result["screenshot_ids"],
            )
        )

        verify_screenshot_records(
            context=context,
            screenshots=screenshots,
            pages=pages,
        )

        verify_screenshot_files(screenshots)

        # Check for recorded security violations.

        security_violation = (
            run.termination_reason == "security_violation"

            or ToolCallLog.objects.filter(
                workspace_id=workspace_id,
                ai_run=run,
                status="blocked",
            ).exists()
        )

        # An unverified repair must not be finalized
        # as a successful run.

        if (
            run.auto_fix_attempted
            and run.termination_reason != "repair_commit_created"
            and not security_violation
        ):

            raise GitHubServiceError(
                "Repair outcome has not been verified."
            )

        statuses = [
            check.status
            for check in checks
        ]

        # If checks failed, ensure the repair workflow
        # either attempted repair or explicitly skipped it.

        if (
            not all(status == "passed" for status in statuses)
            and not security_violation
        ):

            repair_status = result.get("repair_status")

            if repair_status == "attempted":

                if not run.auto_fix_attempted:

                    raise GitHubServiceError(
                        "Repair attempt was not recorded."
                    )

            elif repair_status == "skipped":

                allowed_skip_reasons = {
                    "automatic_repair_disabled",
                    "repair_already_attempted",
                    "execution_budget_exhausted",
                    "outside_approved_file_scope",
                    "unsupported_check_type",
                    "validation_requires_inspection",
                }

                if (
                    result.get("repair_reason")
                    not in allowed_skip_reasons
                ):

                    raise GitHubServiceError(
                        "Failed checks require repair evaluation."
                    )

            else:

                raise GitHubServiceError(
                    "Automatic repair workflow is incomplete."
                )

        # Determine the final statuses.

        decision = determine_validation_status(
            check_statuses=statuses,
            security_violation=security_violation,
        )

        run.status = decision["run_status"]

        run.termination_reason = (
            decision["termination_reason"]
        )

        run.completed_at = timezone.now()

        if security_violation:

            run.error_message = (
                "Security violation detected. "
                "Approval and deployment must remain blocked."
            )

        elif run.status == "needs_human":

            run.error_message = (
                "Validation issues remain. "
                "Human intervention is required."
            )

        else:

            run.error_message = ""

        run.save(
            update_fields=[
                "status",
                "termination_reason",
                "completed_at",
                "error_message",
            ]
        )

        change_request.status = (
            decision["request_status"]
        )

        change_request.save(
            update_fields=[
                "status",
                "updated_at",
            ]
        )

        # Record the final validation decision.

        ToolCallLog.objects.create(
            workspace_id=workspace_id,
            ai_run=run,
            tool_name="validation_finalization",
            arguments={
                "validation_attempt": attempt_number,
                "head_commit_sha": run.head_commit_sha,
            },
            result_summary=decision["termination_reason"],
            status=(
                "blocked"
                if security_violation
                else "success"
            ),
        )

        if decision["request_status"] == "needs_human_review":
            ToolCallLog.objects.create(
                workspace_id=workspace_id, ai_run=run, tool_name="workflow_ready_due",
                status="success", arguments={"head_commit_sha": run.head_commit_sha},
                result_summary="Validated change eligible for ready notification processing.",
            )

    return {
        **result,
        **decision,
    }


# ==========================================
# Complete validation and status workflow
# ==========================================

def run_final_validation(
    workspace_id,
    run_id,
    attempt_number=1,
):

    result = validate_with_automatic_repair(
        workspace_id=workspace_id,
        run_id=run_id,
        attempt_number=attempt_number,
    )

    if result.get("repair_finalized"):
        return result

    return finalize_validation(
        workspace_id=workspace_id,
        run_id=run_id,
        result=result,
    )
