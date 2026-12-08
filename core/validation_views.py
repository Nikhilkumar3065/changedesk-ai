import json
import re
from django.contrib import messages
from django.core.exceptions import PermissionDenied
from core.models import ToolCallLog
from collections import Counter
from pathlib import Path
from django.db import models
from django.db import transaction

from django.conf import settings

from django.http import (
    FileResponse,
    Http404,
)

from django.shortcuts import (
    render,
    get_object_or_404,
    redirect,
)

from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_POST, require_safe
from django.views.decorators.cache import never_cache

from core.permissions import (
    permission_required,
    has_permission,
)

from core.models import (
    AIRun,
    CheckResult,
    EmailMessage,
    Deployment,
    Review,
    Screenshot,
    FileChange,
)

from core.services.ai_service import AIExecutionError, start_ai_run
from core.services.deployment_service import (
    LIVE_AUDIT, MergeError, check_merge_reservation, merge_approved_run,
    verified_approval, verify_live_deployment,
)
from core.services.review_service import (
    ApprovalError,
    REVIEW_COMMENT_LIMIT,
    approval_evidence,
    approve_run,
    send_back_run,
    sign_review,
)
from core.services.validation_context import preview_run_allowed
from core.services.notification_service import live_notification_status, ready_notification_status
from core.services.rollback_service import rollback_change, scoped_deployments, verify_live_rollback

from core.services.validation_workflow import (
    REQUIRED_CHECK_TYPES,
)

from core.services.screenshot_service import (
    VIEWPORT_WIDTH,
    VIEWPORT_HEIGHT,
)


# ==========================================
# Workspace-scoped AI runs
# ==========================================

def authorized_runs(workspace):

    return AIRun.objects.filter(
        workspace=workspace,
        change_request__workspace=workspace,
        change_request__site__workspace=workspace,
        change_plan__workspace=workspace,
        change_plan__change_request_id=models.F(
            "change_request_id"
        ),
    ).select_related(
        "change_request",
        "change_request__site",
        "change_plan",
        "change_plan__approved_by",
    )


# ==========================================
# Validate screenshot storage path
# ==========================================

def get_screenshot_file(screenshot):

    run = screenshot.ai_run

    if screenshot.screenshot_type == "before":
        expected_commit = run.base_commit_sha

    elif screenshot.screenshot_type == "after":
        expected_commit = run.head_commit_sha

    else:
        raise Http404("Invalid screenshot type.")

    if (
        screenshot.commit_sha != expected_commit
        or not re.fullmatch(
            r"[a-f0-9]{40}",
            expected_commit
        )
    ):
        raise Http404("Invalid screenshot commit.")

    root = (
        Path(settings.BASE_DIR)
        / "screenshots"
    ).resolve()

    expected_directory = (
        root
        / f"workspace-{screenshot.workspace_id}"
        / f"run-{run.id}"
        / expected_commit
    )

    file_path = (
        Path(settings.BASE_DIR)
        / screenshot.storage_path
    ).resolve()

    if (
        not expected_directory.is_relative_to(root)
        or file_path.parent != expected_directory
        or file_path.suffix.lower() != ".png"
        or not file_path.is_file()
    ):
        raise Http404("Screenshot unavailable.")

    return file_path


# ==========================================
# Validation comparison page
# ==========================================

@permission_required("view_requests")
@require_safe
@never_cache
def validation_detail(request, run_id,review_mode=False):

    run = get_object_or_404(
        authorized_runs(request.workspace),
        pk=run_id,
    )

    change_request = run.change_request
    plan = run.change_plan
    # ==========================================
    # Human Reviewer authorization
    # ==========================================

    latest_run = AIRun.objects.filter(
        workspace=request.workspace,
        change_request=change_request,
    ).order_by(
        "-attempt_number",
        "-id",
    ).first()

    is_latest_run = (
        latest_run is not None
        and latest_run.id == run.id
    )

    is_reviewable = (
        is_latest_run
        and (
            (
                change_request.status == "needs_human_review"
                and run.status == "completed"
            )
            or (
                change_request.status == "needs_human"
                and run.status == "needs_human"
            )
        )
    )

    reviewer_permission = has_permission(
        request.membership,
        "review_changes",
    )

    final_review = Review.objects.filter(
        workspace=request.workspace, change_request=change_request, ai_run=run,
    ).select_related("reviewer").first() if reviewer_permission else None
    historical_send_back = final_review is not None and final_review.decision == "sent_back"
    can_open_review = (
        reviewer_permission
        and (is_reviewable or final_review is not None)
    )

    if review_mode:

        if not reviewer_permission:

            raise PermissionDenied(
                "Reviewer permission is required."
            )

        if not (is_reviewable or final_review):

            raise Http404(
                "This AI Run is not ready for review."
            )

    # Check whether a security violation
    # was recorded during execution.

    security_blocked = (
        run.termination_reason == "security_violation"

        or ToolCallLog.objects.filter(
            workspace=request.workspace,
            ai_run=run,
            status="blocked",
        ).exists()
    )

    unverified_outcome = (
        run.termination_reason not in {
            "validation_passed",
            "validation_issues_remain",
        }
    )

    review_blocked = (
        security_blocked
        or unverified_outcome
    )

    repair_failure = None
    if run.auto_fix_attempted and review_blocked:
        repair_failure = ToolCallLog.objects.filter(
            workspace=request.workspace,
            ai_run=run,
            tool_name="automatic_repair",
            status__in=("blocked", "failed"),
        ).order_by("-id").first()

    # Retrieve only checks matching
    # the current AI head commit.

    check_queryset = CheckResult.objects.filter(
        workspace=request.workspace,
        ai_run=run,
        details__commit_sha=run.head_commit_sha,
    )

    latest_check = check_queryset.order_by(
        "-attempt_number",
        "-id",
    ).first()

    validation_attempt = (
        latest_check.attempt_number
        if latest_check
        else None
    )

    checks = list(
        check_queryset.filter(
            attempt_number=validation_attempt
        ).order_by(
            "page_path",
            "check_type",
        )
    )

    for check in checks:

        check.formatted_details = json.dumps(
            check.details,
            indent=2,
            ensure_ascii=False,
        )

    initial_failed_checks = []
    if run.auto_fix_attempted and validation_attempt:
        initial_failed_checks = CheckResult.objects.filter(
            workspace=request.workspace, ai_run=run, attempt_number__lt=validation_attempt,
            status="failed",
        ).order_by("attempt_number", "page_path", "check_type")

    counts = Counter(
        check.status
        for check in checks
    )

    # Retrieve actual committed file changes.

    file_changes = list(
        FileChange.objects.filter(
            workspace=request.workspace,
            ai_run=run,
        ).order_by("file_path")
    )

    # Identify pages requiring comparison.

    paths = set(plan.target_pages)

    paths.update(
        change.file_path
        for change in file_changes
    )

    pages = sorted(
        path
        for path in paths
        if path.lower().endswith(
            (".html", ".htm")
        )
    )

    # Retrieve screenshot evidence.

    screenshots = Screenshot.objects.filter(
        workspace=request.workspace,
        ai_run=run,
        viewport_width=VIEWPORT_WIDTH,
        viewport_height=VIEWPORT_HEIGHT,
    ).order_by("-id")

    screenshot_map = {}

    for screenshot in screenshots:

        if screenshot.page_path not in pages:
            continue

        try:
            get_screenshot_file(screenshot)

        except Http404:
            continue

        key = (
            screenshot.page_path,
            screenshot.screenshot_type,
        )

        if key not in screenshot_map:
            screenshot_map[key] = screenshot

    comparisons = []

    for page in pages:

        comparisons.append({
            "page_path": page,

            "before": screenshot_map.get(
                (page, "before")
            ),

            "after": screenshot_map.get(
                (page, "after")
            ),
        })

    # Determine whether required evidence exists.

    expected_checks = {
        (page, check_type)
        for page in pages
        for check_type in REQUIRED_CHECK_TYPES
    }

    actual_checks = {
        (check.page_path, check.check_type)
        for check in checks
    }

    checks_complete = (
        bool(pages)
        and expected_checks == actual_checks
        and len(checks) == len(expected_checks)
    )

    screenshots_complete = (
        bool(comparisons)
        and all(
            item["before"] and item["after"]
            for item in comparisons
        )
    )

    evidence_complete = (
        checks_complete
        and screenshots_complete
    )

    all_checks_passed = (
        checks_complete
        and counts.get("passed", 0) == len(checks)
    )

    can_generate_preview = (
        reviewer_permission and preview_run_allowed(run)
    )

    client_messages = []
    review_audit = None
    deployment = None
    live_check = None
    can_verify_live = False
    can_merge = False
    merge_error = None
    approval_token = None
    approval_error = None
    failed_checks = []
    if review_mode:
        client_messages = EmailMessage.objects.filter(
            workspace=request.workspace,
            thread__workspace=request.workspace,
            thread__change_request=change_request,
            mailbox_id=models.F("thread__mailbox_id"),
            mailbox__workspace=request.workspace,
        ).order_by("created_at", "id")

        if final_review:
            review_audit = ToolCallLog.objects.filter(
                workspace=request.workspace, ai_run=run,
                tool_name="reviewer_sent_back" if historical_send_back else "reviewer_approval",
                status="success", arguments__review_id=final_review.pk,
            ).first()
            if final_review.decision == "approved":
                deployment = Deployment.objects.filter(
                    workspace=request.workspace, change_request=change_request,
                    site_id=change_request.site_id, ai_run=run, deployment_type="deployment",
                ).first()
                if deployment:
                    live_check = ToolCallLog.objects.filter(
                        workspace=request.workspace, ai_run=run, tool_name=LIVE_AUDIT,
                        arguments__deployment_id=deployment.pk,
                    ).order_by("-id").first()
                    can_verify_live = (
                        deployment.status == change_request.status == "deploying"
                        and deployment.approved_by_id == request.user.pk
                        and has_permission(request.membership, "approve_deployment")
                        and ToolCallLog.objects.filter(
                            workspace=request.workspace, ai_run=run, tool_name="reviewer_merge_result",
                            status="success", arguments__deployment_id=deployment.pk,
                            arguments__merge_commit_sha=deployment.deployed_commit_sha,
                        ).exists()
                    )
                if not deployment:
                    try:
                        verified_approval(run, request.user)
                        check_merge_reservation(run)
                    except MergeError as exc:
                        merge_error = str(exc)
                    else:
                        can_merge = True
        elif is_reviewable:
            try:
                _, evidence = approval_evidence(
                    run, checks,
                    [shot for item in comparisons for shot in (item["before"], item["after"]) if shot],
                    file_changes,
                )
            except ApprovalError as exc:
                approval_error = str(exc)
            else:
                approval_token = sign_review(evidence, run, request.user.pk)
                failed_checks = [check for check in checks if check.status == "failed"]

    # Construct the expected GitHub PR URL
    # instead of trusting an arbitrary URL.

    site = change_request.site

    pr_url = ""

    if run.pull_request_number:

        expected_url = (
            f"https://github.com/"
            f"{site.github_owner}/"
            f"{site.github_repo}/pull/"
            f"{run.pull_request_number}"
        )

        if run.pull_request_url == expected_url:
            pr_url = expected_url

    return render(
        request,
        "core/validation_detail.html",
        {
            "workspace": request.workspace,
            "membership": request.membership,

            "run": run,
            "change_request": change_request,
            "plan": plan,

            "planned_changes": json.dumps(
                plan.planned_changes,
                indent=2,
                ensure_ascii=False,
            ),

            "validation_attempt": validation_attempt,

            "checks": checks,
            "initial_failed_checks": initial_failed_checks,
            "total_checks": len(checks),

            "passed_count": counts.get("passed", 0),
            "failed_count": counts.get("failed", 0),
            "warning_count": counts.get("warning", 0),
            "error_count": counts.get("error", 0),

            "file_changes": file_changes,
            "comparisons": comparisons,

            "evidence_complete": evidence_complete,
            "all_checks_passed": all_checks_passed,
            "can_generate_preview": can_generate_preview,
            "pr_url": pr_url,
            "review_mode": review_mode,
            "client_messages": client_messages,
            "ready_notification": ready_notification_status(change_request, run),
            "live_notification": live_notification_status(change_request, run),
            "final_review": final_review,
            "approval_audit": review_audit if not historical_send_back else None,
            "deployment": deployment,
            "live_check": live_check,
            "can_verify_live": can_verify_live,
            "can_merge": can_merge,
            "merge_error": merge_error,
            "send_back_audit": review_audit if historical_send_back else None,
            "can_approve": has_permission(request.membership, "approve_deployment"),
            "can_send_back": has_permission(request.membership, "send_back_changes"),
            "is_latest_run": is_latest_run,
            "approval_token": approval_token,
            "approval_error": approval_error,
            "failed_checks": failed_checks,
            "review_comment_limit": REVIEW_COMMENT_LIMIT,
            "can_open_review": can_open_review,
            "security_blocked": security_blocked,
            "unverified_outcome": unverified_outcome,
            "review_blocked": review_blocked,
            "repair_failure": repair_failure,
        },
    )


@transaction.non_atomic_requests
@permission_required("approve_deployment")
@require_POST
@csrf_protect
@never_cache
def approve_review(request, run_id):
    run = get_object_or_404(authorized_runs(request.workspace), pk=run_id)
    try:
        approve_run(
            run=run, reviewer=request.user,
            token=request.POST.get("review_token", ""),
            comment=request.POST.get("comment", ""),
        )
    except ApprovalError as exc:
        messages.error(request, str(exc))
    else:
        try:
            merge_approved_run(run, request.user)
        except MergeError as exc:
            messages.error(request, f"Approval recorded. {exc}")
        else:
            messages.success(request, "GitHub merge verified. Website verification is pending.")
    return redirect("review_detail", run_id=run.pk)


@permission_required("send_back_changes")
@require_POST
@csrf_protect
@never_cache
@transaction.atomic
def send_back_review(request, run_id):
    run = get_object_or_404(authorized_runs(request.workspace), pk=run_id)
    requires_plan_revision = request.POST.get("requires_plan_revision") == "on"
    try:
        send_back_run(
            run=run, reviewer=request.user, token=request.POST.get("review_token", ""),
            comment=request.POST.get("comment", ""),
            requires_plan_revision=requires_plan_revision,
        )
    except ApprovalError as exc:
        messages.error(request, str(exc))
        return redirect("validation_detail", run_id=run.pk)

    if requires_plan_revision:
        messages.success(request, "Sent Back recorded. Fresh Editor plan approval is required.")
    else:
        try:
            start_ai_run(
                run.workspace_id, run.change_request_id, run.change_plan.approved_by_id,
                publish=True, queued=True,
            )
        except AIExecutionError as exc:
            messages.warning(request, f"Sent Back recorded. Retry could not be queued. {exc}")
        else:
            messages.success(request, "Sent Back recorded and AI retry queued.")
    return redirect("review_detail", run_id=run.pk)


@transaction.non_atomic_requests
@permission_required("rollback_changes")
@require_POST
@csrf_protect
@never_cache
def rollback_deployment(request, deployment_id):
    deployment = get_object_or_404(
        scoped_deployments(request.workspace), pk=deployment_id, deployment_type="deployment",
    )
    try:
        rollback_change(
            deployment, request.user, request.POST.get("reason", ""),
            confirmed=request.POST.get("confirm_rollback") == "yes",
        )
    except MergeError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, "Rollback merged. Check the live website to verify the reversal.")
    return redirect("request_detail", request_id=deployment.change_request_id)


@transaction.non_atomic_requests
@permission_required("approve_deployment")
@require_POST
@csrf_protect
@never_cache
def merge_approved_review(request, run_id):
    run = get_object_or_404(authorized_runs(request.workspace), pk=run_id)
    try:
        merge_approved_run(run, request.user)
    except MergeError as exc:
        messages.error(request, str(exc))
        return redirect("validation_detail", run_id=run.pk)

    messages.success(request, "GitHub merge verified. Website verification is pending.")
    return redirect("review_detail", run_id=run.pk)


@transaction.non_atomic_requests
@permission_required("approve_deployment")
@require_POST
@csrf_protect
@never_cache
def verify_deployment(request, deployment_id):
    deployment = get_object_or_404(
        Deployment.objects.select_related("site", "change_request", "ai_run", "ai_run__change_plan"),
        pk=deployment_id,
        workspace=request.workspace,
        site__workspace=request.workspace,
        change_request__workspace=request.workspace,
        ai_run__workspace=request.workspace,
        change_request__site_id=models.F("site_id"),
        ai_run__change_request_id=models.F("change_request_id"),
    )
    try:
        verifier = verify_live_rollback if deployment.deployment_type == "rollback" else verify_live_deployment
        message = verifier(deployment, request.user)
    except MergeError as exc:
        messages.error(request, str(exc))
    else:
        messages.info(request, message)
    if deployment.deployment_type == "rollback":
        return redirect("request_detail", request_id=deployment.change_request_id)
    return redirect("review_detail", run_id=deployment.ai_run_id)


# ==========================================
# Protected screenshot access
# ==========================================

@permission_required("view_requests")
@require_safe
@never_cache
def serve_screenshot(request, screenshot_id):

    screenshot = get_object_or_404(
        Screenshot.objects.select_related(
            "ai_run"
        ).filter(
            workspace=request.workspace,
            ai_run__in=authorized_runs(
                request.workspace
            ),
        ),
        pk=screenshot_id,
    )

    file_path = get_screenshot_file(screenshot)

    try:

        image_file = file_path.open("rb")

    except OSError:

        raise Http404(
            "Screenshot unavailable."
        ) from None

    # Verify the PNG signature.

    if image_file.read(8) != b"\x89PNG\r\n\x1a\n":

        image_file.close()

        raise Http404("Invalid screenshot file.")

    image_file.seek(0)

    response = FileResponse(
        image_file,
        content_type="image/png",
    )

    response["X-Content-Type-Options"] = "nosniff"

    response["Cache-Control"] = "private, no-store"

    response["Cross-Origin-Resource-Policy"] = "same-origin"

    return response
