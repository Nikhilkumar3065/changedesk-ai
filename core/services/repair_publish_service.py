import base64
import re
import time
import requests

from urllib.parse import quote

from django.db import transaction

from core.models import AIRun, FileChange

from core.services.ai_service import (
    check_limits,
    validate_editor,
)

from core.services.preview_service import (
    _get_token,
)

from core.services.validation_context import (
    build_validation_context,
    _github_get,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)
from core.services.repair_scope import RepairVerificationError
from core.services.image_assets import image_format


REPAIR_MUTATION = """
mutation RepairCommit($input: CreateCommitOnBranchInput!) {
    createCommitOnBranch(input: $input) {
        commit {
            oid
        }
    }
}
"""


# ==========================================
# Publish repair to the exact existing head
# ==========================================

def publish_repair_commit(
    run,
    service,
    deadline,
):

    try:
        fresh_context = build_validation_context(
            workspace_id=run.workspace_id,
            run_id=run.id,
        )
    except GitHubSecurityError:
        raise RepairVerificationError(
            "Repair publishing context did not verify.",
            "publishing_context_rejected",
            stage="publishing_preflight",
        ) from None

    if fresh_context != service.context:

        raise RepairVerificationError(
            "Repair publishing context changed.",
            "publishing_context_changed",
            stage="publishing_preflight",
        )

    validate_editor(
        run.workspace_id,
        service.plan.approved_by_id,
    )

    run.refresh_from_db()

    if (
        not run.auto_fix_attempted
        or run.termination_reason != "repair_in_progress"
        or run.head_commit_sha != service.head_commit_sha
    ):

        raise RepairVerificationError(
            "Repair attempt is not reserved for this head.",
            "repair_reservation_mismatch",
            stage="publishing_preflight",
        )

    commit_input = service.build_commit_input()

    token = _get_token(fresh_context)

    check_limits(run, deadline)

    remaining = deadline - time.monotonic()

    try:

        response = requests.post(

            "https://api.github.com/graphql",

            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/json",
            },

            json={
                "query": REPAIR_MUTATION,
                "variables": {
                    "input": commit_input,
                },
            },

            timeout=(
                min(5, max(0.1, remaining)),
                max(0.1, remaining),
            ),

            allow_redirects=False,
        )

        if response.status_code != 200:

            raise GitHubServiceError(
                "GitHub repair publishing failed."
            )

        payload = response.json()

    except (requests.RequestException, ValueError):

        raise GitHubServiceError(
            "Repair publishing outcome could not be verified."
        ) from None

    if payload.get("errors"):

        raise GitHubServiceError(
            "GitHub rejected the repair commit."
        )

    new_sha = (
        ((payload.get("data") or {}).get(
            "createCommitOnBranch"
        ) or {}).get("commit") or {}
    ).get("oid", "")

    if (
        not re.fullmatch(r"[a-f0-9]{40}", new_sha)
        or new_sha == run.head_commit_sha
    ):

        raise GitHubServiceError(
            "Invalid repair commit response."
        )

    return new_sha


# ==========================================
# Verify actual committed files
# ==========================================

def verify_published_repair(
    run,
    service,
    new_sha,
):

    context = service.context

    token = _get_token(context)

    repo_url = (
        "https://api.github.com/repos/"
        f"{quote(context['owner'], safe='')}/"
        f"{quote(context['repository'], safe='')}"
    )

    commit = _github_get(
        repo_url,
        token,
        f"/commits/{new_sha}",
        params={"per_page": 100},
    )

    parents = [
        parent["sha"]
        for parent in commit.get("parents", [])
    ]

    if (
        commit.get("sha") != new_sha
        or parents != [service.head_commit_sha]
    ):

        raise GitHubSecurityError(
            "Unexpected repair commit ancestry."
        )

    staged = service.get_staged_files()

    commit_files = commit.get("files", [])

    if (
        len(commit_files) != len(staged)
        or {
            item["filename"]
            for item in commit_files
        } != set(staged)
        or any(
            item["status"] != "modified"
            for item in commit_files
        )
    ):

        raise GitHubSecurityError(
            "Unexpected committed repair files."
        )

    # Verify committed content matches staged content.

    for path, expected_content in staged.items():

        file_data = _github_get(
            repo_url,
            token,
            f"/contents/{quote(path, safe='/')}",
            params={"ref": new_sha},
        )

        if (
            file_data.get("type") != "file"
            or file_data.get("encoding") != "base64"
        ):

            raise GitHubSecurityError(
                "Unexpected committed file format."
            )

        actual_content = base64.b64decode(
            file_data["content"]
        )

        if actual_content != expected_content.encode("utf-8"):

            raise GitHubSecurityError(
                "Committed content differs from staged repair."
            )

    # Retrieve cumulative differences:
    # original base commit -> repaired AI head commit.

    comparison = _github_get(
        repo_url,
        token,
        f"/compare/{run.base_commit_sha}...{new_sha}",
    )

    if (
        comparison.get("status") != "ahead"
        or comparison.get(
            "merge_base_commit", {}
        ).get("sha") != run.base_commit_sha
    ):

        raise GitHubSecurityError(
            "Repair commit no longer matches the original base."
        )

    changed_files = comparison.get("files", [])

    if (
        len(changed_files) != len(context["changed_files"])
        or {
            item["filename"]
            for item in changed_files
        } != set(context["changed_files"])
        or any(
            item["status"] != "modified"
            or (not item.get("patch") and not image_format(item["filename"]))
            for item in changed_files
        )
    ):

        raise GitHubSecurityError(
            "Cumulative PR changes could not be verified."
        )

    return changed_files


# ==========================================
# Save updated commit and code differences
# ==========================================

@transaction.atomic
def save_repair_commit(
    run,
    service,
    new_sha,
    changed_files,
):

    locked_run = AIRun.objects.select_for_update().get(
        pk=run.id,
        workspace_id=run.workspace_id,
        status="checking",
        change_request__status="checking",
        change_request__workspace_id=run.workspace_id,
        auto_fix_attempted=True,
        termination_reason="repair_in_progress",
        head_commit_sha=service.head_commit_sha,
    )

    for item in changed_files:

        record = FileChange.objects.get(
            workspace_id=run.workspace_id,
            ai_run=locked_run,
            file_path=item["filename"],
        )

        if image_format(item["filename"]):
            if not record.diff_content.startswith("Binary image changed\n"):
                raise GitHubSecurityError("Original binary change evidence is missing.")
            continue

        record.diff_content = item["patch"]

        record.additions = item["additions"]

        record.deletions = item["deletions"]

        record.save(
            update_fields=[
                "diff_content",
                "additions",
                "deletions",
            ]
        )

    locked_run.head_commit_sha = new_sha

    locked_run.termination_reason = (
        "repair_commit_created"
    )

    locked_run.save(
        update_fields=[
            "head_commit_sha",
            "termination_reason",
        ]
    )

    run.refresh_from_db()
