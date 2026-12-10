"""Process durable inbox, planning, execution, validation, and notification work."""
from django.db import connection, transaction
from django.db.models import Exists, F, Max, OuterRef
from django.utils import timezone

from core.models import (
    AIRun, ChangeRequest, CheckResult, ClientSite, Deployment, EmailMessage, HealthScan, Mailbox, ToolCallLog,
    WebWorkflowJob, WorkspaceMember,
)
from core.permissions import has_permission
from core.services.ai_service import execute_reserved_ai_run
from core.services.clarification_service import process_clarification_reply, send_clarification
from core.services.email_service import sync_mailbox
from core.services.github_service import GitHubSecurityError
from core.services.health_service import (
    HEALTH_SCAN_INTERVAL, HealthScanError, execute_health_scan, reserve_health_scan,
)
from core.services.identification_service import identify_request
from core.services.notification_service import (
    NotificationError, notification_messages, send_live_notification, send_ready_notification, send_received_notification,
    send_refusal_notification,
)
from core.services.planning_service import generate_change_plan
from core.services.request_security import refusal_reason, refused_request_reason
from core.services.validation_status import run_final_validation

QUEUED = "workflow_queued"
CLAIMED = "workflow_claimed"
VALIDATING = "workflow_validating"
WORKER_LOCK = 1951127301


def latest_plan_job(change):
    return WebWorkflowJob.objects.filter(
        workspace_id=change.workspace_id, change_request=change,
    ).order_by("-pk").first()


def latest_workflow_run(change):
    return change.ai_runs.filter(
        workspace_id=change.workspace_id, change_plan__workspace_id=change.workspace_id,
        change_plan__change_request=change,
    ).order_by("-attempt_number", "-pk").first()


def request_workflow_progress(change, run, job):
    notification_pending = False
    if run and change.source == "email" and change.status in {"needs_human_review", "live"}:
        stage = "live" if change.status == "live" else "ready"
        due, processed = f"workflow_{stage}_due", f"workflow_{stage}_processed"
        events = set(run.tool_calls.filter(
            workspace_id=change.workspace_id, tool_name__in=(due, processed),
        ).values_list("tool_name", flat=True))
        notification_pending = due in events and processed not in events
    version = f"{change.status}:{run.pk if run else ''}:{run.status if run else ''}:{notification_pending}:{job.status if job else ''}"
    return {
        "workflow_version": version,
        "workflow_active": (
            notification_pending or bool(run and run.status in {"pending", "running", "checking"})
            or bool(job and job.status in WebWorkflowJob.ACTIVE)
        ),
    }


def workflow_runs(*, web_only=False):
    queued = ToolCallLog.objects.filter(workspace_id=OuterRef("workspace_id"), ai_run_id=OuterRef("pk"),
                                        tool_name=QUEUED, status="success")
    if web_only:
        queued = queued.filter(arguments__web_authorized=True)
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
def claim_execution(*, workspace_id=None, request_id=None, web_only=False):
    runs = workflow_runs(web_only=web_only).filter(status="pending")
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


def recover_interrupted_runs(*, web_only=False):
    # Only called with the worker session lock acquired. A running reservation
    # never goes back to pending: GitHub may have processed a write.
    for run in workflow_runs(web_only=web_only).filter(status="running").iterator():
        stop_run(run, "execution_interrupted", "Execution was interrupted. Inspect any existing branch or PR before reconciliation.")
    for run in workflow_runs(web_only=web_only).filter(status="checking", auto_fix_attempted=True).iterator():
        stop_run(run, "repair_interrupted", "Automatic repair was reserved or published. Inspect its evidence before reconciliation.")


def process_execution(*, workspace_id=None, request_id=None, web_only=False):
    claimed = claim_execution(workspace_id=workspace_id, request_id=request_id, web_only=web_only)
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


def process_validation(*, workspace_id=None, run_id=None, web_only=False):
    runs = workflow_runs(web_only=web_only).filter(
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
            change = item.ai_run.change_request
            if change.source != "email":
                log(
                    item.ai_run, f"workflow_{stage}_processed",
                    "Client notification skipped for a form request.", outcome="not_applicable",
                )
                continue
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


def connected_mailboxes():
    return Mailbox.objects.filter(is_active=True, connection_status="connected").exclude(
        encrypted_app_password="",
    )


def process_mailbox(mailbox, report, *, manual=False):
    errors = False
    summary = {}
    try:
        summary = sync_mailbox(
            mailbox, batch_size=50 if manual else 5, max_seconds=60, website_only=True, workflow=True,
        )
    except Exception:
        errors = True
        report(f"Inbox {mailbox.pk} could not be synchronized.")

    states = ("pending", "failed") if manual else ("pending",)
    incoming = EmailMessage.objects.filter(
        workspace_id=mailbox.workspace_id, mailbox=mailbox, direction="incoming",
        workflow_state__in=states, thread__mailbox=mailbox, thread__workspace_id=mailbox.workspace_id,
        thread__change_request__workspace_id=mailbox.workspace_id, thread__change_request__source="email",
    ).order_by("pk").select_related("thread__change_request")
    for email in incoming[:50 if manual else 5]:
        change = email.thread.change_request
        try:
            process_intake(change, email)
        except Exception:
            errors = True
            report(f"Email request {change.pk} needs attention.")
            email.workflow_state = "failed"
        else:
            email.workflow_state = ""
        email.save(update_fields=["workflow_state"])

    if errors:
        return "failed", "Inbox processing needs attention. Check the mailbox connection and try Sync Inbox again."
    return "completed", (
        f"Inbox synced. Imported {summary.get('created', 0)} new request(s) "
        f"and {summary.get('reply', 0)} reply email(s)."
    )


def process_intake(change, email):
    reason = refusal_reason(email.subject, email.body, workspace_id=change.workspace_id) or refused_request_reason(change)
    if reason and change.status in {"plan_pending", "clarification_required", "cancelled"}:
        ChangeRequest.objects.filter(
            pk=change.pk, workspace_id=change.workspace_id,
            status__in=("plan_pending", "clarification_required"),
        ).update(status="cancelled", updated_at=timezone.now())
        send_refusal_notification(change, reason)
        return
    if change.status not in {"plan_pending", "clarification_required"}:
        return
    is_reply = email.notification_type == "clarification_reply"
    clarified = is_reply and email.workflow_state == "failed"
    if is_reply and change.status == "clarification_required":
        clarified = process_clarification_reply(change)
        if not clarified:
            send_clarification(change)
            return
        change.refresh_from_db()

    delivery_failed = False
    if not notification_messages(change, "received").exists():
        try:
            send_received_notification(change)
        except NotificationError:
            delivery_failed = True
    if change.status == "plan_pending" and (clarified or not change.site_id or not change.target_page):
        identify_request(change)
        change.refresh_from_db()
    if change.status == "clarification_required":
        send_clarification(change)
    if delivery_failed:
        raise NotificationError("Acknowledgement delivery could not be confirmed.")


def process_inboxes(report, *, stop=lambda: False, exclude_mailbox_id=None):
    mailboxes = connected_mailboxes().exclude(pk=exclude_mailbox_id).order_by("pk")
    for mailbox in mailboxes.iterator():
        if stop():
            return
        process_mailbox(mailbox, report)


@transaction.atomic
def claim_web_job():
    job = WebWorkflowJob.objects.select_for_update(skip_locked=True).filter(status="pending").order_by("pk").first()
    if job:
        job.status = "running"
        job.save(update_fields=["status"])
    return job


def recover_interrupted_web_jobs():
    WebWorkflowJob.objects.filter(status="running").update(
        status="failed", message="Processing was interrupted. Check the result before submitting again.",
    )


def process_web_job(report):
    job = claim_web_job()
    if not job:
        return None

    job.status = "failed"
    membership = WorkspaceMember.objects.filter(
        workspace_id=job.workspace_id, user_id=job.requested_by_id, user__is_active=True, is_active=True,
    ).first()
    try:
        if job.mailbox_id:
            mailbox = connected_mailboxes().filter(pk=job.mailbox_id, workspace_id=job.workspace_id).first()
            if not mailbox or not has_permission(membership, "manage_mailbox"):
                job.message = "Inbox synchronization authorization is no longer valid."
            else:
                job.status, job.message = process_mailbox(mailbox, report, manual=True)
        else:
            change = ChangeRequest.objects.filter(
                pk=job.change_request_id, workspace_id=job.workspace_id,
                site__workspace_id=job.workspace_id, site__is_active=True, status="plan_pending",
            ).exclude(target_page="").first()
            if not change or not has_permission(membership, "approve_plan"):
                job.message = "This request is no longer eligible for plan generation."
            else:
                plan = generate_change_plan(change)
                job.message = "Plan ready for Editor approval."
                if plan is None:
                    job.message = "Additional clarification is required."
                    if change.source == "email":
                        change.refresh_from_db()
                        send_clarification(change)
                job.status = "completed"
    except Exception:
        report(f"Web workflow job {job.pk} needs attention.")
        job.message = (
            "Could not process the inbox. Try Sync Inbox again."
            if job.mailbox_id else "Could not complete planning. Check the request status and try again."
        )
    job.save(update_fields=["status", "message"])
    return job.mailbox_id
