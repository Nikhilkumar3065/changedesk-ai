"""Plan and publish an exact reversal of one previously verified change."""

import base64
import hashlib
import re
import time
from difflib import SequenceMatcher
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import quote

import requests
from django.core.exceptions import ObjectDoesNotExist
from django.db import DatabaseError, connection, models, transaction
from django.utils import timezone

from core.models import ChangeRequest, ClientSite, Deployment, ToolCallLog, WorkspaceMember
from core.permissions import has_permission
from core.services.deployment_service import (
    GITHUB_READ_ERRORS, LIVE_CHECK_SECONDS, LiveVerificationError, MergeError,
    _branch_head, _check_open_pr, _verify_result, get_pages_deployment_status,
    verified_live_change, verify_live_website_content,
)
from core.services.github_service import MAX_FILE_BYTES
from core.services.image_assets import image_format, inspect_image
from core.services.planning_service import is_allowed_path
from core.services.preview_service import _download_archive, _extract_archive
from core.services.repair_publish_service import REPAIR_MUTATION
from core.services.validation_context import GITHUB_API, _github_get, github_headers, github_repository_access
from core.services.validation_service import check_html_page

ROLLBACK_RESERVED = "rollback_reserved"
ROLLBACK_PREPARED = "rollback_prepared"
ROLLBACK_RESULT = "rollback_result"
ROLLBACK_LIVE = "rollback_live_verification"
ROLLBACK_RECONCILIATION = "The GitHub rollback outcome could not be verified. Reconciliation is required before another operation."
CONFLICT = "The selected change overlaps later content or cannot be reversed unambiguously."
SHA = re.compile(r"[a-f0-9]{40}")


def scoped_deployments(workspace):
    return Deployment.objects.select_related("site", "change_request", "ai_run__change_plan", "approved_by").filter(
        workspace=workspace, site__workspace=workspace, change_request__workspace=workspace,
        ai_run__workspace=workspace, ai_run__change_plan__workspace=workspace,
        change_request__site_id=models.F("site_id"), ai_run__change_request_id=models.F("change_request_id"),
        ai_run__change_plan__change_request_id=models.F("change_request_id"),
    )


def _rollback_reviewer(deployment, reviewer, *, lock=False):
    members = WorkspaceMember.objects.filter(workspace_id=deployment.workspace_id, user=reviewer)
    if lock:
        members = members.select_for_update()
    if not reviewer.is_active or not has_permission(members.first(), "rollback_changes"):
        raise MergeError("Only an active Reviewer with rollback permission can perform this action.")


def rollback_eligibility(deployment, reviewer, *, lock=False):
    _rollback_reviewer(deployment, reviewer, lock=lock)
    if Deployment.objects.filter(rollback_of=deployment, status="live").exists():
        raise MergeError("This change has already been rolled back.")
    if deployment.deployment_type != "deployment" or deployment.status != "live":
        raise MergeError("Undo is available after the original deployment is verified live.")
    if Deployment.objects.filter(site_id=deployment.site_id, status__in=("pending", "deploying")).exists():
        raise MergeError("This website has an unresolved deployment or rollback.")
    try:
        return verified_live_change(deployment, historical=True)
    except (MergeError, *GITHUB_READ_ERRORS):
        raise MergeError("The original live deployment and its approval evidence could not be verified.") from None


def _edits(base, target):
    return [
        (start, end, target[new_start:new_end])
        for tag, start, end, new_start, new_end in SequenceMatcher(None, base, target, autojunk=False).get_opcodes()
        if tag != "equal"
    ]


def _overlap(first, second):
    start, end, _ = first
    other_start, other_end, _ = second
    if start == end or other_start == other_end:
        return max(start, other_start) <= min(end, other_end)
    return max(start, other_start) < min(end, other_end)


def reverse_file(previous, deployed, current):
    """Combine the original inverse and later edits in the deployed file's coordinates."""
    if current == deployed:
        return previous
    if current == previous:
        raise MergeError(CONFLICT)
    base, old, later = [content.splitlines(keepends=True) for content in (deployed, previous, current)]
    if max(map(len, (base, old, later))) > 4000 or not base:
        raise MergeError(CONFLICT)
    inverse, retained = _edits(base, old), _edits(base, later)
    if any(_overlap(change, later_change) for change in inverse for later_change in retained):
        raise MergeError(CONFLICT)

    # Refuse to align repeated hunks with indistinguishable local context.
    for start, end, _ in inverse + retained:
        anchor = base[max(start - 1, 0):end + 1]
        if sum(base[index:index + len(anchor)] == anchor for index in range(len(base))) != 1:
            raise MergeError(CONFLICT)

    result = []
    cursor = 0
    for start, end, replacement in sorted(inverse + retained):
        result.extend(base[cursor:start])
        result.extend(replacement)
        cursor = end
    return b"".join(result + base[cursor:])


def _commit(get, sha):
    if not isinstance(sha, str) or not SHA.fullmatch(sha):
        raise MergeError("A required commit SHA is invalid.")
    record = get(f"/git/commits/{sha}")
    if record["sha"] != sha or not SHA.fullmatch(record["tree"]["sha"]):
        raise MergeError("A required commit could not be verified.")
    return record


def _tree(get, tree_sha):
    result = get(f"/git/trees/{tree_sha}", {"recursive": "1"})
    if result["sha"] != tree_sha or result.get("truncated") is not False:
        raise MergeError("The complete repository tree could not be verified.")
    tree = result["tree"]
    entries = {
        entry["path"]: (entry["type"], entry["mode"], None if entry["type"] == "tree" else entry["sha"])
        for entry in tree
    }
    if len(entries) != len(tree) or len(tree) > 5000:
        raise MergeError("The repository tree exceeds the supported rollback scope.")
    return entries


def _blob_sha(content):
    return hashlib.sha1(f"blob {len(content)}\0".encode() + content, usedforsecurity=False).hexdigest()


def _blob(get, sha, path):
    if not SHA.fullmatch(sha):
        raise MergeError("A rollback file has an invalid blob identity.")
    blob = get(f"/git/blobs/{sha}")
    if blob["sha"] != sha or blob["encoding"] != "base64" or not 0 <= blob["size"] <= MAX_FILE_BYTES:
        raise MergeError("A rollback file is unsupported.")
    content = base64.b64decode(blob["content"].replace("\n", ""), validate=True)
    if len(content) != blob["size"] or _blob_sha(content) != sha:
        raise MergeError("A rollback file blob could not be verified.")
    if image_format(path):
        inspect_image(path, content)
    elif b"\0" in content:
        raise MergeError("A rollback file could not be verified as text.")
    else:
        content.decode("utf-8")
    return content


def _prepare_reversal(get, original, context, base):
    previous = original.previous_commit_sha
    deployed = original.deployed_commit_sha
    if base != deployed:
        ancestry = get(f"/compare/{deployed}...{base}")
        if ancestry["status"] != "ahead" or ancestry["merge_base_commit"]["sha"] != deployed:
            raise MergeError("Current main does not descend from the selected live deployment.")

    commit = _commit(get, deployed)
    original_head = _commit(get, context["head_commit_sha"])
    _verify_result(get, f'/pulls/{context["pull_request_number"]}', context, deployed, original_head["tree"]["sha"])
    before = _tree(get, _commit(get, previous)["tree"]["sha"])
    after = _tree(get, commit["tree"]["sha"])
    current = _tree(get, _commit(get, base)["tree"]["sha"])
    paths = {path for path in before.keys() | after.keys() if before.get(path) != after.get(path)}
    if not paths or paths != set(context["changed_files"]) or len(paths) > 20:
        raise MergeError("The actual deployment changes do not match the approved rollback scope.")

    expected = current.copy()
    updated = {}
    for path in sorted(paths):
        old, new, now = before.get(path), after.get(path), current.get(path)
        if (
            not is_allowed_path(path) or not old or not new or not now
            or old[:2] != new[:2] or now[:2] != new[:2]
            or new[0] != "blob" or new[1] not in {"100644", "100755"}
        ):
            raise MergeError("The selected file was removed, replaced, or changed type; rollback is unsafe.")
        blobs = {sha: _blob(get, sha, path) for sha in {old[2], new[2], now[2]}}
        if image_format(path):
            if now[2] != new[2]:
                raise MergeError(CONFLICT)
            result = blobs[old[2]]
        else:
            result = reverse_file(blobs[old[2]], blobs[new[2]], blobs[now[2]])
        if result == blobs[now[2]] or len(result) > MAX_FILE_BYTES:
            raise MergeError(CONFLICT)
        updated[path] = result
        expected[path] = (*now[:2], _blob_sha(result))
    return updated, expected


def _validate_reversal(context, base, updated, live_url, *, source=None):
    pages = sorted(set(context["target_pages"]) | set(updated))
    pages = [page for page in pages if is_allowed_path(page) and page.lower().endswith((".html", ".htm"))]
    findings = []
    with TemporaryDirectory(prefix="changedesk-rollback-") as directory:
        root = Path(directory)
        archive = root / "main.zip"
        website = root / "site"
        _download_archive({**context, "base_commit_sha": base}, base, archive)
        files = set(_extract_archive(archive, website))
        if not set(updated) <= files or not pages or not set(pages) <= files:
            raise MergeError("The current website snapshot cannot be validated for rollback.")
        if source is not None and (source not in ("/", "/docs") or (
            source == "/docs" and any(not path.startswith("docs/") for path in updated)
        )):
            raise MergeError("The rollback files are outside the registered publication source.")
        baseline = {page: check_html_page(website, page, live_url) for page in pages}
        for path, content in updated.items():
            (website / path).write_bytes(content)
        for page in pages:
            for check_type, outcome in check_html_page(website, page, live_url).items():
                if outcome["status"] == "error":
                    raise MergeError("An HTML check could not complete for the rollback.")
                if outcome["status"] != "passed":
                    findings.append({
                        "page": page, "check": check_type, "status": outcome["status"],
                        "before": baseline[page][check_type]["status"],
                    })
    return findings


def _repo(site, context):
    repo_url, token = github_repository_access(site)

    def get(endpoint, params=None):
        return _github_get(repo_url, token, endpoint, params=params)

    repo = get("")
    if (
        repo["full_name"].lower() != f'{context["owner"]}/{context["repository"]}'.lower()
        or repo["default_branch"] != context["base_branch"] or repo.get("allow_merge_commit") is not True
    ):
        raise MergeError("The repository or registered main branch could not be verified.")
    return repo_url, token, get


def _audit(deployment, tool_name, status, summary, **arguments):
    return ToolCallLog.objects.create(
        workspace_id=deployment.workspace_id, ai_run_id=deployment.ai_run_id,
        tool_name=tool_name, status=status, result_summary=summary,
        arguments={"deployment_id": deployment.pk, "rollback_of": deployment.rollback_of_id, **arguments},
    )


def _reserve(original, reviewer, reason, base, approval, expected):
    with transaction.atomic(durable=True):
        ClientSite.objects.select_for_update().get(pk=original.site_id, workspace_id=original.workspace_id)
        ChangeRequest.objects.select_for_update().get(pk=original.change_request_id, workspace_id=original.workspace_id)
        current = scoped_deployments(original.workspace).get(pk=original.pk)
        if rollback_eligibility(current, reviewer, lock=True) != approval:
            raise MergeError("The approved live deployment changed before rollback reservation.")
        rollback = Deployment.objects.create(
            workspace_id=current.workspace_id, site_id=current.site_id, change_request_id=current.change_request_id,
            ai_run_id=current.ai_run_id, approved_by=reviewer, deployment_type="rollback", rollback_of=current,
            previous_commit_sha=base, live_url=approval[2], status="pending",
        )
        _audit(
            rollback, ROLLBACK_RESERVED, "success", "Reviewer authorized an individual rollback.",
            reviewer_id=reviewer.pk, authorized_at=timezone.now().isoformat(), reason=reason,
            branch=f"ai/rollback-{rollback.pk}",
            base_commit_sha=base, original_commit_sha=current.deployed_commit_sha,
            approval_digest=approval[1], expected_blobs=expected,
        )
    return rollback


def _result(rollback, status, message, *, sha=""):
    try:
        with transaction.atomic(durable=True):
            ClientSite.objects.select_for_update().get(pk=rollback.site_id)
            row = Deployment.objects.select_for_update().get(pk=rollback.pk, status="pending")
            row.status, row.error_message, row.deployed_commit_sha = status, message, sha
            row.save(update_fields=["status", "error_message", "deployed_commit_sha"])
            _audit(
                row, ROLLBACK_RESULT, "success" if status == "deploying" else "failed",
                message or "Rollback merged. Live verification is pending.",
                merge_commit_sha=sha, outcome=status,
            )
        return row
    except (DatabaseError, ObjectDoesNotExist):
        raise MergeError(ROLLBACK_RECONCILIATION) from None


def _write(method, url, token, payload, status):
    response = requests.request(
        method, url, headers=github_headers(token), json=payload, timeout=(5, 20), allow_redirects=False,
    )
    if response.status_code != status:
        raise MergeError(ROLLBACK_RECONCILIATION)
    return response.json()


def _check_pending_authorization(rollback, context):
    current = scoped_deployments(rollback.workspace).filter(pk=rollback.pk, status="pending").first()
    if not current or current.rollback_of_id != rollback.rollback_of_id:
        raise MergeError("The rollback reservation changed.")
    _rollback_reviewer(current, current.approved_by)
    approved_context, digest, _, _ = verified_live_change(current.rollback_of, historical=True)
    if approved_context != context or not ToolCallLog.objects.filter(
        workspace_id=current.workspace_id, ai_run_id=current.ai_run_id, tool_name=ROLLBACK_RESERVED,
        status="success", arguments__deployment_id=current.pk, arguments__approval_digest=digest,
        arguments__reviewer_id=current.approved_by_id, arguments__base_commit_sha=current.previous_commit_sha,
    ).exists():
        raise MergeError("The rollback authorization or original approval changed.")


def _publish(rollback, context, updated, expected, findings, repo_url, token, get):
    base = rollback.previous_commit_sha
    branch = f"ai/rollback-{rollback.pk}"
    ref = f"refs/heads/{branch}"
    created = _write("POST", repo_url + "/git/refs", token, {"ref": ref, "sha": base}, 201)
    if created["ref"] != ref or created["object"]["sha"] != base:
        raise MergeError(ROLLBACK_RECONCILIATION)
    commit = _write("POST", GITHUB_API + "/graphql", token, {
        "query": REPAIR_MUTATION,
        "variables": {"input": {
            "branch": {"repositoryNameWithOwner": f'{context["owner"]}/{context["repository"]}', "branchName": branch},
            "expectedHeadOid": base,
            "message": {"headline": f"Revert deployed change #{rollback.change_request_id}"},
            "fileChanges": {"additions": [
                {"path": path, "contents": base64.b64encode(content).decode("ascii")}
                for path, content in updated.items()
            ]},
        }},
    }, 200)
    if commit.get("errors"):
        raise MergeError(ROLLBACK_RECONCILIATION)
    head = commit["data"]["createCommitOnBranch"]["commit"]["oid"]
    prepared = _commit(get, head)
    tree = prepared["tree"]["sha"]
    if [parent["sha"] for parent in prepared["parents"]] != [base] or _tree(get, tree) != expected:
        raise MergeError(ROLLBACK_RECONCILIATION)
    if _branch_head(get, context) != base:
        raise MergeError("Main changed after rollback preparation. No rollback merge was submitted.")

    pr = _write("POST", repo_url + "/pulls", token, {
        "head": branch, "base": context["base_branch"],
        "title": f"Roll back change #{rollback.change_request_id}",
        "body": f"Reviewer-authorized reversal of deployment #{rollback.rollback_of_id}.",
    }, 201)
    number = pr["number"]
    if type(number) is not int or number < 1:
        raise MergeError(ROLLBACK_RECONCILIATION)
    endpoint = f"/pulls/{number}"
    pr_context = {
        **context, "base_commit_sha": base, "ai_branch": branch, "head_commit_sha": head,
        "pull_request_number": number,
        "pull_request_url": f'https://github.com/{context["owner"]}/{context["repository"]}/pull/{number}',
    }
    _audit(
        rollback, ROLLBACK_PREPARED, "success", "Exact rollback tree verified on the isolated branch.",
        head_commit_sha=head, base_commit_sha=base, tree_sha=tree, pull_request_number=number,
        pull_request_url=pr_context["pull_request_url"], branch=branch, findings=findings,
    )
    # GitHub can report a null mergeability result while computing it.
    for attempt in range(4):
        if get(endpoint).get("mergeable") is not None or attempt == 3:
            break
        time.sleep(1)
    _check_pending_authorization(rollback, context)
    _check_open_pr(get, endpoint, pr_context)
    if _branch_head(get, context) != base:
        raise MergeError("Main changed before the rollback merge. No rollback merge was submitted.")
    result = _write(
        "PUT", repo_url + endpoint + "/merge", token, {"sha": head, "merge_method": "merge"}, 200,
    )
    sha = result["sha"]
    if result["merged"] is not True or not SHA.fullmatch(sha):
        raise MergeError(ROLLBACK_RECONCILIATION)
    _verify_result(get, endpoint, pr_context, sha, tree)
    return sha


def rollback_change(original, reviewer, reason, *, confirmed):
    if connection.in_atomic_block:
        raise MergeError("Rollback requires a separately committed authorization.")
    reason = reason.strip()
    if not confirmed or not reason or len(reason) > 4000 or "\0" in reason:
        raise MergeError("Enter a rollback reason and confirm the rollback.")
    approval = rollback_eligibility(original, reviewer)
    context, _, live_url, publication = approval
    try:
        repo_url, token, get = _repo(original.site, context)
        base = _branch_head(get, context)
        if not SHA.fullmatch(base):
            raise MergeError("Current main could not be verified.")
        updated, expected = _prepare_reversal(get, original, context, base)
        findings = _validate_reversal(context, base, updated, live_url, source=publication.get("publication_source"))
    except (MergeError, *GITHUB_READ_ERRORS, OSError) as error:
        message = str(error) if isinstance(error, MergeError) else "The rollback could not be prepared from verified repository data."
        ToolCallLog.objects.create(
            workspace_id=original.workspace_id, ai_run_id=original.ai_run_id, tool_name="rollback_preflight",
            status="failed", result_summary=message,
            arguments={"original_deployment_id": original.pk, "reviewer_id": reviewer.pk},
        )
        raise MergeError(message) from None

    try:
        rollback = _reserve(
            original, reviewer, reason, base, approval, {path: expected[path][2] for path in updated},
        )
    except (DatabaseError, ObjectDoesNotExist):
        raise MergeError("The rollback authorization could not be reserved.") from None
    try:
        if _branch_head(get, context) != base:
            raise MergeError("Main changed before rollback publication. No GitHub write was submitted.")
    except (MergeError, *GITHUB_READ_ERRORS) as error:
        message = "Main changed or could not be rechecked. No GitHub write was submitted."
        _result(rollback, "failed", message)
        raise MergeError(message) from error

    try:
        sha = _publish(rollback, context, updated, expected, findings, repo_url, token, get)
    except (requests.RequestException, MergeError, *GITHUB_READ_ERRORS) as error:
        # An isolated branch or PR may already exist, or GitHub may have
        # processed a timed-out merge. Keep the durable reservation held.
        message = ROLLBACK_RECONCILIATION
        if isinstance(error, MergeError) and str(error).startswith("Main changed"):
            message = f"{error} {ROLLBACK_RECONCILIATION}"
        _result(rollback, "pending", message)
        raise MergeError(message) from None
    return _result(rollback, "deploying", "", sha=sha)


def _verification_context(rollback, reviewer):
    _rollback_reviewer(rollback, reviewer)
    original = rollback.rollback_of
    if (
        rollback.deployment_type != "rollback" or rollback.status != "deploying"
        or not original or rollback.approved_by_id != reviewer.pk or rollback.deployed_at
        or (original.workspace_id, original.site_id, original.change_request_id, original.ai_run_id)
        != (rollback.workspace_id, rollback.site_id, rollback.change_request_id, rollback.ai_run_id)
        or not SHA.fullmatch(rollback.previous_commit_sha) or not SHA.fullmatch(rollback.deployed_commit_sha)
    ):
        raise MergeError("No authorized merged rollback is ready for live verification.")
    context, digest, live_url, _ = verified_live_change(original, historical=True)
    logs = ToolCallLog.objects.filter(
        workspace_id=rollback.workspace_id, ai_run_id=rollback.ai_run_id, status="success",
        arguments__deployment_id=rollback.pk, arguments__rollback_of=original.pk,
    )
    reserved, prepared, result = [
        list(logs.filter(tool_name=kind).order_by("id")[:2])
        for kind in (ROLLBACK_RESERVED, ROLLBACK_PREPARED, ROLLBACK_RESULT)
    ]
    if any(len(items) != 1 for items in (reserved, prepared, result)):
        raise MergeError("The authorized rollback evidence is incomplete.")
    reservation, preparation, merged = (items[0] for items in (reserved, prepared, result))
    expected = reservation.arguments.get("expected_blobs")
    args = preparation.arguments
    if (
        not reservation.pk < preparation.pk < merged.pk
        or reservation.arguments.get("reviewer_id") != reviewer.pk
        or reservation.arguments.get("base_commit_sha") != rollback.previous_commit_sha
        or reservation.arguments.get("original_commit_sha") != original.deployed_commit_sha
        or reservation.arguments.get("approval_digest") != digest
        or not isinstance(expected, dict) or set(expected) != set(context["changed_files"])
        or any(not isinstance(sha, str) or not SHA.fullmatch(sha) for sha in expected.values())
        or args.get("base_commit_sha") != rollback.previous_commit_sha
        or args.get("branch") != f"ai/rollback-{rollback.pk}"
        or not SHA.fullmatch(args.get("tree_sha", ""))
        or not SHA.fullmatch(args.get("head_commit_sha", ""))
        or type(args.get("pull_request_number")) is not int or args["pull_request_number"] < 1
        or args.get("pull_request_url") != f'https://github.com/{context["owner"]}/{context["repository"]}/pull/{args["pull_request_number"]}'
        or merged.arguments.get("merge_commit_sha") != rollback.deployed_commit_sha
        or merged.arguments.get("outcome") != "deploying"
        or rollback.live_url != live_url
    ):
        raise MergeError("The authorized rollback evidence is inconsistent.")
    rollback_context = {
        **context, "base_commit_sha": rollback.previous_commit_sha,
        "head_commit_sha": args["head_commit_sha"], "ai_branch": args["branch"],
        "pull_request_number": args["pull_request_number"], "pull_request_url": args["pull_request_url"],
    }
    return rollback_context, args["tree_sha"], expected, live_url, rollback.deployed_commit_sha


def verify_live_rollback(rollback, reviewer):
    try:
        identity = _verification_context(rollback, reviewer)
    except GITHUB_READ_ERRORS:
        raise MergeError("The authorized rollback evidence is inconsistent.") from None
    context, tree, expected, live_url, sha = identity
    evidence = {
        "observed_publication_sha": None, "publication_status": "unverified",
        "live_content": "unchecked", "checked_files": [],
    }
    status = "live"
    message = "The rollback commit and its public website files are verified live."
    try:
        _, _, get = _repo(rollback.site, context)
        if _branch_head(get, context) != sha:
            raise LiveVerificationError("Main no longer points to the exact rollback commit.", "pending")
        _verify_result(get, f'/pulls/{context["pull_request_number"]}', context, sha, tree)
        entries = _tree(get, tree)
        if any(entries.get(path, (None, None, None))[2] != blob for path, blob in expected.items()):
            raise LiveVerificationError("The merged rollback files differ from the authorized reversal.")
        deadline = time.monotonic() + LIVE_CHECK_SECONDS
        source = get_pages_deployment_status(get, context, sha, live_url, evidence)
        verify_live_website_content(get, live_url, sha, sorted(expected), source, evidence, deadline)
        if _branch_head(get, context) != sha:
            raise LiveVerificationError("Main changed during rollback verification.")
    except LiveVerificationError as error:
        status, message = error.outcome, str(error)
    except (MergeError, *GITHUB_READ_ERRORS, requests.RequestException):
        status, message = "unavailable", "GitHub or the public website could not confirm the authorized rollback."

    with transaction.atomic():
        ClientSite.objects.select_for_update().get(pk=rollback.site_id, workspace_id=rollback.workspace_id)
        request = ChangeRequest.objects.select_for_update().get(
            pk=rollback.change_request_id, workspace_id=rollback.workspace_id,
        )
        current = scoped_deployments(rollback.workspace).get(pk=rollback.pk)
        if current.status == "live" and request.status == "rolled_back":
            return "The rollback is already verified live."
        try:
            unchanged = _verification_context(current, reviewer) == identity
        except GITHUB_READ_ERRORS:
            unchanged = False
        if not unchanged:
            raise MergeError("Rollback evidence changed during verification.")
        checked_at = timezone.now()
        current.error_message = "" if status == "live" else message
        if status == "live":
            current.status, current.deployed_at = "live", checked_at
            request.status = "rolled_back"
            request.save(update_fields=["status", "updated_at"])
        current.save(update_fields=["status", "deployed_at", "error_message"])
        _audit(
            current, ROLLBACK_LIVE, "success" if status == "live" else "failed", message,
            expected_merged_sha=sha, verified_at=checked_at.isoformat(), outcome=status, **evidence,
        )
    return message
