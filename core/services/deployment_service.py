import base64
import hashlib
import re
import time
from copy import copy
from urllib.parse import quote

import requests
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from core.encryption import CredentialEncryptionError
from core.models import (
    AIRun, ChangePlan, ChangeRequest, ClientSite, Deployment, Review, ToolCallLog,
    WorkspaceMember,
)
from core.permissions import has_permission
from core.services import validation_context as github
from core.services.github_service import GitHubServiceError, MAX_FILE_BYTES
from core.services.planning_service import is_allowed_path
from core.services.review_service import (
    ApprovalError, REVIEW_COMMENT_LIMIT, current_approval_evidence,
)


class MergeError(Exception):
    pass


RECONCILIATION_REQUIRED = "The GitHub merge outcome could not be verified. Reconciliation is required."
GITHUB_READ_ERRORS = (CredentialEncryptionError, GitHubServiceError, ValueError, KeyError, TypeError, AttributeError)


def verified_approval(run, reviewer, *, lock_membership=False):
    memberships = WorkspaceMember.objects.filter(workspace_id=run.workspace_id, user=reviewer)
    if lock_membership:
        memberships = memberships.select_for_update()
    membership = memberships.first()
    if not reviewer.is_active or not all(
        has_permission(membership, permission) for permission in ("review_changes", "approve_deployment")
    ):
        raise MergeError("An active Reviewer is required to merge.")

    review = Review.objects.filter(
        workspace_id=run.workspace_id, change_request_id=run.change_request_id,
        ai_run=run, decision="approved", reviewer=reviewer,
    ).first()
    if not review:
        raise MergeError("Only the Reviewer who recorded a verified approval can merge this run.")

    audits = list(ToolCallLog.objects.filter(
        workspace_id=run.workspace_id, ai_run=run, tool_name="reviewer_approval",
        status="success", arguments__review_id=review.pk,
    )[:2])
    if len(audits) != 1:
        raise MergeError("This approval has no unique, verified audit record.")

    try:
        context, evidence = current_approval_evidence(run)
    except ApprovalError as exc:
        raise MergeError(str(exc)) from exc

    reason = review.comment if evidence["failed_check_override"] else ""
    if evidence["failed_check_override"] and (
        len(reason) > REVIEW_COMMENT_LIMIT or "\x00" in reason or not any(c.isalnum() for c in reason)
    ):
        raise MergeError("A verified failed-check override reason is required.")

    expected = {
        **{key: value for key, value in context.items() if key != "target_pages"},
        **evidence,
        "screenshots": [list(shot) for shot in evidence["screenshots"]],
        "reviewer_id": reviewer.pk,
        "reviewed_at": review.reviewed_at.isoformat(),
        "decision": review.decision,
        "override_reason": reason,
    }
    arguments = audits[0].arguments
    if any(key not in arguments or arguments[key] != value for key, value in expected.items()):
        raise MergeError("Approval evidence has changed. This run cannot be merged.")
    return review, context, evidence["sha256"]


def check_merge_reservation(run):
    if Deployment.objects.filter(ai_run=run, deployment_type="deployment").exists():
        raise MergeError("A merge attempt has already been recorded for this run.")
    if Deployment.objects.filter(
        site_id=run.change_request.site_id, status__in=["pending", "deploying"],
    ).exists():
        raise MergeError("This website already has an unresolved merge or deployment.")


def _reserve_merge(run, reviewer, approval):
    with transaction.atomic(durable=True):
        site = ClientSite.objects.select_for_update().get(
            pk=run.change_request.site_id, workspace_id=run.workspace_id,
        )
        change_request = ChangeRequest.objects.select_for_update().get(
            pk=run.change_request_id, workspace_id=run.workspace_id, site=site,
        )
        locked = AIRun.objects.select_for_update().get(
            pk=run.pk, workspace_id=run.workspace_id, change_request=change_request,
        )
        locked.change_request = change_request
        change_request.site = site
        locked.change_plan = ChangePlan.objects.select_for_update().get(
            pk=locked.change_plan_id, workspace_id=run.workspace_id, change_request=change_request,
        )
        if verified_approval(locked, reviewer, lock_membership=True) != approval:
            raise MergeError("Approval evidence changed before merge reservation.")
        check_merge_reservation(locked)
        deployment = Deployment.objects.create(
            workspace_id=run.workspace_id, site=site, change_request=change_request, ai_run=locked,
            approved_by=reviewer, deployment_type="deployment", status="pending",
            previous_commit_sha=locked.base_commit_sha, live_url=site.live_url,
        )
        ToolCallLog.objects.create(
            workspace_id=run.workspace_id, ai_run=locked, tool_name="reviewer_merge_reserved",
            status="success", result_summary="Merge reserved. No verified merge result recorded.",
            arguments={
                "deployment_id": deployment.pk, "review_id": approval[0].pk,
                "pull_request_number": locked.pull_request_number,
                "base_commit_sha": locked.base_commit_sha, "head_commit_sha": locked.head_commit_sha,
            },
        )
    return deployment


def _verify_pr_identity(pr, context, *, check_head=True):
    repo = f'{context["owner"]}/{context["repository"]}'.lower()
    if (
        pr["number"] != context["pull_request_number"]
        or pr["html_url"] != context["pull_request_url"]
        or pr["base"]["ref"] != context["base_branch"]
        or pr["head"]["ref"] != context["ai_branch"]
        or (check_head and pr["head"]["sha"] != context["head_commit_sha"])
        or any(pr[side]["repo"]["full_name"].lower() != repo for side in ("head", "base"))
    ):
        raise MergeError("GitHub pull request identity or head changed.")


def _check_open_pr(get, endpoint, context):
    pr = get(endpoint)
    _verify_pr_identity(pr, context)
    if (
        pr["state"] != "open" or pr["merged"] is not False
        or pr.get("draft") is not False or pr.get("mergeable") is not True
    ):
        raise MergeError("GitHub has not confirmed that this open pull request is mergeable.")
    if pr["base"]["sha"] != context["base_commit_sha"]:
        raise MergeError("The pull request base changed. Fresh validation and approval are required.")


def _branch_head(get, context):
    branch = quote(context["base_branch"], safe="")
    return get(f"/git/ref/heads/{branch}")["object"]["sha"]


def _merge_inputs(run, context):
    actual = github.build_validation_context(run.workspace_id, run.pk, for_preview=True)
    if any(actual.get(key) != value for key, value in context.items()):
        raise MergeError("GitHub context differs from the recorded approval.")

    repo_url, token = github.github_repository_access(run.change_request.site)

    def get(endpoint):
        return github._github_get(repo_url, token, endpoint)

    repo = get("")
    if (
        repo["full_name"].lower() != f'{context["owner"]}/{context["repository"]}'.lower()
        or repo["default_branch"] != context["base_branch"]
        or repo.get("allow_merge_commit") is not True
    ):
        raise MergeError("The verified repository must allow merge commits on the registered main branch.")

    base = context["base_commit_sha"]
    head = context["head_commit_sha"]
    ancestry = get(f"/compare/{base}...{head}")
    if ancestry["status"] != "ahead" or ancestry["merge_base_commit"]["sha"] != base:
        raise MergeError("The approved head must include the exact approved main commit.")
    head_commit = get(f"/git/commits/{head}")
    tree = head_commit["tree"]["sha"]
    if head_commit["sha"] != head or not re.fullmatch(r"[a-f0-9]{40}", tree):
        raise MergeError("GitHub did not verify the approved commit tree.")

    endpoint = f'/pulls/{context["pull_request_number"]}'
    _check_open_pr(get, endpoint, context)
    if _branch_head(get, context) != base:
        raise MergeError("Main changed. Fresh validation and approval are required.")
    return repo_url, token, get, endpoint, tree


def _verify_result(get, endpoint, context, merge_sha, approved_tree):
    pr = get(endpoint)
    _verify_pr_identity(pr, context)
    if pr["merged"] is not True or pr["state"] != "closed" or pr["merge_commit_sha"] != merge_sha:
        raise MergeError(RECONCILIATION_REQUIRED)

    commit = get(f"/git/commits/{merge_sha}")
    if (
        commit["sha"] != merge_sha
        or [parent["sha"] for parent in commit["parents"]] != [
            context["base_commit_sha"], context["head_commit_sha"],
        ]
        # The approved head descends from the approved base. Equality of
        # root tree SHAs proves the whole merged tree equals the reviewed tree.
        or commit["tree"]["sha"] != approved_tree
    ):
        raise MergeError(RECONCILIATION_REQUIRED)

    main = _branch_head(get, context)
    if main != merge_sha:
        if not re.fullmatch(r"[a-f0-9]{40}", main):
            raise MergeError(RECONCILIATION_REQUIRED)
        ancestry = get(f"/compare/{merge_sha}...{main}")
        if ancestry["status"] != "ahead" or ancestry["merge_base_commit"]["sha"] != merge_sha:
            raise MergeError(RECONCILIATION_REQUIRED)


def _record_outcome(deployment, *, status, message="", merge_sha=""):
    try:
        with transaction.atomic(durable=True):
            # Keep the same site/request lock order as reservation.
            ClientSite.objects.select_for_update().get(pk=deployment.site_id)
            request = ChangeRequest.objects.select_for_update().get(pk=deployment.change_request_id)
            reserved = Deployment.objects.select_for_update().get(pk=deployment.pk, status="pending")
            if status == "deploying":
                latest_run_id = AIRun.objects.filter(
                    workspace_id=deployment.workspace_id, change_request=request,
                ).order_by("-attempt_number", "-id").values_list("id", flat=True).first()
                if (
                    latest_run_id != deployment.ai_run_id
                    or request.status != deployment.change_request.status
                    or request.site_id != deployment.site_id
                ):
                    raise MergeError(RECONCILIATION_REQUIRED)
            reserved.status = status
            reserved.error_message = message
            reserved.deployed_commit_sha = merge_sha
            reserved.save(update_fields=["status", "error_message", "deployed_commit_sha"])
            if status == "deploying":
                request.status = "deploying"
                request.save(update_fields=["status", "updated_at"])

            ToolCallLog.objects.create(
                workspace_id=deployment.workspace_id, ai_run_id=deployment.ai_run_id,
                tool_name="reviewer_merge_result",
                status={"deploying": "success", "pending": "blocked", "failed": "failed"}[status],
                result_summary=message or "GitHub merge verified. Website verification pending.",
                arguments={
                    "deployment_id": deployment.pk, "reviewer_id": deployment.approved_by_id,
                    "previous_commit_sha": deployment.previous_commit_sha, "merge_commit_sha": merge_sha,
                },
            )
    except (DatabaseError, Deployment.DoesNotExist, ClientSite.DoesNotExist, ChangeRequest.DoesNotExist) as exc:
        # A failed result transaction leaves the independently committed
        # reservation intact, including when GitHub already wrote the merge.
        raise MergeError(RECONCILIATION_REQUIRED) from exc


def _confirmed_rejection(get, endpoint, context):
    try:
        pr = get(endpoint)
        _verify_pr_identity(pr, context, check_head=False)
        return pr["merged"] is False
    except (*GITHUB_READ_ERRORS, MergeError):
        return False


def merge_approved_run(run, reviewer):
    if connection.in_atomic_block:
        raise MergeError("The merge requires a separately committed reservation.")
    approval = verified_approval(run, reviewer)
    _, context, _ = approval
    check_merge_reservation(run)
    try:
        repo_url, token, get, endpoint, tree = _merge_inputs(run, context)
    except GITHUB_READ_ERRORS as exc:
        raise MergeError("The GitHub repository or pull request could not be verified.") from exc

    try:
        deployment = _reserve_merge(run, reviewer, approval)
    except (DatabaseError, AIRun.DoesNotExist, ClientSite.DoesNotExist, ChangeRequest.DoesNotExist, ChangePlan.DoesNotExist) as exc:
        raise MergeError("The merge could not be reserved.") from exc

    try:
        # Read both mutable refs again after committing the reservation.
        _check_open_pr(get, endpoint, context)
        if _branch_head(get, context) != context["base_commit_sha"]:
            raise MergeError("Main changed before the merge.")
    except (*GITHUB_READ_ERRORS, MergeError) as exc:
        message = "The pull request or main changed after reservation. No merge was submitted."
        if not _confirmed_rejection(get, endpoint, context):
            _record_outcome(deployment, status="pending", message=RECONCILIATION_REQUIRED)
            raise MergeError(RECONCILIATION_REQUIRED) from exc
        _record_outcome(deployment, status="failed", message=message)
        raise MergeError(message) from exc

    merge_sha = ""
    try:
        response = requests.put(
            repo_url + endpoint + "/merge", headers=github.github_headers(token),
            json={"sha": context["head_commit_sha"], "merge_method": "merge"},
            timeout=(5, 20), allow_redirects=False,
        )
        if response.status_code == 200:
            result = response.json()
            if result["merged"] is True:
                merge_sha = result["sha"]
                if not re.fullmatch(r"[a-f0-9]{40}", merge_sha):
                    raise MergeError(RECONCILIATION_REQUIRED)
                _verify_result(get, endpoint, context, merge_sha, tree)
            rejected = result["merged"] is False
        else:
            rejected = response.status_code in {401, 403, 404, 405, 409, 422, 429}
    except (requests.RequestException, *GITHUB_READ_ERRORS, MergeError) as exc:
        _record_outcome(deployment, status="pending", message=RECONCILIATION_REQUIRED)
        raise MergeError(RECONCILIATION_REQUIRED) from exc

    if merge_sha:
        _record_outcome(deployment, status="deploying", merge_sha=merge_sha)
        return

    if rejected and _confirmed_rejection(get, endpoint, context):
        status = response.status_code
        message = "GitHub reported a merge conflict." if status == 409 else "GitHub declined the merge."
        _record_outcome(deployment, status="failed", message=message)
        raise MergeError(message)

    _record_outcome(deployment, status="pending", message=RECONCILIATION_REQUIRED)
    raise MergeError(RECONCILIATION_REQUIRED)


class LiveVerificationError(MergeError):
    def __init__(self, message, outcome="unsafe"):
        super().__init__(message)
        self.outcome = outcome


LIVE_AUDIT = "live_deployment_verification"
LIVE_CHECK_SECONDS = 45


def _registered_pages_url(site):
    if (
        not re.fullmatch(r"[a-zA-Z0-9](?:[a-zA-Z0-9-]{0,37}[a-zA-Z0-9])?", site.github_owner)
        or not re.fullmatch(r"[a-zA-Z0-9_.-]{1,100}", site.github_repo)
        or site.github_repo in {".", ".."}
    ):
        raise LiveVerificationError("The registered GitHub Pages identity is invalid.")
    expected = f"https://{site.github_owner.lower()}.github.io/{site.github_repo}"
    if site.live_url not in {expected, expected + "/"}:
        raise LiveVerificationError("The registered URL does not match the authorized GitHub Pages site.")
    return expected + "/"


def _live_identity(deployment, reviewer, *, lock_membership=False, historical=False):
    run = deployment.ai_run
    request = deployment.change_request
    site = deployment.site
    if (
        deployment.deployment_type != "deployment"
        or deployment.status not in {"deploying", "live"}
        or deployment.status != request.status
        or (deployment.status == "deploying" and (deployment.deployed_at or request.live_at))
        or deployment.rollback_of_id
        or deployment.approved_by_id != reviewer.pk
        or request.site_id != site.pk
        or run.change_request_id != request.pk
        or {run.workspace_id, request.workspace_id, site.workspace_id} != {deployment.workspace_id}
        or deployment.previous_commit_sha != run.base_commit_sha
        or not all(re.fullmatch(r"[a-f0-9]{40}", sha) for sha in (
            deployment.previous_commit_sha, deployment.deployed_commit_sha, run.head_commit_sha,
        ))
        or deployment.deployed_commit_sha in {run.base_commit_sha, run.head_commit_sha}
        or (not historical and (
            Deployment.objects.filter(site=site, pk__gt=deployment.pk).exclude(status="failed").exists()
            or Deployment.objects.filter(site=site, status__in=["pending", "deploying"]).exclude(pk=deployment.pk).exists()
        ))
    ):
        raise LiveVerificationError("This deployment is not eligible for live verification.")

    # The approval digest contains the original review-ready request status.
    # Recompute it on a copy after independently checking the actual status.
    evidence_run = copy(run)
    evidence_run.change_request = copy(request)
    evidence_run.change_request.status = {
        "completed": "needs_human_review", "needs_human": "needs_human",
    }.get(run.status, "")
    review, context, digest = verified_approval(evidence_run, reviewer, lock_membership=lock_membership)

    logs = ToolCallLog.objects.filter(
        workspace_id=deployment.workspace_id, ai_run=run, arguments__deployment_id=deployment.pk,
    )
    reservation = list(logs.filter(tool_name="reviewer_merge_reserved", status="success")[:2])
    result = list(logs.filter(tool_name="reviewer_merge_result")[:2])
    reservation_fields = {
        "review_id": review.pk, "pull_request_number": run.pull_request_number,
        "base_commit_sha": run.base_commit_sha, "head_commit_sha": run.head_commit_sha,
    }
    result_fields = {
        "reviewer_id": reviewer.pk, "previous_commit_sha": run.base_commit_sha,
        "merge_commit_sha": deployment.deployed_commit_sha,
    }
    if (
        len(reservation) != 1 or len(result) != 1 or result[0].status != "success"
        or reservation[0].pk >= result[0].pk
        or any(reservation[0].arguments.get(k) != v for k, v in reservation_fields.items())
        or any(result[0].arguments.get(k) != v for k, v in result_fields.items())
    ):
        raise LiveVerificationError("Verified merge evidence is missing or inconsistent.")
    live_url = _registered_pages_url(site)
    if deployment.live_url not in {live_url, live_url.rstrip("/")}:
        raise LiveVerificationError("The registered website changed after the merge.")
    if deployment.status == "live" and (
        not deployment.deployed_at or request.live_at != deployment.deployed_at
        or logs.filter(
            tool_name=LIVE_AUDIT, status="success",
            arguments__expected_merged_sha=deployment.deployed_commit_sha,
        ).count() != 1
    ):
        raise LiveVerificationError("The recorded live deployment lacks verification evidence.")
    return context, digest, reservation[0].pk, result[0].pk, live_url


def verified_live_change(deployment, *, historical=False):
    if deployment.status != "live" or deployment.error_message:
        raise LiveVerificationError("A verified live deployment is required.")
    context, digest, _, merge_result_id, live_url = _live_identity(
        deployment, deployment.approved_by, historical=historical,
    )
    audit = ToolCallLog.objects.filter(
        workspace_id=deployment.workspace_id, ai_run_id=deployment.ai_run_id,
        tool_name=LIVE_AUDIT, arguments__deployment_id=deployment.pk,
    ).order_by("-id").first()
    evidence = audit.arguments if audit and isinstance(audit.arguments, dict) else {}
    sha = deployment.deployed_commit_sha
    published_statuses = {"legacy": "built", "workflow": "success"}
    method = evidence.get("publication_method")
    expected_status = published_statuses.get(method) if isinstance(method, str) else None
    if (
        not audit or audit.status != "success" or audit.pk <= merge_result_id
        or evidence.get("ai_run_id") != deployment.ai_run_id
        or evidence.get("pull_request_number") != context["pull_request_number"]
        or evidence.get("expected_merged_sha") != sha or evidence.get("observed_publication_sha") != sha
        or evidence.get("outcome") != "live" or evidence.get("live_content") != "exact_match"
        or not expected_status or evidence.get("publication_status") != expected_status
        or evidence.get("verified_at") != deployment.deployed_at.isoformat()
    ):
        raise LiveVerificationError("The recorded publication evidence is incomplete or inconsistent.")

    files = evidence.get("checked_files")
    if not isinstance(files, list) or any(
        not isinstance(item, dict) or not isinstance(item.get("path"), str)
        or not isinstance(item.get("expected_sha256"), str)
        or not re.fullmatch(r"[a-f0-9]{64}", item["expected_sha256"])
        or item.get("observed_sha256") != item["expected_sha256"]
        for item in files
    ) or sorted(item["path"] for item in files) != sorted(context["changed_files"]):
        raise LiveVerificationError("The public file verification evidence is inconsistent.")

    return context, digest, live_url, evidence


def verified_live_notification_url(deployment):
    """Resolve a client link from the committed approval, merge and publication evidence."""
    context, _, live_url, evidence = verified_live_change(deployment)
    # Earlier evidence did not retain the publication source, so use the
    # verified website root when the URL of an individual page is unknown.
    source = evidence.get("publication_source")
    target = deployment.change_request.target_page
    if source in ("/", "/docs") and target in context["target_pages"] and target in context["changed_files"]:
        prefix = "docs/" if source == "/docs" else ""
        if is_allowed_path(target) and target.lower().endswith((".html", ".htm")) and target.startswith(prefix):
            return live_url + quote(target.removeprefix(prefix), safe="/")
    return live_url


def get_pages_deployment_status(get, context, sha, live_url, evidence):
    pages = get("/pages")
    if (
        pages.get("html_url") not in {live_url, live_url.rstrip("/")}
        or pages.get("public") is not True or pages.get("cname")
    ):
        raise LiveVerificationError("GitHub Pages does not match the registered public website.")
    method = pages.get("build_type")
    evidence["publication_method"] = method
    source = pages.get("source")
    if source and (source.get("branch") != context["base_branch"] or source.get("path") not in {"/", "/docs"}):
        raise LiveVerificationError("GitHub Pages uses an unsupported publication source.")
    if method == "legacy" and source:
        build = get("/pages/builds/latest")
        observed = build.get("commit")
        state = build.get("status")
        success, failure = {"built"}, {"errored"}
    elif method == "workflow":
        deployments = get("/deployments", {"environment": "github-pages", "per_page": 1})
        if not deployments:
            raise LiveVerificationError("The GitHub Pages deployment is pending.", "pending")
        published = deployments[0]
        if published.get("environment") != "github-pages" or not isinstance(published.get("id"), int):
            raise LiveVerificationError("No authorized GitHub Pages environment was verified.", "unavailable")
        observed = published.get("sha")
        states = get(f'/deployments/{published["id"]}/statuses', {"per_page": 1})
        state = states[0].get("state") if states else "pending"
        if states and (
            states[0].get("environment") != "github-pages"
            or state == "success" and states[0].get("environment_url") not in {live_url, live_url.rstrip("/")}
        ):
            raise LiveVerificationError("The GitHub deployment status targets a different website.")
        success, failure = {"success"}, {"error", "failure"}
    else:
        raise LiveVerificationError("GitHub Pages publication configuration is unsupported.", "unavailable")

    evidence["observed_publication_sha"] = observed
    evidence["publication_status"] = state
    if observed != sha:
        raise LiveVerificationError("GitHub Pages has not published the verified merge commit.", "pending")
    if state in failure:
        raise LiveVerificationError("GitHub Pages reported a publication failure for this commit.", "failed")
    if state in {"pending", "queued", "building", "in_progress"}:
        raise LiveVerificationError("GitHub Pages publication is pending.", "pending")
    if state not in success:
        raise LiveVerificationError("GitHub Pages publication could not be confirmed.", "unavailable")
    return source["path"] if source else "/"


def _check_live_deadline(deadline):
    if time.monotonic() >= deadline:
        raise LiveVerificationError("Live verification timed out. Check again later.", "unavailable")


def verify_live_website_content(get, live_url, sha, paths, source, evidence, deadline):
    prefix = source.strip("/") + "/" if source != "/" else ""
    if not paths or any(not is_allowed_path(path) or not path.startswith(prefix) for path in paths):
        raise LiveVerificationError("The approved change includes a file outside the supported public static scope.")

    with requests.Session() as session:
        session.trust_env = False
        for path in paths:
            encoded_path = quote(path, safe="/")
            item = get(f"/contents/{encoded_path}", {"ref": sha})
            if (
                item.get("type") != "file" or item.get("path") != path
                or item.get("encoding") != "base64" or not 0 <= item["size"] <= MAX_FILE_BYTES
            ):
                raise LiveVerificationError("A required file could not be verified at the merged commit.")
            expected = base64.b64decode(item["content"].replace("\n", ""), validate=True)
            if len(expected) != item["size"]:
                raise LiveVerificationError("GitHub returned incomplete committed file content.")

            checked = {
                "path": path, "expected_sha256": hashlib.sha256(expected).hexdigest(),
                "observed_sha256": None,
            }
            evidence["checked_files"].append(checked)
            _check_live_deadline(deadline)
            public_path = quote(path.removeprefix(prefix), safe="/")
            session.cookies.clear()
            with session.get(
                live_url + public_path, params={"changedesk": sha}, stream=True,
                headers={"Cache-Control": "no-cache"}, timeout=(4, 6), allow_redirects=False,
            ) as response:
                if 300 <= response.status_code < 400:
                    raise LiveVerificationError("The public site returned an unexpected redirect.")
                if response.status_code != 200:
                    raise LiveVerificationError("A required public file is unavailable.", "pending")
                observed = bytearray()
                for chunk in response.iter_content(chunk_size=8192):
                    _check_live_deadline(deadline)
                    observed.extend(chunk)
                    if len(observed) > MAX_FILE_BYTES:
                        raise LiveVerificationError("A public file exceeded the verification size limit.")
            checked["observed_sha256"] = hashlib.sha256(observed).hexdigest()
            if observed != expected:
                evidence["live_content"] = "different"
                raise LiveVerificationError("Public file content differs from the verified commit.", "pending")
    evidence["live_content"] = "exact_match"


def _save_live_check(deployment, reviewer, identity, evidence, outcome, message, *, sha):
    try:
        with transaction.atomic():
            site = ClientSite.objects.select_for_update().get(pk=deployment.site_id)
            request = ChangeRequest.objects.select_for_update().get(pk=deployment.change_request_id)
            run = AIRun.objects.select_for_update().get(pk=deployment.ai_run_id)
            run.change_plan = ChangePlan.objects.select_for_update().get(pk=run.change_plan_id)
            current = Deployment.objects.select_for_update().get(pk=deployment.pk)
            if (
                current.site_id != site.pk or current.change_request_id != request.pk
                or current.ai_run_id != run.pk or run.change_request_id != request.pk
            ):
                raise LiveVerificationError("Deployment identity changed during verification.")
            current.site, current.change_request, current.ai_run = site, request, run
            run.change_request = request
            if current.deployed_commit_sha != sha or _live_identity(current, reviewer, lock_membership=True) != identity:
                raise LiveVerificationError("Deployment evidence changed during verification.")
            if current.status == "live":
                return "The website is already verified live."

            checked_at = timezone.now()
            current.error_message = "" if outcome == "live" else message
            if outcome == "live":
                current.status = request.status = "live"
                current.live_url = identity[-1]
                current.deployed_at = request.live_at = checked_at
            elif outcome == "failed":
                current.status = request.status = "failed"
            current.save(update_fields=["error_message", "status", "live_url", "deployed_at"])
            if outcome in {"live", "failed"}:
                request.save(update_fields=["status", "live_at", "updated_at"])
            ToolCallLog.objects.create(
                workspace_id=current.workspace_id, ai_run=run, tool_name=LIVE_AUDIT,
                status="success" if outcome == "live" else "failed", result_summary=message,
                arguments={
                    "deployment_id": current.pk, "ai_run_id": run.pk,
                    "pull_request_number": run.pull_request_number, "expected_merged_sha": sha,
                    **evidence, "verified_at": checked_at.isoformat(), "outcome": outcome,
                },
            )
            if outcome == "live" and request.source == "email":
                ToolCallLog.objects.create(
                    workspace_id=current.workspace_id, ai_run=run, tool_name="workflow_live_due",
                    status="success", arguments={"deployment_id": current.pk, "deployed_commit_sha": sha},
                    result_summary="Verified deployment eligible for live notification processing.",
                )
    except (DatabaseError, Deployment.DoesNotExist, AIRun.DoesNotExist, ChangeRequest.DoesNotExist,
            ClientSite.DoesNotExist, ChangePlan.DoesNotExist) as exc:
        raise LiveVerificationError("The verification result could not be saved. Check again later.", "unavailable") from exc
    return message


def verify_live_deployment(deployment, reviewer):
    identity = _live_identity(deployment, reviewer)
    if deployment.status == "live":
        return "The website is already verified live."

    context, _, _, _, live_url = identity
    sha = deployment.deployed_commit_sha
    deadline = time.monotonic() + LIVE_CHECK_SECONDS
    evidence = {
        "observed_publication_sha": None, "publication_status": "unverified",
        "live_content": "unchecked", "checked_files": [],
    }
    outcome, message = "live", "GitHub Pages publication and public file contents are verified live."
    try:
        repo_url, token = github.github_repository_access(deployment.site)

        def get(endpoint, params=None):
            _check_live_deadline(deadline)
            return github._github_get(repo_url, token, endpoint, params=params)

        repo = get("")
        if (
            repo["full_name"].lower() != f'{context["owner"]}/{context["repository"]}'.lower()
            or repo["default_branch"] != context["base_branch"]
        ):
            raise LiveVerificationError("GitHub repository identity or main branch changed.")
        head = context["head_commit_sha"]
        commit = get(f"/git/commits/{head}")
        tree = commit["tree"]["sha"]
        if commit["sha"] != head or not re.fullmatch(r"[a-f0-9]{40}", tree):
            raise LiveVerificationError("The approved commit tree could not be verified.")
        if _branch_head(get, context) != sha:
            raise LiveVerificationError("Main no longer points to the exact verified merge commit.")
        _verify_result(get, f'/pulls/{context["pull_request_number"]}', context, sha, tree)
        source = get_pages_deployment_status(get, context, sha, live_url, evidence)
        evidence["publication_source"] = source
        verify_live_website_content(get, live_url, sha, context["changed_files"], source, evidence, deadline)
        if _branch_head(get, context) != sha:
            raise LiveVerificationError("Main changed while verifying the public website.")
    except LiveVerificationError as exc:
        outcome, message = exc.outcome, str(exc)
    except MergeError:
        outcome, message = "unsafe", "GitHub could not confirm the recorded merge and its approved tree."
    except (requests.RequestException, *GITHUB_READ_ERRORS):
        outcome, message = "unavailable", "GitHub Pages or the public website could not be checked. Check again later."
    return _save_live_check(deployment, reviewer, identity, evidence, outcome, message, sha=sha)
