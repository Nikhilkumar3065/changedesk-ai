import hashlib
import json
from pathlib import Path

from django.conf import settings
from django.core import signing
from django.core.exceptions import PermissionDenied
from django.core.serializers.json import DjangoJSONEncoder
from django.db import IntegrityError, transaction

from core.encryption import CredentialEncryptionError
from core.models import (
    AIRun, ChangePlan, ChangeRequest, CheckResult, ClientSite, FileChange,
    Review, Screenshot, ToolCallLog, WorkspaceMember,
)
from core.permissions import has_permission
from core.services.github_service import GitHubSecurityError, GitHubServiceError
from core.services.screenshot_service import VIEWPORT_HEIGHT, VIEWPORT_WIDTH
from core.services.validation_context import build_validation_context, preview_run_allowed
from core.services.validation_service import get_validation_pages
from core.services.validation_status import verify_screenshot_files
from core.services.validation_workflow import verify_check_records, verify_screenshot_records


REVIEW_SALT = "changedesk.reviewer-approval.v1"
REVIEW_MAX_AGE = 3600
# Review.comment is a TextField without a model length limit.
REVIEW_COMMENT_LIMIT = 4000


class ApprovalError(Exception):
    pass


def approval_evidence(run, checks, screenshots, files):
    request = run.change_request
    plan = run.change_plan
    site = request.site
    if (
        request.workspace_id != run.workspace_id
        or site.workspace_id != run.workspace_id
        or not site.is_active
        or plan.workspace_id != run.workspace_id
        or plan.change_request_id != request.pk
        or plan.status != "approved"
        or not plan.approved_by_id
        or not plan.approved_at
        or not plan.target_files
        or plan.pk != ChangePlan.objects.filter(
            workspace_id=run.workspace_id, change_request=request,
        ).latest("version_number").pk
        or run.status not in {"completed", "needs_human"}
        or not preview_run_allowed(run)
    ):
        raise ApprovalError("This run is no longer eligible for approval.")

    context = {
        "workspace_id": run.workspace_id,
        "request_id": request.pk,
        "run_id": run.pk,
        "site_id": site.pk,
        "owner": site.github_owner,
        "repository": site.github_repo,
        "base_branch": site.github_branch,
        "ai_branch": run.branch_name,
        "base_commit_sha": run.base_commit_sha,
        "head_commit_sha": run.head_commit_sha,
        "pull_request_number": run.pull_request_number,
        "pull_request_url": run.pull_request_url,
        "target_pages": plan.target_pages,
        "changed_files": sorted(file.file_path for file in files),
    }
    if (
        set(context["changed_files"]) != set(plan.target_files)
        or any(file.change_type != "modified" for file in files)
    ):
        raise ApprovalError("The recorded changes do not match the approved plan.")

    pages = get_validation_pages(context)
    if not pages or not checks:
        raise ApprovalError("Required HTML validation evidence is missing.")

    attempt = checks[0].attempt_number
    try:
        verify_check_records(context, checks, pages, attempt)
        verify_screenshot_records(context, screenshots, pages)
        verify_screenshot_files(screenshots)
        images = []
        for screenshot in sorted(screenshots, key=lambda item: item.pk):
            with (Path(settings.BASE_DIR) / screenshot.storage_path).open("rb") as image:
                images.append((screenshot.pk, hashlib.file_digest(image, "sha256").hexdigest()))
    except (GitHubSecurityError, GitHubServiceError, OSError) as exc:
        raise ApprovalError("Required validation or screenshot evidence is unavailable.") from exc

    failed = sorted(check.pk for check in checks if check.status == "failed")
    override = run.status == "needs_human"
    if (
        any(check.status not in {"failed", "passed"} for check in checks)
        or override != bool(failed)
    ):
        raise ApprovalError("The current check results cannot be approved.")

    logs = ToolCallLog.objects.filter(workspace_id=run.workspace_id, ai_run=run)
    finalization = logs.filter(tool_name="validation_finalization").order_by("-id").first()
    if (
        not finalization
        or finalization.status != "success"
        or finalization.result_summary != run.termination_reason
        or not isinstance(finalization.arguments, dict)
        or finalization.arguments.get("validation_attempt") != attempt
        or finalization.arguments.get("head_commit_sha") != run.head_commit_sha
    ):
        raise ApprovalError("The current validation attempt was not verified at finalization.")

    # Finalization requires an allowed repair skip when checks fail without
    # a repair attempt. An attempted repair also needs matching revalidation.
    repair = logs.filter(tool_name="automatic_repair").order_by("-id").first()
    repair_commit_id = None
    if run.auto_fix_attempted:
        expected_result = (
            "Validation issues remain after repair." if override else "Repair validation passed."
        )
        if (
            not repair or repair.result_summary != expected_result
            or repair.pk >= finalization.pk
            or repair.status != ("failed" if override else "success")
            or not isinstance(repair.arguments, dict)
            or repair.arguments.get("validation_attempt") != attempt
            or repair.arguments.get("head_commit_sha") != run.head_commit_sha
        ):
            raise ApprovalError("The repair outcome could not be verified.")
        repair_commit_id = logs.filter(
            tool_name="repair_commit", status="success", id__lt=repair.pk,
            arguments__new_head=run.head_commit_sha,
        ).order_by("-id").values_list("id", flat=True).first()
        if repair_commit_id is None:
            raise ApprovalError("The repair commit could not be verified.")
    elif repair:
        raise ApprovalError("The repair outcome could not be verified.")

    evidence = {
        "validation_attempt": attempt,
        "validation_finalization_id": finalization.pk,
        "repair_validation_id": repair.pk if repair else None,
        "repair_commit_id": repair_commit_id,
        "check_ids": sorted(check.pk for check in checks),
        "failed_check_ids": failed,
        "screenshots": images,
        "failed_check_override": override,
        "change_plan_id": plan.pk,
    }
    reviewed_content = {
        "context": context,
        "evidence": evidence,
        "request": (request.title, request.description, request.status),
        "run": (run.status, run.termination_reason, run.attempt_number),
        "plan": (
            plan.version_number, plan.summary, plan.target_files, plan.planned_changes,
            plan.approved_by_id, plan.approved_at,
        ),
        "checks": [
            (check.pk, check.page_path, check.check_type, check.status, check.details)
            for check in sorted(checks, key=lambda item: item.pk)
        ],
        "screenshots": [
            (shot.pk, shot.page_path, shot.screenshot_type, shot.commit_sha, shot.storage_path)
            for shot in sorted(screenshots, key=lambda item: item.pk)
        ],
        "files": [
            (file.pk, file.file_path, file.diff_content, file.additions, file.deletions)
            for file in files
        ],
    }
    evidence["sha256"] = hashlib.sha256(
        json.dumps(reviewed_content, cls=DjangoJSONEncoder, sort_keys=True).encode()
    ).hexdigest()
    return context, evidence


def sign_review(evidence, run, reviewer_id):
    return signing.dumps(
        [run.workspace_id, run.pk, reviewer_id, evidence["sha256"]], salt=REVIEW_SALT,
    )


def current_approval_evidence(run):
    scope = {"workspace_id": run.workspace_id, "ai_run": run}
    files = list(FileChange.objects.filter(**scope).order_by("file_path"))
    checks = CheckResult.objects.filter(**scope, details__commit_sha=run.head_commit_sha)
    latest = checks.order_by("-attempt_number", "-id").first()
    checks = list(checks.filter(attempt_number=latest.attempt_number)) if latest else []

    candidates = Screenshot.objects.filter(
        **scope, viewport_width=VIEWPORT_WIDTH, viewport_height=VIEWPORT_HEIGHT,
    ).order_by("-id")
    screenshots = {}
    pages = get_validation_pages({
        "target_pages": run.change_plan.target_pages,
        "changed_files": [file.file_path for file in files],
    })
    for screenshot in candidates:
        expected_commit = {
            "before": run.base_commit_sha,
            "after": run.head_commit_sha,
        }.get(screenshot.screenshot_type)
        if screenshot.page_path in pages and screenshot.commit_sha == expected_commit:
            screenshots.setdefault((screenshot.page_path, screenshot.screenshot_type), screenshot)
    return approval_evidence(run, checks, list(screenshots.values()), files)


def plan_digest(plan):
    snapshot = [
        plan.pk, plan.version_number, plan.approved_by_id, plan.approved_at,
        plan.summary, plan.target_pages, plan.target_files, plan.planned_changes,
    ]
    return hashlib.sha256(json.dumps(snapshot, cls=DjangoJSONEncoder, sort_keys=True).encode()).hexdigest()


def sent_back_source(request, run):
    review = Review.objects.filter(
        workspace_id=request.workspace_id, change_request=request, ai_run=run,
        decision="sent_back",
    ).first()
    if not review or not review.comment.strip():
        return None, None
    audit = ToolCallLog.objects.filter(
        workspace_id=request.workspace_id, ai_run=run, tool_name="reviewer_sent_back",
        status="success", arguments__review_id=review.pk, arguments__decision="sent_back",
    ).first()
    return review, audit


def approve_run(*, run, reviewer, token, comment):
    _record_review(run=run, reviewer=reviewer, token=token, comment=comment, decision="approved")


def send_back_run(*, run, reviewer, token, comment, requires_plan_revision=False):
    _record_review(
        run=run, reviewer=reviewer, token=token, comment=comment, decision="sent_back",
        requires_plan_revision=requires_plan_revision,
    )


def _record_review(*, run, reviewer, token, comment, decision, requires_plan_revision=False):
    workspace_id = run.workspace_id
    members = WorkspaceMember.objects.filter(workspace_id=workspace_id, user=reviewer)
    sending_back = decision == "sent_back"
    decision_permission = "send_back_changes" if sending_back else "approve_deployment"

    def verify_reviewer(membership):
        if not reviewer.is_active or not all(
            has_permission(membership, permission)
            for permission in ("review_changes", decision_permission)
        ):
            raise PermissionDenied

    verify_reviewer(members.first())
    if Review.objects.filter(ai_run=run).exists():
        raise ApprovalError("A final review has already been recorded for this run.")

    try:
        signed = signing.loads(token, salt=REVIEW_SALT, max_age=REVIEW_MAX_AGE)
    except (signing.BadSignature, ValueError) as exc:
        raise ApprovalError("Reopen the Reviewer page and review the current evidence.") from exc

    context, evidence = current_approval_evidence(run)
    if signed != [workspace_id, run.pk, reviewer.pk, evidence["sha256"]]:
        raise ApprovalError("Review evidence changed. Reopen the Reviewer page.")

    if len(comment) > REVIEW_COMMENT_LIMIT or "\x00" in comment:
        raise ApprovalError("Enter a valid comment within the displayed character limit.")
    comment = comment.strip()
    if sending_back and not comment:
        raise ApprovalError("Enter feedback explaining what needs to change.")
    if not sending_back and evidence["failed_check_override"] and not any(char.isalnum() for char in comment):
        raise ApprovalError("Enter a reason for approving the failed checks.")

    # GitHub is checked before taking database locks. Recheck the exact
    # locally reviewed identity under locks before persisting the decision.
    try:
        verified = build_validation_context(workspace_id, run.pk, for_preview=True)
    except (CredentialEncryptionError, GitHubSecurityError, GitHubServiceError, ValueError) as exc:
        raise ApprovalError("The current GitHub pull request could not be verified.") from exc
    if any(verified.get(key) != value for key, value in context.items()):
        raise ApprovalError("The verified pull request differs from the reviewed evidence.")

    try:
        with transaction.atomic():
            site = ClientSite.objects.select_for_update().get(pk=context["site_id"], workspace_id=workspace_id)
            request = ChangeRequest.objects.select_for_update().get(
                pk=context["request_id"], workspace_id=workspace_id, site=site,
            )
            locked_run = AIRun.objects.select_for_update().get(
                pk=run.pk, workspace_id=workspace_id, change_request=request,
            )
            locked_run.change_request = request
            request.site = site
            locked_run.change_plan = ChangePlan.objects.select_for_update().get(
                pk=locked_run.change_plan_id, workspace_id=workspace_id, change_request=request,
            )
            verify_reviewer(members.select_for_update().first())
            if Review.objects.filter(ai_run=locked_run).exists():
                raise ApprovalError("A final review has already been recorded for this run.")
            locked_context, locked_evidence = current_approval_evidence(locked_run)
            if (locked_context, locked_evidence) != (context, evidence):
                raise ApprovalError("Review evidence changed. Reopen the Reviewer page.")

            review = Review.objects.create(
                workspace_id=workspace_id, change_request=request, ai_run=locked_run,
                reviewer=reviewer, decision=decision, comment=comment,
            )
            if sending_back:
                request.status = "sent_back"
                request.save(update_fields=["status", "updated_at"])

            decision_data = (
                {
                    "feedback": comment,
                    "requires_plan_revision": requires_plan_revision,
                    "target_pages": locked_run.change_plan.target_pages,
                    "approved_plan_sha256": plan_digest(locked_run.change_plan),
                    "previous_diff_sha256": diff_digest(FileChange.objects.filter(
                        workspace_id=workspace_id, ai_run=locked_run,
                    ).order_by("file_path")),
                }
                if sending_back else
                {"override_reason": comment if evidence["failed_check_override"] else ""}
            )
            ToolCallLog.objects.create(
                workspace_id=workspace_id, ai_run=locked_run,
                tool_name="reviewer_sent_back" if sending_back else "reviewer_approval",
                status="success",
                arguments={
                    **{key: value for key, value in context.items() if key != "target_pages"},
                    **evidence,
                    "review_id": review.pk,
                    "reviewer_id": reviewer.pk,
                    "reviewer": reviewer.get_username(),
                    "reviewed_at": review.reviewed_at.isoformat(),
                    "decision": review.decision,
                    **decision_data,
                    **({"failed_check_override": False} if sending_back else {}),
                },
                result_summary=(
                    "Sent back for a revised Editor-approved plan." if requires_plan_revision else
                    "Sent back for AI retry." if sending_back else
                    "Approved with failed-check override."
                    if evidence["failed_check_override"] else "Approved after validation passed."
                ),
            )
    except (ClientSite.DoesNotExist, ChangeRequest.DoesNotExist, AIRun.DoesNotExist, ChangePlan.DoesNotExist) as exc:
        raise ApprovalError("Review context changed. Reopen the Reviewer page.") from exc
    except IntegrityError as exc:
        if Review.objects.filter(ai_run=run).exists():
            raise ApprovalError("A final review has already been recorded for this run.") from exc
        raise ApprovalError("Send Back could not be recorded." if sending_back else "Approval could not be recorded.") from exc


def diff_digest(files):
    patches = [(file.file_path, file.change_type, file.diff_content) for file in files]
    return hashlib.sha256(json.dumps(patches).encode()).hexdigest()
