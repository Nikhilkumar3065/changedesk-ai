"""Turn persisted health findings into requests and record Editor decisions."""

from django.db import transaction
from django.db.models import Exists, F, OuterRef, Q

from core.models import ChangeRequest, ClientSite, HealthIssue, HealthScan, WorkspaceMember
from core.permissions import has_permission
from core.services.github_service import GitHubSecurityError
from core.services.planning_service import is_allowed_path
from core.services.preview_service import _safe_path_parts

TITLE_PREFIXES = {
    "broken_link": "Fix broken internal link in",
    "missing_alt": "Add missing image alt attribute in",
    "missing_title": "Correct missing page title in",
    "large_image": "Optimize oversized image referenced by",
}
CLOSED_REQUEST_STATUSES = ("live", "rolled_back", "cancelled")


class HealthDraftError(Exception):
    pass


def _lock_site(workspace_id, site_id):
    site = ClientSite.objects.select_for_update().filter(pk=site_id, workspace_id=workspace_id).first()
    if site is None:
        raise HealthDraftError("The website is outside the authorized health draft scope.")
    return site


def _actor_membership(workspace_id, actor_id):
    return WorkspaceMember.objects.select_for_update().filter(
        workspace_id=workspace_id, user_id=actor_id, is_active=True, user__is_active=True,
    ).first()


def _finding_identity(issue):
    return issue.issue_type, issue.page_path, issue.description


def _scan_order(issue):
    return issue.health_scan.completed_at, issue.health_scan_id


def _eligible_finding(issue):
    if (
        issue.issue_type not in TITLE_PREFIXES or not issue.description.strip()
        or len(issue.page_path) > ChangeRequest._meta.get_field("target_page").max_length
        or not issue.page_path.lower().endswith((".html", ".htm"))
    ):
        return False
    try:
        _safe_path_parts(issue.page_path)
    except GitHubSecurityError:
        return False
    return True


@transaction.atomic
def generate_health_drafts(workspace_id, site_id, scan_id, *, actor_id=None):
    """Create missing requests and link equivalent findings. Return newly created requests."""
    if actor_id is not None and not has_permission(_actor_membership(workspace_id, actor_id), "run_health_scan"):
        raise HealthDraftError("This user cannot generate health drafts in the workspace.")

    # Serialize generation and decisions for the website, including across scans.
    site = _lock_site(workspace_id, site_id)
    scan = HealthScan.objects.select_for_update().filter(
        pk=scan_id, site=site, workspace_id=workspace_id,
    ).first()
    if scan is None:
        raise HealthDraftError("The scan is outside the authorized health draft scope.")
    if scan.status != "completed" or scan.completed_at is None:
        return []

    scope = {"workspace_id": workspace_id, "site_id": site.pk}
    if scan.issues.exclude(**scope).exists() or scan.issues.filter(
        draft_request__isnull=False,
    ).exclude(
        draft_request__workspace_id=workspace_id, draft_request__site_id=site.pk,
        draft_request__source="health_scan", draft_request__target_page=F("page_path"),
    ).exists():
        raise HealthDraftError("A finding is outside the authorized health draft scope.")
    findings = [
        issue for issue in scan.issues.filter(**scope, status="open", draft_request__isnull=True).order_by("pk")
        if _eligible_finding(issue)
    ]
    if not findings:
        return []

    history = HealthIssue.objects.filter(
        **scope, health_scan__workspace_id=workspace_id, health_scan__site_id=site.pk,
        health_scan__status="completed", health_scan__completed_at__isnull=False,
        page_path__in={issue.page_path for issue in findings},
    )
    equivalent = {}
    for issue in history.filter(
        status__in=("draft_created", "approved"),
        draft_request__workspace_id=workspace_id, draft_request__site_id=site.pk,
        draft_request__source="health_scan", draft_request__target_page=F("page_path"),
    ).exclude(draft_request__status__in=CLOSED_REQUEST_STATUSES).select_related("draft_request").order_by("pk"):
        equivalent.setdefault(_finding_identity(issue), issue.draft_request)

    dismissed = {}
    for issue in history.filter(status="dismissed").select_related("health_scan"):
        identity = _finding_identity(issue)
        order = _scan_order(issue)
        if identity not in dismissed or order > dismissed[identity]:
            dismissed[identity] = order

    created = []
    for issue in findings:
        identity = _finding_identity(issue)
        dismissal = dismissed.get(identity)
        if dismissal is not None and dismissal >= (scan.completed_at, scan.pk):
            continue
        change = equivalent.get(identity)
        if change is None:
            description = f"Health finding on {issue.page_path}\n\n{issue.description}"
            if issue.suggested_fix:
                description += f"\n\nSuggested fix\n{issue.suggested_fix}"
            if issue.issue_type == "large_image":
                description += (
                    "\n\nThe current image limit is 2 MiB (2,097,152 bytes). "
                    "Review the asset and arrange optimization or a suitable replacement if needed."
                )
            change = ChangeRequest.objects.create(
                **scope, created_by_id=actor_id, source="health_scan", status="draft",
                title=f"{TITLE_PREFIXES[issue.issue_type]} {issue.page_path}"[:255],
                description=description, requester_email=site.client_email, target_page=issue.page_path,
            )
            created.append(change)
            equivalent[identity] = change
        issue.draft_request = change
        issue.status = "draft_created" if change.status == "draft" else "approved"
    HealthIssue.objects.bulk_update(
        [issue for issue in findings if issue.draft_request_id], ["draft_request", "status"],
    )
    return created


def untouched_health_drafts(requests):
    """Restrict the queryset to drafts with no implementation or intake history."""
    return requests.filter(
        source="health_scan", status="draft", retry_count=0, live_at__isnull=True,
        plans__isnull=True, ai_runs__isnull=True, reviews__isnull=True,
        deployments__isnull=True, email_threads__isnull=True,
    )


def scoped_draft_findings(change):
    return change.health_issues.filter(
        workspace_id=change.workspace_id, site_id=change.site_id,
        health_scan__workspace_id=change.workspace_id, health_scan__site_id=change.site_id,
        health_scan__status="completed", health_scan__completed_at__isnull=False,
    )


def actionable_health_drafts(requests):
    links = HealthIssue.objects.filter(draft_request_id=OuterRef("pk"))
    eligible = Q(
        workspace_id=OuterRef("workspace_id"), site_id=OuterRef("site_id"),
        health_scan__workspace_id=OuterRef("workspace_id"), health_scan__site_id=OuterRef("site_id"),
        health_scan__status="completed", health_scan__completed_at__isnull=False,
        status="draft_created", page_path=OuterRef("target_page"),
    )
    return untouched_health_drafts(requests).filter(
        Exists(links.filter(eligible)), ~Exists(links.exclude(eligible)),
    )


@transaction.atomic
def decide_health_draft(workspace_id, site_id, request_id, *, editor_id, action):
    """Approve a draft for planning or delete it while preserving its findings."""
    from django.contrib.admin.models import CHANGE, DELETION, LogEntry

    if action not in {"approve", "delete"}:
        raise HealthDraftError("Unknown health draft action.")
    if not has_permission(_actor_membership(workspace_id, editor_id), "manage_health_drafts"):
        raise HealthDraftError("Only an active workspace Editor can manage health drafts.")

    site = _lock_site(workspace_id, site_id)
    change = ChangeRequest.objects.select_for_update().filter(
        pk=request_id, workspace_id=workspace_id, site=site,
    ).first()
    if change is None or not untouched_health_drafts(ChangeRequest.objects.filter(pk=request_id)).exists():
        raise HealthDraftError("This request is no longer an untouched health draft.")
    findings = scoped_draft_findings(change).filter(status="draft_created", page_path=change.target_page)
    if not findings.exists() or findings.count() != change.health_issues.count():
        raise HealthDraftError("The draft has missing or inconsistent health findings.")
    if action == "approve" and (not site.is_active or not is_allowed_path(change.target_page)):
        raise HealthDraftError("The website and target page must be eligible for planning.")

    issue_ids = list(findings.order_by("pk").values_list("pk", flat=True))
    if action == "approve":
        change.status = "plan_pending"
        change.save(update_fields=["status", "updated_at"])
        findings.update(status="approved")
        flag, decision = CHANGE, "Approved health draft for planning"
    else:
        findings.update(status="dismissed", draft_request=None)
        flag, decision = DELETION, "Deleted health draft and dismissed its linked findings"

    LogEntry.objects.log_actions(
        user_id=editor_id, queryset=[change], action_flag=flag,
        change_message=f"{decision}. Workspace {workspace_id}. Health issues {issue_ids}.",
    )
    if action == "delete":
        change.delete()
