"""Run committed workflow work using existing run and audit records."""
from django.db import connection, transaction
from django.db.models import Exists, F, Max, OuterRef, Q
from django.utils import timezone

from core.models import AIRun, ChangeRequest, CheckResult, ClientSite, Deployment, HealthScan, Mailbox, ToolCallLog
from core.services.ai_service import execute_reserved_ai_run
from core.services.clarification_service import process_clarification_reply, send_clarification
from core.services.email_service import is_website_change_email, sync_mailbox
from core.services.github_service import GitHubSecurityError
from core.services.health_service import (
    HEALTH_SCAN_INTERVAL, HealthScanError, execute_health_scan, reserve_health_scan,
)
from core.services.identification_service import identify_request
from core.services.notification_service import (
    NotificationError, notification_messages, send_live_notification, send_ready_notification, send_received_notification,
)
from core.services.planning_service import generate_change_plan
from core.services.validation_status import run_final_validation

QUEUED = "workflow_queued"
CLAIMED = "workflow_claimed"
VALIDATING = "workflow_validating"
WORKER_LOCK = 1951127301


def workflow_runs():
    queued = ToolCallLog.objects.filter(workspace_id=OuterRef("workspace_id"), ai_run_id=OuterRef("pk"),
                                        tool_name=QUEUED, status="success")
    return AIRun.objects.filter(
        Exists(queued), change_request__workspace_id=F("workspace_id"),
        change_request__site__workspace_id=F("workspace_id"), change_plan__workspace_id=F("workspace_id"),
        change_plan__change_request_id=F("change_request_id"),
    )


def log(run, name, summary, *, status="success", **arguments):
    ToolCallLog.objects.create(
        workspace_id=run.workspace_id, ai_run=run, tool_name=name,
        result_summary=summary, status=status, arguments=arguments,
    )


def configured_worker_connections():
    """Production workers require PostgreSQL session locks, including via a session pooler."""
    return connection.vendor == "postgresql"


@transaction.atomic
def claim_execution(*, workspace_id=None, request_id=None):
    runs = workflow_runs().filter(status="pending")
    if workspace_id is not None or request_id is not None:
        runs = runs.filter(workspace_id=workspace_id, change_request_id=request_id)
    run = runs.select_for_update(of=("self",), skip_locked=True).order_by("pk").first()
    if not run:
        return None
    editor_id = run.tool_calls.get(workspace_id=run.workspace_id, tool_name=QUEUED).arguments["editor_id"]
    if run.change_request.status != "ai_building":
        stop_run(run, "invalid_queued_state", "Queued execution no longer matches the request status.")
        return None
    run.status = "running"
    run.started_at = timezone.now()
    run.save(update_fields=["status", "started_at"])
    log(run, CLAIMED, "Worker claimed queued execution.")
    return run, editor_id


@transaction.atomic
def stop_run(run, reason, message, *, security=False):
    current = AIRun.objects.select_for_update().get(pk=run.pk, workspace_id=run.workspace_id)
    if current.status not in {"pending", "running", "checking"}:
        return
    current.status = "needs_human"
    current.termination_reason = reason
    current.error_message = message
    current.completed_at = timezone.now()
    current.save(update_fields=["status", "termination_reason", "error_message", "completed_at"])
    ChangeRequest.objects.filter(
        pk=run.change_request_id, workspace_id=run.workspace_id, status__in=("ai_building", "checking"),
    ).update(status="needs_human", updated_at=timezone.now())
    log(current, "workflow_stopped", message, status="blocked" if security else "failed", reason=reason)


def recover_interrupted_runs():
    # Only called with the worker session lock acquired. A running reservation
    # never goes back to pending: GitHub may have processed a write.
    for run in workflow_runs().filter(status="running").iterator():
        stop_run(run, "execution_interrupted", "Execution was interrupted. Inspect any existing branch or PR before reconciliation.")
    for run in workflow_runs().filter(status="checking", auto_fix_attempted=True).iterator():
        stop_run(run, "repair_interrupted", "Automatic repair was reserved or published. Inspect its evidence before reconciliation.")


def process_execution(*, workspace_id=None, request_id=None):
    claimed = claim_execution(workspace_id=workspace_id, request_id=request_id)
    if claimed:
        run, editor_id = claimed
        execute_reserved_ai_run(run, editor_id, publish=True)
        return run.pk
    return None


def schedule_health_scans(*, after_site_id=0, limit=10):
    """Consider a bounded batch of due sites and return the next cursor."""
    scans = HealthScan.objects.filter(site_id=OuterRef("pk"))
    active = scans.filter(status__in=("pending", "running"))
    recent = scans.filter(
        workspace_id=OuterRef("workspace_id"), status__in=("completed", "failed"),
        completed_at__gt=timezone.now() - HEALTH_SCAN_INTERVAL,
    )
    sites = list(ClientSite.objects.filter(
        ~Exists(active), ~Exists(recent), pk__gt=after_site_id, is_active=True,
    ).order_by("pk").values_list("pk", "workspace_id")[:limit])
    for site_id, workspace_id in sites:
        try:
            reserve_health_scan(workspace_id, site_id, trigger_type="scheduled")
        except HealthScanError:
            # Authorization may be unavailable, or another reservation may have won.
            continue
    return sites[-1][0] if len(sites) == limit else 0


def process_health_scan():
    """Process at most one pending scan, with the same claim for either trigger."""
    pending = HealthScan.objects.filter(
        status="pending", workspace_id=F("site__workspace_id"),
    ).order_by("pk").values_list("pk", "workspace_id").first()
    if pending:
        scan_id, workspace_id = pending
        try:
            execute_health_scan(workspace_id, scan_id)
        except HealthScanError:
            # Execution records failures. A competing claim already owns its scan.
            pass


def process_validation(*, workspace_id=None, run_id=None):
    runs = workflow_runs().filter(
        status="checking", change_request__status="checking", auto_fix_attempted=False,
        termination_reason="pull_request_created",
    )
    if workspace_id is not None or run_id is not None:
        runs = runs.filter(workspace_id=workspace_id, pk=run_id)
    run = runs.order_by("pk").first()
    if not run:
        return
    # Reuse existing evidence without overwriting any previous check rows.
    previous = CheckResult.objects.filter(workspace_id=run.workspace_id, ai_run=run).aggregate(
        last=Max("attempt_number"),
    )["last"]
    attempt = (previous or 0) + 1
    log(run, VALIDATING, "Worker started validation of the published PR.", attempt_number=attempt)
    try:
        run_final_validation(run.workspace_id, run.pk, attempt_number=attempt)
    except GitHubSecurityError:
        stop_run(run, "security_violation", "Validation authorization failed. Inspect the run and PR.", security=True)
    except Exception:
        stop_run(run, "validation_interrupted", "Validation did not complete. Inspect existing evidence before reconciliation.")


def process_notifications(limit=10):
    for stage, sender in (("ready", send_ready_notification), ("live", send_live_notification)):
        processed = ToolCallLog.objects.filter(
            workspace_id=OuterRef("workspace_id"), ai_run_id=OuterRef("ai_run_id"),
            tool_name=f"workflow_{stage}_processed",
        )
        due = ToolCallLog.objects.filter(
            ~Exists(processed), tool_name=f"workflow_{stage}_due", status="success",
            ai_run__workspace_id=F("workspace_id"),
        ).select_related("ai_run").order_by("pk")[:limit]
        for item in due:
            target = item.ai_run_id if stage == "ready" else item.arguments["deployment_id"]
            state = "ineligible"
            if stage == "ready":
                matches = item.arguments["head_commit_sha"] == item.ai_run.head_commit_sha
            else:
                matches = Deployment.objects.filter(
                    pk=target, workspace_id=item.workspace_id, ai_run_id=item.ai_run_id,
                    deployed_commit_sha=item.arguments["deployed_commit_sha"], deployment_type="deployment",
                ).exists()
            if matches:
                try:
                    state = sender(item.workspace_id, target)
                except NotificationError:
                    state = "requires_attention"
            log(
                item.ai_run, f"workflow_{stage}_processed", "Automatic notification processing finished.",
                status="success" if state in {"sent", "already_exists"} else "failed", outcome=state,
            )


def process_inboxes(report, *, stop=lambda: False, positions=None):
    if positions is None:
        positions = {}
    mailboxes = Mailbox.objects.filter(is_active=True, connection_status="connected").exclude(
        encrypted_app_password="",
    ).order_by("pk")
    for mailbox in mailboxes.iterator():
        if stop():
            return
        try:
            sync_mailbox(mailbox, batch_size=5, max_seconds=60, website_only=True)
        except Exception:
            report(f"Inbox {mailbox.pk} could not be synchronized.")
        requests = ChangeRequest.objects.filter(
            workspace_id=mailbox.workspace_id, source="email", email_threads__mailbox=mailbox,
            email_threads__workspace_id=mailbox.workspace_id,
        ).filter(Q(status="plan_pending") | Q(status="clarification_required")).distinct().order_by("pk")
        batch = list(requests.filter(pk__gt=positions.get(mailbox.pk, 0))[:5])
        if not batch:
            positions[mailbox.pk] = 0
            continue
        for change in batch:
            if stop():
                return
            positions[mailbox.pk] = change.pk
            if not is_website_change_email({"subject": change.title, "body": change.description}):
                continue
            try:
                if not notification_messages(change, "received").exists():
                    try:
                        send_received_notification(change)
                    except NotificationError:
                        report(f"Email request {change.pk} acknowledgement needs attention.")
                if change.status == "clarification_required":
                    if not process_clarification_reply(change):
                        send_clarification(change)
                        continue
                    change.refresh_from_db()
                if not change.site_id or not change.target_page:
                    identify_request(change)
                    change.refresh_from_db()
                if change.status == "clarification_required":
                    send_clarification(change)
                elif change.status == "plan_pending":
                    plan = generate_change_plan(change)
                    if plan is None:
                        change.refresh_from_db()
                        send_clarification(change)
            except Exception:
                report(f"Email request {change.pk} needs attention.")
