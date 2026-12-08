from decimal import Decimal

from core.models import (
    AIRun,
    CheckResult,
    AIExecutionSettings,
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
)

from core.services.github_service import (
    GitHubSecurityError,
)


# ==========================================
# Calculate remaining execution budget
# ==========================================

def get_remaining_repair_budget(run):

    limits = run.execution_limits

    if run.estimated_cost is None:

        raise ValueError(
            "Existing execution cost is unavailable."
        )

    return {

        "tool_calls": max(
            0,
            limits["max_tool_calls"]
            - run.tool_call_count,
        ),

        "ai_rounds": max(
            0,
            limits["max_ai_rounds"]
            - run.ai_round_count,
        ),

        "output_tokens": max(
            0,
            limits["max_output_tokens"]
            - run.output_tokens
            - run.thinking_tokens,
        ),

        "execution_seconds": max(
            Decimal("0"),
            Decimal(
                str(limits["max_execution_seconds"])
            )
            - run.execution_seconds,
        ),

        "estimated_cost": max(
            Decimal("0"),
            Decimal(
                str(limits["max_estimated_cost"])
            )
            - run.estimated_cost,
        ),
    }


# ==========================================
# Evaluate automatic repair eligibility
# ==========================================

def evaluate_repair_eligibility(
    checks,
    approved_files,
    auto_fix_attempted,
    max_auto_fix_attempts,
    remaining_budget,
):

    if not checks:

        return {
            "eligible": False,
            "reason": "validation_missing",
        }

    if any(
        check.status not in {"passed", "failed"}
        or (
            check.check_type == "broken_link"
            and (
                check.details.get("unverified_links")
                or any(link.get("external") for link in check.details.get("broken_links", []))
            )
        )
        for check in checks
    ):

        return {
            "eligible": False,
            "reason": "validation_requires_inspection",
        }

    failed_checks = [

        check

        for check in checks

        if check.status == "failed"

    ]

    # No repair is necessary.

    if not failed_checks:

        return {
            "eligible": False,
            "reason": "all_checks_passed",
        }

    # Respect the configured repair limit.

    if max_auto_fix_attempts < 1:

        return {
            "eligible": False,
            "reason": "automatic_repair_disabled",
        }

    if auto_fix_attempted:

        return {
            "eligible": False,
            "reason": "repair_already_attempted",
        }

    # Repair only supported HTML checks.

    if any(
        check.check_type not in REQUIRED_CHECK_TYPES
        for check in failed_checks
    ):

        return {
            "eligible": False,
            "reason": "unsupported_check_type",
        }

    # Never expand the approved file scope.

    if any(
        check.page_path not in approved_files
        for check in failed_checks
    ):

        return {
            "eligible": False,
            "reason": "outside_approved_file_scope",
        }

    # Do not reset execution limits.

    if any(
        value <= 0
        for value in remaining_budget.values()
    ):

        return {
            "eligible": False,
            "reason": "execution_budget_exhausted",
        }

    return {

        "eligible": True,

        "reason": "repair_candidate",

        "failed_check_count": len(
            failed_checks
        ),

        "failed_checks": [

            {
                "check_id": check.id,
                "page_path": check.page_path,
                "check_type": check.check_type,
                "details": check.details,
            }

            for check in failed_checks

        ],

    }


# ==========================================
# Retrieve verified repair context
# ==========================================

def get_repair_context(
    workspace_id,
    run_id,
):

    # Verify repository, workspace,
    # approved plan and current PR.

    context = build_validation_context(
        workspace_id=workspace_id,
        run_id=run_id,
    )

    run = AIRun.objects.select_related(
        "change_plan",
        "change_request",
    ).get(
        pk=run_id,
        workspace_id=workspace_id,
        status="checking",
        change_request__workspace_id=workspace_id,
        change_request__status="checking",
        change_plan__workspace_id=workspace_id,
        head_commit_sha=context["head_commit_sha"],
    )

    if (
        run.change_plan.change_request_id
        != run.change_request_id
    ):

        raise GitHubSecurityError(
            "Invalid approved plan."
        )

    # Retrieve current agency settings.

    agency_settings = AIExecutionSettings.objects.get(
        workspace_id=workspace_id,
    )

    configured_repair_limit = min(

        1,

        agency_settings.max_auto_fix_attempts,

        run.execution_limits.get(
            "max_auto_fix_attempts",
            0,
        ),

    )

    # Do not automatically repair runs
    # containing blocked tool operations.

    if (
        run.termination_reason == "security_violation"

        or ToolCallLog.objects.filter(
            workspace_id=workspace_id,
            ai_run=run,
            status="blocked",
        ).exists()
    ):

        raise GitHubSecurityError(
            "Security violations cannot be repaired automatically."
        )

    # Retrieve validation for the current head commit.

    checks_query = CheckResult.objects.filter(
        workspace_id=workspace_id,
        ai_run=run,
        details__commit_sha=run.head_commit_sha,
        check_type__in=REQUIRED_CHECK_TYPES,
    )

    latest_check = checks_query.order_by(
        "-attempt_number",
        "-id",
    ).first()

    if not latest_check:

        return {

            "run_id": run.id,

            "eligible": False,

            "reason": "validation_missing",

        }

    validation_attempt = latest_check.attempt_number

    checks = list(
        checks_query.filter(
            attempt_number=validation_attempt,
        )
    )

    pages = get_validation_pages(context)

    # Ensure no required validation result is missing.

    verify_check_records(
        context=context,
        checks=checks,
        pages=pages,
        attempt_number=validation_attempt,
    )

    remaining_budget = get_remaining_repair_budget(
        run
    )

    decision = evaluate_repair_eligibility(

        checks=checks,

        approved_files=set(
            run.change_plan.target_files
        ),

        auto_fix_attempted=run.auto_fix_attempted,

        max_auto_fix_attempts=configured_repair_limit,

        remaining_budget=remaining_budget,

    )

    return {

        "workspace_id": workspace_id,

        "request_id": run.change_request_id,

        "run_id": run.id,

        "validation_attempt": validation_attempt,

        "head_commit_sha": run.head_commit_sha,

        "auto_fix_attempted": run.auto_fix_attempted,

        "max_auto_fix_attempts": configured_repair_limit,

        "remaining_budget": remaining_budget,

        **decision,

    }
