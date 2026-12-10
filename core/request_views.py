from django.contrib import messages
from django.http import JsonResponse
from django.shortcuts import render, redirect, get_object_or_404
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from .models import AIRun, ChangeRequest, ClientSite, ChangePlan, Deployment, ToolCallLog, WebWorkflowJob
from .permissions import has_permission, permission_required, scoped_change_requests
from .services.deployment_service import LIVE_AUDIT, MergeError
from .services.health_draft_service import (
    HealthDraftError, actionable_health_drafts, decide_health_draft, scoped_draft_findings,
)
from .services.rollback_service import (
    ROLLBACK_PREPARED, ROLLBACK_RESERVED, rollback_eligibility, scoped_deployments,
)
from .services.review_service import plan_digest, sent_back_source
from .services.ai_service import AIExecutionError, start_ai_run, validate_retry_source
from .services.notification_service import live_notification_status, ready_notification_status
from .services.workflow_service import (
    connected_mailboxes, latest_plan_job, latest_workflow_run, request_workflow_progress,
)
from .settings_views import current_mailbox
from .request_forms import ChangeRequestForm
from django.db import transaction
from django.utils import timezone

from .services.planning_service import (
    is_allowed_path,
    PlanningError,
    save_plan,
)


# ==========================================
# Create Change Request
# ==========================================

@permission_required('create_request')
@require_http_methods(['GET', 'POST'])
def create_request(request):

    workspace = request.workspace

    if request.method == 'POST':

        form = ChangeRequestForm(
            request.POST,
            workspace=workspace
        )

        if form.is_valid():

            change_request = form.save(commit=False)

            change_request.workspace = workspace

            change_request.created_by = request.user

            change_request.source = 'form'

            change_request.status = 'plan_pending'

            change_request.save()

            messages.success(
                request,
                f'Change Request #{change_request.pk} '
                'submitted successfully.'
            )

            return redirect('request_list')

    else:

        form = ChangeRequestForm(
            workspace=workspace
        )

    return render(
        request,
        'core/request_form.html',
        {
            'form': form,
            'workspace': workspace,
            'membership': request.membership,
        }
    )


# ==========================================
# Change Request Listing
# ==========================================

@permission_required('view_requests')
@require_http_methods(['GET'])
def request_list(request):

    workspace = request.workspace

    change_requests = scoped_change_requests(workspace).select_related(
        'site',
        'created_by'
    ).order_by('-created_at')

    websites = ClientSite.objects.filter(
        workspace=workspace
    ).order_by('site_name')

    selected_site = request.GET.get('site', '')

    selected_status = request.GET.get('status', '')

    selected_source = request.GET.get('source', '')

    # Website filter

    allowed_site_ids = {
        str(site.pk) for site in websites
    }

    if selected_site:

        if selected_site in allowed_site_ids:

            change_requests = change_requests.filter(
                site_id=selected_site
            )

        else:

            change_requests = change_requests.none()

    # Status filter

    valid_statuses = dict(
        ChangeRequest.STATUS_CHOICES
    )

    if selected_status in valid_statuses:

        change_requests = change_requests.filter(
            status=selected_status
        )

    # Source filter

    valid_sources = dict(
        ChangeRequest.SOURCE_CHOICES
    )

    if selected_source in valid_sources:

        change_requests = change_requests.filter(
            source=selected_source
        )

    inbox_job = None
    if has_permission(request.membership, "manage_mailbox"):
        mailbox = current_mailbox(workspace)
        if mailbox:
            inbox_job = WebWorkflowJob.objects.filter(workspace=workspace, mailbox=mailbox).order_by("-pk").first()

    return render(
        request,
        'core/request_list.html',
        {
            'change_requests': change_requests,
            'websites': websites,
            'status_choices': ChangeRequest.STATUS_CHOICES,
            'source_choices': ChangeRequest.SOURCE_CHOICES,
            'selected_site': selected_site,
            'selected_status': selected_status,
            'selected_source': selected_source,
            'workspace': workspace,
            'membership': request.membership,
            'inbox_job': inbox_job,
            'inbox_active': bool(inbox_job and inbox_job.status in WebWorkflowJob.ACTIVE),
        }
    )


@permission_required("manage_mailbox")
@require_POST
@csrf_protect
@transaction.atomic
def queue_inbox_sync(request):
    configured = current_mailbox(request.workspace)
    mailbox = connected_mailboxes().select_for_update().filter(
        workspace=request.workspace, pk=configured.pk if configured else None,
    ).first()
    if not mailbox:
        messages.error(request, "Connect the agency mailbox in Settings before syncing.")
    else:
        _, created = WebWorkflowJob.objects.get_or_create(
            workspace=request.workspace, mailbox=mailbox, status__in=WebWorkflowJob.ACTIVE,
            defaults={"requested_by": request.user, "status": "pending"},
        )
        messages.info(request, "Inbox sync queued." if created else "Inbox sync is already in progress.")
    return redirect("request_list")


@permission_required("manage_mailbox")
@require_GET
@never_cache
def inbox_sync_status(request, job_id):
    job = get_object_or_404(
        WebWorkflowJob, workspace=request.workspace, pk=job_id, mailbox__workspace=request.workspace,
    )
    return JsonResponse({"version": job.status})


@permission_required("view_requests")
@require_GET
@never_cache
def workflow_status(request, request_id):
    change = get_object_or_404(scoped_change_requests(request.workspace), pk=request_id)
    progress = request_workflow_progress(change, latest_workflow_run(change), latest_plan_job(change))
    return JsonResponse({"version": progress["workflow_version"]})


# ==========================================
# Change Request Details
# ==========================================

def can_revise_approved_plan(change_request, plan):
    return (
        change_request.status == 'approved'
        and plan is not None
        and plan.status == 'approved'
        and plan.approved_by_id is not None
        and plan.approved_at is not None
        and change_request.site_id is not None
        and change_request.site.workspace_id == change_request.workspace_id
        and change_request.site.is_active
        and not AIRun.objects.filter(change_request=change_request).exists()
    )


def verified_sent_back_plan(change_request, previous):
    if not previous or not change_request.site_id:
        return None
    review, audit = sent_back_source(change_request, previous)
    if not review or not audit:
        return None
    try:
        validate_retry_source(previous, audit, change_request.site, review)
    except AIExecutionError:
        return None
    if audit.arguments.get("approved_plan_sha256") != plan_digest(previous.change_plan):
        return None
    return previous.change_plan


def can_edit_plan_draft(change_request, draft, previous):
    if change_request.status != "plan_ready" or not draft or draft.status != "draft":
        return False
    if not previous:
        return True
    original = verified_sent_back_plan(change_request, previous)
    return bool(
        original and draft.version_number > original.version_number
        and draft.target_pages == original.target_pages and draft.target_files == original.target_files
    )


@permission_required('view_requests')
@require_http_methods(['GET'])
def request_detail(request, request_id):
    from core.services.request_security import refused_request_reason

    change_request = get_object_or_404(

        scoped_change_requests(request.workspace).select_related(

            'site',

            'created_by'

        ),

        pk=request_id,

        workspace=request.workspace

    )

    health_finding = None
    can_delete_health_draft = False
    if (
        change_request.source == "health_scan" and change_request.site_id
        and change_request.site.workspace_id == request.workspace.pk
    ):
        findings = scoped_draft_findings(change_request)
        health_finding = findings.order_by("pk").first()
        can_delete_health_draft = (
            has_permission(request.membership, "manage_health_drafts")
            and health_finding
            and actionable_health_drafts(ChangeRequest.objects.filter(pk=request_id)).exists()
        )

    latest_plan = ChangePlan.objects.filter(

        workspace=request.workspace,

        change_request=change_request

    ).order_by(

        '-version_number'

    ).first()
    latest_run = latest_workflow_run(change_request)
    plan_job = latest_plan_job(change_request)
    can_run_ai = (
        has_permission(request.membership, "run_ai") and change_request.site
        and change_request.site.is_active and change_request.site.workspace_id == request.workspace.pk
        and change_request.status in {"approved", "sent_back"}
        and latest_plan and latest_plan.status == "approved" and latest_plan.approved_at and latest_plan.approved_by_id
    )
    if can_run_ai and latest_run:
        if latest_run.status in {"pending", "running", "checking"} or latest_run.termination_reason == "security_violation":
            can_run_ai = False
        elif change_request.status == "sent_back" or latest_run.branch_name:
            review, audit = sent_back_source(change_request, latest_run)
            try:
                if not review:
                    raise AIExecutionError("invalid_retry", "No verified Send Back.")
                validate_retry_source(latest_run, audit, change_request.site, review)
                can_run_ai = (
                    latest_plan.pk == latest_run.change_plan_id
                    and audit.arguments.get("requires_plan_revision") is False
                    and audit.arguments.get("approved_plan_sha256") == plan_digest(latest_plan)
                    if change_request.status == "sent_back"
                    else latest_plan.version_number > latest_run.change_plan.version_number
                    and latest_plan.approved_at > review.reviewed_at
                )
            except AIExecutionError:
                can_run_ai = False

    deployment = None
    verified_live = False
    rollback_history = []
    can_rollback = False
    rollback_ineligible = ""
    rollback_preflight = None
    if change_request.status in {"deploying", "live", "failed", "rolled_back"}:
        deployments = scoped_deployments(request.workspace).filter(change_request=change_request)
        deployment = deployments.filter(
            deployment_type="deployment",
        ).first()
        if deployment and change_request.status == deployment.status == "live" and deployment.deployed_at:
            verified_live = ToolCallLog.objects.filter(
                workspace=request.workspace, ai_run_id=deployment.ai_run_id, tool_name=LIVE_AUDIT,
                status="success", arguments__deployment_id=deployment.pk,
                arguments__expected_merged_sha=deployment.deployed_commit_sha,
            ).exists()
        if deployment:
            reviewer = has_permission(request.membership, "rollback_changes")
            if reviewer:
                try:
                    rollback_eligibility(deployment, request.user)
                except MergeError as exc:
                    rollback_ineligible = str(exc)
                else:
                    can_rollback = True
            rollbacks = list(deployments.filter(
                deployment_type="rollback", rollback_of=deployment, ai_run_id=deployment.ai_run_id,
            ))
            logs = ToolCallLog.objects.filter(
                workspace=request.workspace, ai_run_id=deployment.ai_run_id,
                tool_name__in=(ROLLBACK_PREPARED, ROLLBACK_RESERVED), status="success",
                arguments__deployment_id__in=[row.pk for row in rollbacks],
            ).order_by("id")
            evidence = {(log.arguments["deployment_id"], log.tool_name): log.arguments for log in logs}
            rollback_history = [
                {
                    "operation": row,
                    "reason": evidence.get((row.pk, ROLLBACK_RESERVED), {}).get("reason"),
                    "findings": evidence.get((row.pk, ROLLBACK_PREPARED), {}).get("findings"),
                    "can_verify": reviewer and row.status == "deploying" and row.approved_by_id == request.user.pk,
                }
                for row in rollbacks
            ]
            rollback_preflight = ToolCallLog.objects.filter(
                workspace=request.workspace, ai_run_id=deployment.ai_run_id, tool_name="rollback_preflight",
                arguments__original_deployment_id=deployment.pk,
            ).order_by("-id").first()

    return render(

        request,

        'core/request_detail.html',

        {

            'change_request': change_request,
            'health_finding': health_finding,
            'can_delete_health_draft': can_delete_health_draft,
            'can_approve_health_draft': (
                can_delete_health_draft and change_request.site.is_active
                and is_allowed_path(change_request.target_page)
            ),

            'latest_plan': latest_plan,
            'latest_run': latest_run,
            'plan_job': plan_job,
            'plan_active': bool(plan_job and plan_job.status in WebWorkflowJob.ACTIVE),
            **request_workflow_progress(change_request, latest_run, plan_job),
            'can_run_ai': can_run_ai,
            'ready_notification': ready_notification_status(change_request),
            'live_notification': live_notification_status(change_request),
            'deployment': deployment,
            'verified_live': verified_live,
            'can_rollback': can_rollback,
            'refusal_reason': refused_request_reason(change_request) if change_request.status == "cancelled" else "",
            'rollback_ineligible': rollback_ineligible,
            'rollback_history': rollback_history,
            'rollback_preflight': rollback_preflight,
            'can_revise_approved_plan': (
                has_permission(request.membership, 'approve_plan')
                and can_revise_approved_plan(change_request, latest_plan)
            ),
            'can_edit_draft': (
                has_permission(request.membership, 'approve_plan')
                and can_edit_plan_draft(change_request, latest_plan, latest_run)
            ),
            'draft_planned_changes': (
                '\n'.join(latest_plan.planned_changes)
                if latest_plan and latest_plan.status == 'draft' else ''
            ),
            'can_revise_sent_back_plan': (
                change_request.status == 'sent_back'
                and latest_plan is not None
                and latest_plan.status == 'approved'
                and has_permission(request.membership, 'approve_plan')
                and latest_plan == verified_sent_back_plan(change_request, latest_run)
            ),

            'workspace': request.workspace,

            'membership': request.membership,

        }

    )


@permission_required("run_ai")
@require_http_methods(["POST"])
@csrf_protect
def queue_ai(request, request_id):
    change = get_object_or_404(scoped_change_requests(request.workspace), pk=request_id)
    try:
        start_ai_run(request.workspace.pk, change.pk, request.user.pk, publish=True, queued=True, web_authorized=True)
    except AIExecutionError as error:
        messages.error(request, str(error))
    else:
        messages.success(request, "AI execution queued.")
    return redirect("request_detail", request_id=change.pk)
# ==========================================
# Editor Plan Approval Actions
# ==========================================

@permission_required('manage_health_drafts')
@require_POST
@csrf_protect
def health_draft_action(request, request_id, action):
    change = get_object_or_404(
        ChangeRequest, pk=request_id, workspace=request.workspace, site__workspace=request.workspace,
    )
    if action == "delete" and request.POST.get("confirm_delete") != "1":
        messages.error(request, "Confirm deletion before deleting the health draft.")
        return redirect("request_detail", request_id=request_id)
    try:
        decide_health_draft(
            request.workspace.pk, change.site_id, change.pk, editor_id=request.user.pk, action=action,
        )
    except HealthDraftError as error:
        messages.error(request, str(error))
        return redirect("request_detail", request_id=request_id)
    if action == "delete":
        messages.success(request, f"Health draft #{request_id} deleted. Its health findings were preserved.")
        return redirect("site_health_report", site_id=change.site_id)
    messages.success(request, "Health draft approved and moved to Plan Pending.")
    return redirect("request_detail", request_id=request_id)


@permission_required('approve_plan')
@require_http_methods(['POST'])
@csrf_protect
def plan_action(request, request_id):

    action = request.POST.get('action', '')

    submitted_plan_id = request.POST.get('plan_id', '')

    if action not in (
        'approve',
        'reject',
        'regenerate',
        'generate',
        'revise',
        'save_changes',
    ):

        messages.error(
            request,
            'Invalid plan action.'
        )

        return redirect(
            'request_detail',
            request_id=request_id
        )

    with transaction.atomic():

        change_request = get_object_or_404(

            scoped_change_requests(request.workspace).select_for_update(of=("self",)),

            pk=request_id,

            workspace=request.workspace,

        )

        latest_plan = ChangePlan.objects.select_for_update().filter(

            workspace=request.workspace,

            change_request=change_request,

        ).order_by(
            '-version_number'
        ).first()

        if WebWorkflowJob.objects.filter(
            workspace=request.workspace, change_request=change_request, status__in=WebWorkflowJob.ACTIVE,
        ).exists():
            messages.info(request, "Plan generation is already in progress.")
            return redirect("request_detail", request_id=request_id)

        if action == 'revise':
            previous = AIRun.objects.filter(
                workspace=request.workspace, change_request=change_request,
            ).order_by("-attempt_number", "-id").first()
            sent_back_revision = (
                change_request.status == "sent_back" and latest_plan and latest_plan.status == "approved"
                and latest_plan == verified_sent_back_plan(change_request, previous)
            )
            if (
                not (can_revise_approved_plan(change_request, latest_plan) or sent_back_revision)
                or str(latest_plan.pk) != submitted_plan_id
            ):
                messages.error(request, 'This approved plan is no longer eligible for manual revision.')
                return redirect('request_detail', request_id=request_id)

            try:
                with transaction.atomic():
                    latest_plan.status = 'superseded'
                    latest_plan.save(update_fields=['status'])
                    change_request.status = 'plan_pending'
                    change_request.save(update_fields=['status', 'updated_at'])
                    draft = save_plan(change_request, change_request.site, {
                        'summary': latest_plan.summary,
                        'target_pages': latest_plan.target_pages,
                        'target_files': latest_plan.target_files,
                        'planned_changes': latest_plan.planned_changes,
                    })
            except PlanningError as error:
                messages.error(request, str(error))
            else:
                messages.success(request, f'Plan version {draft.version_number} is ready for editing and fresh approval.')
            return redirect('request_detail', request_id=request_id)

        # A recorded Send Back can reopen planning through the existing
        # Editor regeneration action. Keep the historical approved version.
        revising_sent_back = False
        if action == 'regenerate' and change_request.status == 'sent_back' and latest_plan:
            previous = AIRun.objects.filter(
                workspace=request.workspace, change_request=change_request,
            ).order_by('-attempt_number', '-id').first()
            if previous:
                review, audit = sent_back_source(change_request, previous)
                revising_sent_back = bool(
                    review and audit and previous.change_plan_id == latest_plan.pk
                    and latest_plan.status == 'approved' and str(latest_plan.pk) == submitted_plan_id
                )

        # Prevent modification of approved plans

        if not revising_sent_back and ChangePlan.objects.filter(

            workspace=request.workspace,

            change_request=change_request,

            status='approved',

        ).exists():

            messages.error(
                request,
                'An approved plan cannot be modified.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        # Validate actions on existing draft plans

        if not revising_sent_back and action in (
            'approve',
            'reject',
            'regenerate',
            'save_changes',
        ):

            if (

                not latest_plan

                or latest_plan.status != 'draft'

                or change_request.status != 'plan_ready'

                or str(latest_plan.pk) != submitted_plan_id

            ):

                messages.error(
                    request,
                    'This plan is no longer available for review.'
                )

                return redirect(
                    'request_detail',
                    request_id=request_id
                )

        if action == 'save_changes':
            previous = AIRun.objects.filter(
                workspace=request.workspace, change_request=change_request,
            ).order_by("-attempt_number", "-id").first()
            if not can_edit_plan_draft(change_request, latest_plan, previous):
                messages.error(request, 'This draft is no longer eligible for manual editing.')
                return redirect('request_detail', request_id=request_id)
            changes = [
                line.strip() for line in request.POST.get('planned_changes', '').splitlines()
                if line.strip()
            ]
            if not 1 <= len(changes) <= 20 or any(len(line) > 2000 or '\x00' in line for line in changes):
                messages.error(request, 'Enter 1 to 20 planned changes, one per line, with up to 2,000 characters each.')
                return redirect('request_detail', request_id=request_id)
            latest_plan.planned_changes = changes
            latest_plan.save(update_fields=['planned_changes'])
            messages.success(request, 'Draft changes saved. Review the plan before approving it.')
            return redirect('request_detail', request_id=request_id)

        # ==========================================
        # Approve Plan
        # ==========================================

        if action == 'approve':

            if not ClientSite.objects.filter(

                pk=change_request.site_id,

                workspace=request.workspace,

                is_active=True,

            ).exists():

                messages.error(
                    request,
                    'The client website is unavailable.'
                )

                return redirect(
                    'request_detail',
                    request_id=request_id
                )

            if (

                not change_request.target_page

                or not latest_plan.target_files

                or not latest_plan.planned_changes

            ):

                messages.error(
                    request,
                    'The change plan is incomplete.'
                )

                return redirect(
                    'request_detail',
                    request_id=request_id
                )

            latest_plan.status = 'approved'

            latest_plan.approved_by = request.user

            latest_plan.approved_at = timezone.now()

            latest_plan.save(
                update_fields=[
                    'status',
                    'approved_by',
                    'approved_at',
                ]
            )

            change_request.status = 'approved'

            change_request.save(
                update_fields=[
                    'status',
                    'updated_at',
                ]
            )

            messages.success(
                request,
                'Change plan approved successfully.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        # ==========================================
        # Reject Plan
        # ==========================================

        if action == 'reject':

            latest_plan.status = 'rejected'

            latest_plan.save(
                update_fields=['status']
            )

            change_request.status = 'plan_pending'

            change_request.save(
                update_fields=[
                    'status',
                    'updated_at',
                ]
            )

            messages.success(
                request,
                'Plan rejected. No website files were modified.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        # ==========================================
        # Regenerate Plan
        # ==========================================

        if action in ('generate', 'regenerate') and not (
            change_request.target_page and ClientSite.objects.filter(
                pk=change_request.site_id, workspace=request.workspace, is_active=True,
            ).exists()
        ):
            messages.error(request, "An active website and identified page are required for planning.")
            return redirect("request_detail", request_id=request_id)

        if action == 'regenerate':

            latest_plan.status = 'superseded'

            latest_plan.save(
                update_fields=['status']
            )

            change_request.status = 'plan_pending'

            change_request.save(
                update_fields=[
                    'status',
                    'updated_at',
                ]
            )

        # Validate planning status

        if (

            change_request.status != 'plan_pending'

            or not change_request.site_id

            or not change_request.target_page

        ):

            messages.error(
                request,
                'This request is not ready for planning.'
            )

            return redirect(
                'request_detail',
                request_id=request_id
            )

        WebWorkflowJob.objects.create(
            workspace=request.workspace, change_request=change_request, requested_by=request.user,
        )
        messages.info(request, "Plan generation queued.")

    return redirect(

        'request_detail',

        request_id=request_id

    )
