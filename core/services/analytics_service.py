"""Read-only analytics for one authorized workspace."""

from decimal import Decimal

from django.db.models import CharField, Count, F, OuterRef, Q, Subquery, Sum
from django.db.models.fields.json import KeyTextTransform
from django.db.models.functions import Cast
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.models import AIRun, ChangeRequest, ClientSite, Review, ToolCallLog
from core.services.deployment_service import LIVE_AUDIT
from core.services.rollback_service import scoped_deployments

USD_PRECISION = Decimal("0.000001")
HUMAN_ATTENTION = ("clarification_required", "needs_human", "needs_human_review", "sent_back")
DRAFT_AND_PENDING = ("draft", "plan_pending")
STATUS_LABELS = dict(ChangeRequest.STATUS_CHOICES)


def _summary():
    return {
        "total": 0,
        "statuses": dict.fromkeys(STATUS_LABELS, 0),
        "retries": 0,
        "sent_back_requests": 0,
        "send_back_decisions": 0,
        "live_count": 0,
        "average_live_time": None,
        "cost": None,
        "costed_requests": 0,
        "average_cost": None,
    }


def _add_cost(summary, cost):
    if cost is not None:
        summary["cost"] = (summary["cost"] or Decimal("0")) + cost
        summary["costed_requests"] += 1


def first_verified_deployments(workspace):
    """Yield the earliest verified normal publication for each request."""
    publication = ToolCallLog.objects.filter(
        workspace=workspace, ai_run_id=OuterRef("ai_run_id"), tool_name=LIVE_AUDIT, status="success",
        arguments__outcome="live", arguments__live_content="exact_match",
    ).filter(
        Q(arguments__publication_method="legacy", arguments__publication_status="built")
        | Q(arguments__publication_method="workflow", arguments__publication_status="success"),
    ).alias(
        audit_deployment_id=Cast(KeyTextTransform("deployment_id", "arguments"), CharField()),
        expected_sha=KeyTextTransform("expected_merged_sha", "arguments"),
        observed_sha=KeyTextTransform("observed_publication_sha", "arguments"),
    ).filter(
        audit_deployment_id=Cast(OuterRef("pk"), CharField()),
        expected_sha=OuterRef("deployed_commit_sha"), observed_sha=OuterRef("deployed_commit_sha"),
    ).order_by("-pk")
    deployments = scoped_deployments(workspace).filter(
        deployment_type="deployment", status="live", rollback_of__isnull=True, error_message="",
        deployed_at__isnull=False, deployed_at__gte=F("change_request__created_at"),
        deployed_commit_sha__regex=r"^[0-9a-f]{40}$",
    ).annotate(
        verified_at=Subquery(publication.values("arguments__verified_at")[:1]),
    ).order_by("change_request_id", "deployed_at", "pk").values(
        "pk", "site_id", "change_request_id", "deployed_at", "change_request__created_at", "verified_at",
    )
    previous_request = None
    for row in deployments.iterator():
        if row["change_request_id"] == previous_request or not isinstance(row["verified_at"], str):
            continue
        try:
            verified_at = parse_datetime(row["verified_at"])
        except ValueError:
            continue
        if (
            not verified_at or timezone.is_naive(verified_at)
            or verified_at != row["deployed_at"]
        ):
            continue
        row["duration"] = row["deployed_at"] - row["change_request__created_at"]
        previous_request = row["change_request_id"]
        yield row


def workspace_analytics(workspace):
    overall = _summary()
    websites = {
        site["pk"]: dict(_summary(), name=site["site_name"], is_active=site["is_active"])
        for site in ClientSite.objects.filter(workspace=workspace).order_by("site_name", "pk").values(
            "pk", "site_name", "is_active",
        )
    }
    unassigned = dict(_summary(), name="Unassigned", is_active=None)
    requests = ChangeRequest.objects.filter(workspace=workspace)
    valid_request_site = Q(change_request__site_id__isnull=True) | Q(change_request__site__workspace=workspace)

    for group in requests.order_by().values("site_id", "status").annotate(count=Count("pk"), retries=Sum("retry_count")):
        for summary in (overall, websites.get(group["site_id"], unassigned)):
            status = group["status"] if group["status"] in STATUS_LABELS else "unknown"
            summary["statuses"][status] = summary["statuses"].get(status, 0) + group["count"]
            summary["total"] += group["count"]
            summary["retries"] += group["retries"]

    reviews = Review.objects.filter(
        valid_request_site, workspace=workspace, decision="sent_back", change_request__workspace=workspace,
        ai_run__workspace=workspace, ai_run__change_request_id=F("change_request_id"),
        ai_run__change_plan__workspace=workspace, ai_run__change_plan__change_request_id=F("change_request_id"),
    ).order_by().values("change_request__site_id").annotate(
        decisions=Count("pk"), requests=Count("change_request_id", distinct=True),
    )
    for group in reviews:
        for summary in (overall, websites.get(group["change_request__site_id"], unassigned)):
            summary["sent_back_requests"] += group["requests"]
            summary["send_back_decisions"] += group["decisions"]

    durations = {}
    for row in first_verified_deployments(workspace):
        for key in ("overall", row["site_id"]):
            if key not in durations:
                durations[key] = row["duration"], 1
            else:
                duration, count = durations[key]
                durations[key] = duration + row["duration"], count + 1
    for key, (duration, count) in durations.items():
        summary = overall if key == "overall" else websites[key]
        summary["live_count"] = count
        summary["average_live_time"] = duration / count

    # Runs are initialized to zero before any usage is captured.
    recorded = Q(estimated_cost__gt=0) | (
        Q(estimated_cost=0) & (
            Q(total_tokens__gt=0) | Q(input_tokens__gt=0) | Q(output_tokens__gt=0) | Q(thinking_tokens__gt=0)
        )
    )
    usage = {
        group["change_request_id"]: group for group in AIRun.objects.filter(
            valid_request_site, workspace=workspace, change_request__workspace=workspace,
            change_plan__workspace=workspace, change_plan__change_request_id=F("change_request_id"),
        ).order_by().values("change_request_id").annotate(
            runs=Count("pk"), costed_runs=Count("pk", filter=recorded),
            cost=Sum("estimated_cost", filter=recorded),
            usage_missing=Count("pk", filter=Q(termination_reason="usage_unavailable")),
        )
    }
    costs = []
    for change in requests.order_by("-pk").values("pk", "site_id", "title", "status"):
        website = websites.get(change["site_id"], unassigned)
        group = usage.get(change["pk"], {})
        cost = group.get("cost")
        if cost is not None:
            cost = cost.quantize(USD_PRECISION)
        for summary in (overall, website):
            _add_cost(summary, cost)
        runs = group.get("runs", 0)
        costs.append(dict(
            change, website=website["name"], link_allowed=change["site_id"] is None or website is not unassigned,
            runs=runs, cost=cost, costed_runs=group.get("costed_runs", 0),
            status_label=STATUS_LABELS.get(change["status"], "Unknown status"),
            partial=cost is not None and (group["costed_runs"] < runs or group["usage_missing"] > 0),
        ))

    summaries = [*websites.values()]
    if unassigned["total"]:
        summaries.append(unassigned)
    labels = list(STATUS_LABELS.items())
    if overall["statuses"].get("unknown"):
        labels.append(("unknown", "Unknown status"))
    for summary in (overall, *summaries):
        if summary["costed_requests"]:
            summary["average_cost"] = (summary["cost"] / summary["costed_requests"]).quantize(USD_PRECISION)
        summary["status_counts"] = [summary["statuses"].get(status, 0) for status, _ in labels]
    overall["human_attention"] = sum(overall["statuses"][status] for status in HUMAN_ATTENTION)
    overall["draft_and_pending"] = sum(overall["statuses"][status] for status in DRAFT_AND_PENDING)
    return {
        "overall": overall, "websites": summaries, "costs": costs,
        "status_distribution": [
            (label, overall["statuses"][status]) for status, label in labels
        ],
    }
