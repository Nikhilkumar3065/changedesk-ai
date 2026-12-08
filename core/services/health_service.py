import logging
import re
from contextlib import contextmanager
from datetime import timedelta
from itertools import chain
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

from django.db import connection, transaction
from django.db.models import F
from django.utils import timezone

from core.encryption import CredentialEncryptionError
from core.models import ClientSite, HealthIssue, HealthScan
from core.services.external_links import ExternalLinkChecker
from core.services.github_service import GitHubSecurityError, GitHubServiceError
from core.services.health_draft_service import generate_health_drafts
from core.services.preview_service import _download_archive, _extract_archive
from core.services.validation_context import _github_get, github_repository_access
from core.services.validation_service import check_html_page

logger = logging.getLogger(__name__)

# Health scans flag local images larger than 2 MiB (2,097,152 bytes).
MAX_IMAGE_SIZE_BYTES = 2 * 1024 * 1024
HEALTH_SCAN_INTERVAL = timedelta(days=7)


class HealthScanError(Exception):
    pass


def next_health_scan_at(scans):
    """The latest completed or failed attempt sets the next weekly eligibility."""
    last_attempt = scans.filter(
        status__in=("completed", "failed"), completed_at__isnull=False,
    ).order_by("-completed_at").values_list("completed_at", flat=True).first()
    return last_attempt + HEALTH_SCAN_INTERVAL if last_attempt else None


def _scans(workspace_id):
    return HealthScan.objects.filter(workspace_id=workspace_id, site__workspace_id=workspace_id)


@transaction.atomic
def reserve_health_scan(workspace_id, site_id, *, trigger_type="manual"):
    """Reserve at most one pending or running scan per registered site."""
    if trigger_type not in dict(HealthScan.TRIGGER_CHOICES):
        raise HealthScanError("Invalid health scan trigger.")
    site = ClientSite.objects.select_for_update().filter(
        pk=site_id, workspace_id=workspace_id, is_active=True,
    ).first()
    if not site:
        raise HealthScanError("The registered website is unavailable.")

    # Recheck under the same site lock used by manual requests.
    if HealthScan.objects.filter(site=site, status__in=("pending", "running")).exists():
        raise HealthScanError("A health scan is already pending or running for this website.")
    if trigger_type == "scheduled":
        next_scan_at = next_health_scan_at(_scans(workspace_id).filter(site=site))
        if next_scan_at and next_scan_at > timezone.now():
            raise HealthScanError("This website is not due for its weekly health scan.")

    try:
        github_repository_access(site)
    except (GitHubServiceError, CredentialEncryptionError):
        raise HealthScanError("The website repository is not authorized for health scanning.") from None

    return HealthScan.objects.create(workspace_id=workspace_id, site=site, trigger_type=trigger_type)


def claim_health_scan(workspace_id, scan_id):
    """Atomically claim a pending scan. Return False if it is unavailable."""
    # The conditional UPDATE remains atomic even on databases without row locks.
    return bool(_scans(workspace_id).filter(
        pk=scan_id, status="pending",
    ).update(status="running", started_at=timezone.now()))


@contextmanager
def _health_scan_lock(scan_id):
    """Hold a PostgreSQL session lock across the read-only network work."""
    if connection.vendor != "postgresql":
        yield True
        return

    # Negative bigint keys are reserved for health scans. The workflow lock is positive.
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_try_advisory_lock(%s)", [-scan_id])
        acquired = cursor.fetchone()[0]
    session = connection.connection
    try:
        yield acquired
    finally:
        if acquired and connection.connection is session:
            with connection.cursor() as cursor:
                cursor.execute("SELECT pg_advisory_unlock(%s)", [-scan_id])


def recover_interrupted_health_scans(*, after_scan_id=0, limit=10):
    """Mark abandoned running scans failed in bounded, rotating batches."""
    if connection.vendor != "postgresql":
        return 0
    running = list(HealthScan.objects.filter(
        pk__gt=after_scan_id, status="running", workspace_id=F("site__workspace_id"),
    ).order_by("pk").values_list("pk", "workspace_id")[:limit])
    for scan_id, workspace_id in running:
        with _health_scan_lock(scan_id) as acquired:
            if acquired:
                mark_health_scan_failed(workspace_id, scan_id)
    return running[-1][0] if len(running) == limit else 0


@transaction.atomic
def record_health_scan_results(workspace_id, scan_id, *, pages, findings, external_link_warnings):
    """Finalize a running scan, its findings, and its drafts in one transaction."""
    scans = _scans(workspace_id).filter(pk=scan_id, status="running")
    site_id = scans.values_list("site_id", flat=True).get()
    # Draft generation and decisions use the same site-first lock order.
    ClientSite.objects.select_for_update().get(pk=site_id, workspace_id=workspace_id)
    scan = scans.select_for_update(of=("self",)).get(site_id=site_id)
    page_paths = set(pages)
    if not page_paths:
        raise HealthScanError("No HTML pages were available to check.")
    issues = []
    for finding in findings:
        if (
            finding["page_path"] not in page_paths
            or finding["issue_type"] not in dict(HealthIssue.ISSUE_CHOICES)
            or finding.get("severity", "medium") not in dict(HealthIssue.SEVERITY_CHOICES)
        ):
            raise HealthScanError("A health finding is outside the scanned scope.")
        issues.append(HealthIssue(
            workspace_id=workspace_id, health_scan=scan, site_id=scan.site_id,
            page_path=finding["page_path"], issue_type=finding["issue_type"],
            severity=finding.get("severity", "medium"), description=finding["description"],
            suggested_fix=finding.get("suggested_fix", ""),
        ))
    HealthIssue.objects.bulk_create(issues)
    scan.pages_checked = len(page_paths)
    scan.issues_found = len(issues)
    scan.status = "completed"
    scan.completed_at = timezone.now()
    scan.external_link_warnings = external_link_warnings
    scan.save(update_fields=["pages_checked", "issues_found", "status", "completed_at", "external_link_warnings"])
    generate_health_drafts(workspace_id, site_id, scan_id)
    return scan


def mark_health_scan_failed(workspace_id, scan_id):
    """Terminate a running scan without touching historical scans or findings."""
    return bool(_scans(workspace_id).filter(pk=scan_id, status="running").update(
        status="failed", completed_at=timezone.now(),
    ))


def _registered_commit(site):
    repo_url, token = github_repository_access(site)
    repository = _github_get(repo_url, token, "")
    expected_name = f"{site.github_owner}/{site.github_repo}"
    if (
        repository.get("full_name", "").lower() != expected_name.lower()
        or repository.get("default_branch") != site.github_branch
    ):
        raise GitHubSecurityError("Registered repository or branch could not be verified.")
    ref = _github_get(repo_url, token, f"/git/ref/heads/{quote(site.github_branch, safe='')}")
    obj = ref.get("object", {})
    sha = obj.get("sha")
    if (
        ref.get("ref") != f"refs/heads/{site.github_branch}" or obj.get("type") != "commit"
        or not isinstance(sha, str) or not re.fullmatch(r"[a-f0-9]{40}", sha)
    ):
        raise GitHubSecurityError("Registered branch did not resolve to a verified commit.")
    return sha


def _map_broken_links(checks):
    for page, results in checks.items():
        seen = set()
        for link in results["broken_link"]["details"]["broken_links"]:
            href = link["href"]
            target = link.get("target") or href
            reason = link["reason"]
            external = link.get("external", False)
            identity = (href, target, reason, external)
            if identity in seen:
                continue
            seen.add(identity)
            destination = f"{href!r} (resolves to {target!r})" if target != href else repr(href)
            yield {
                "page_path": page,
                "issue_type": "broken_link",
                "severity": "medium",
                "description": f"Broken {'external' if external else 'internal'} link {destination}: {reason}.",
                "suggested_fix": (
                    "Confirm the intended external URL with the site owner before updating the link."
                    if external else "Verify the intended destination and update the link to an existing page or anchor."
                ),
            }


def _map_missing_alt(checks):
    for page, results in checks.items():
        seen = set()
        for image in results["missing_alt"]["details"]["missing_alt"]:
            src = image["src"]
            location = f"Image {src!r}" if src else f"Image without a src on line {image['line']}"
            if location in seen:
                continue
            seen.add(location)
            yield {
                "page_path": page,
                "issue_type": "missing_alt",
                "severity": "medium",
                "description": f"{location} is missing an alt attribute.",
                "suggested_fix": (
                    "Add descriptive alt text appropriate to the image, or use "
                    'alt="" if the image is genuinely decorative.'
                ),
            }


def _map_missing_titles(checks):
    for page, results in checks.items():
        title_check = results["missing_title"]
        if title_check["status"] != "failed":
            continue

        reasons = []
        for issue in title_check["details"]["issues"]:
            reason = issue["reason"]
            if "count" in issue:
                reason += f" ({issue['count']} found)"
            if "line" in issue:
                reason += f" on line {issue['line']}"
            reasons.append(f"{reason}.")

        yield {
            "page_path": page,
            "issue_type": "missing_title",
            "severity": "medium",
            "description": " ".join(reasons),
            "suggested_fix": (
                "Use exactly one non-empty <title> element in the page's <head>. "
                "Use text that describes the page and close the element with </title>."
            ),
        }


def _map_large_images(checks):
    for page, results in checks.items():
        details = results["large_image"]["details"]
        limit = details["max_image_size_bytes"]
        seen = set()
        for image in details["large_images"]:
            target = image["target"]
            if target in seen:
                continue
            seen.add(target)
            yield {
                "page_path": page,
                "issue_type": "large_image",
                "severity": "medium",
                "description": (
                    f"Image {target!r} is {image['size_bytes']} bytes, "
                    f"exceeding the {limit}-byte limit."
                ),
                "suggested_fix": (
                    "Optimize the image or replace it with a smaller version "
                    "while preserving visual quality."
                ),
            }


def execute_health_scan(workspace_id, scan_id, *, map_findings=None):
    """Claim and scan one reservation, returning the scan and raw page checks.

    The finding mapper receives the raw results by page. By default, broken
    internal links, missing image alt attributes, invalid or missing page
    titles, and oversized images are persisted as health issues.
    """
    if not transaction.get_autocommit():
        raise HealthScanError("Health scans must execute outside a database transaction.")
    with _health_scan_lock(scan_id) as acquired:
        if not acquired or not claim_health_scan(workspace_id, scan_id):
            raise HealthScanError("No pending health scan is available.")
        return _execute_claimed_health_scan(workspace_id, scan_id, map_findings=map_findings)


def _execute_claimed_health_scan(workspace_id, scan_id, *, map_findings):
    try:
        scan = _scans(workspace_id).select_related("site").get(pk=scan_id)
        site = scan.site
        sha = _registered_commit(site)
        context = {
            "workspace_id": workspace_id, "owner": site.github_owner, "repository": site.github_repo,
            "base_commit_sha": sha, "head_commit_sha": sha,
        }
        with TemporaryDirectory(prefix="changedesk-health-") as temporary:
            directory = Path(temporary)
            archive = directory / "website.zip"
            snapshot = directory / "snapshot"
            _download_archive(context, sha, archive)
            files = _extract_archive(archive, snapshot)
            pages = sorted(path for path in files if Path(path).suffix.lower() in {".html", ".htm"})
            if not pages:
                raise HealthScanError("No HTML pages were available to check.")

            checks = {}
            external_checker = ExternalLinkChecker()
            for page in pages:
                results = check_html_page(
                    snapshot, page, site.live_url, max_image_size_bytes=MAX_IMAGE_SIZE_BYTES,
                    external_checker=external_checker,
                )
                if not results or any(
                    result["status"] not in ({"passed", "failed", "warning"} if kind == "broken_link" else {"passed", "failed"})
                    for kind, result in results.items()
                ):
                    raise HealthScanError("A page check could not be completed.")
                checks[page] = results

        if map_findings is None:
            findings = chain(
                _map_broken_links(checks), _map_missing_alt(checks),
                _map_missing_titles(checks), _map_large_images(checks),
            )
        else:
            findings = map_findings(checks)
        warnings = [
            {"page_path": page, "href": link["href"], "status": link["status"], "reason": link["reason"]}
            for page, results in checks.items()
            for link in results["broken_link"]["details"].get("unverified_links", [])
        ]
        return record_health_scan_results(
            workspace_id, scan_id, pages=pages, findings=findings, external_link_warnings=warnings,
        ), checks
    except Exception as error:
        mark_health_scan_failed(workspace_id, scan_id)
        # Do not log exception text or responses that may contain credentials.
        logger.warning("Health scan %s in workspace %s failed (%s).", scan_id, workspace_id, type(error).__name__)
        raise HealthScanError("The website health scan could not be completed.") from None
