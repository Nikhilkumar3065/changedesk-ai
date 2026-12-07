import re
import requests

from urllib.parse import quote
from core.models import ToolCallLog
from core.models import (
    AIRun,
    ChangePlan,
    ClientSite,
    FileChange,
    GitHubCredential,
)

from core.encryption import decrypt_credential

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)

from core.services.identification_service import (
    ALLOWED_REPOSITORIES,
)

GITHUB_API = "https://api.github.com"

# ==========================================
# Restricted read-only GitHub API
# ==========================================

def github_headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _github_get(repo_url, token, endpoint, params=None):

    try:
        response = requests.get(
            repo_url + endpoint,
            headers=github_headers(token),
            params=params,
            timeout=(5, 20),
            allow_redirects=False,
        )

    except requests.RequestException:
        raise GitHubServiceError(
            "GitHub validation connection failed."
        ) from None

    if response.status_code != 200:
        raise GitHubServiceError(
            f"GitHub validation failed: "
            f"HTTP {response.status_code}"
        )

    try:
        return response.json()

    except ValueError:
        raise GitHubServiceError(
            "Invalid GitHub response."
        ) from None
# ==========================================
# Check whether a run can be previewed
# ==========================================

def preview_run_allowed(run):

    request = run.change_request

    if request.workspace_id != run.workspace_id:
        return False

    allowed_states = {

        (
            "checking",
            "checking",
            "pull_request_created",
        ),

        (
            "checking",
            "checking",
            "repair_commit_created",
        ),

        (
            "needs_human_review",
            "completed",
            "validation_passed",
        ),

        (
            "needs_human",
            "needs_human",
            "validation_issues_remain",
        ),

    }

    current_state = (
        request.status,
        run.status,
        run.termination_reason,
    )

    if current_state not in allowed_states:
        return False

    if not run.pull_request_number:
        return False

    latest_run = AIRun.objects.filter(
        workspace_id=run.workspace_id,
        change_request_id=request.id,
    ).order_by(
        "-attempt_number",
        "-id",
    ).first()

    if not latest_run or latest_run.id != run.id:
        return False

    if ToolCallLog.objects.filter(
        workspace_id=run.workspace_id,
        ai_run=run,
        status="blocked",
    ).exists():

        return False

    return True
def github_repository_access(site):
    if (
        not site.is_active
        or site.github_owner.lower() != "nikhilkumar3065"
        or site.github_repo.lower() not in ALLOWED_REPOSITORIES
        or site.github_branch != "main"
    ):
        raise GitHubSecurityError("Repository is not authorized.")

    if ClientSite.objects.filter(
        github_owner__iexact=site.github_owner,
        github_repo__iexact=site.github_repo,
    ).exclude(workspace_id=site.workspace_id).exists():
        raise GitHubSecurityError("Cross-workspace repository conflict.")

    credential = GitHubCredential.objects.filter(
        workspace_id=site.workspace_id, is_active=True, connection_status="connected",
    ).first()
    if (
        not credential or not credential.encrypted_token
        or credential.github_owner.lower() != site.github_owner.lower()
    ):
        raise GitHubSecurityError("Authorized GitHub credentials required.")

    repo_url = (
        f"{GITHUB_API}/repos/{quote(site.github_owner, safe='')}/"
        f"{quote(site.github_repo, safe='')}"
    )
    return repo_url, decrypt_credential(credential.encrypted_token)


# ==========================================
# Build authorized validation context
# ==========================================

def build_validation_context(
    workspace_id,
    run_id,
    *,
    for_preview=False,
):

    # 1. Retrieve the correct AI Run

    run = AIRun.objects.select_related(
        "change_request",
        "change_plan",
    ).filter(
        pk=run_id,
        workspace_id=workspace_id,
        change_request__workspace_id=workspace_id,
        change_plan__workspace_id=workspace_id,
    ).first()

    if not run:

        raise GitHubSecurityError(
            "Authorized validation run not found."
        )

    change_request = run.change_request

    if for_preview:

        if not preview_run_allowed(run):

            raise GitHubSecurityError(
                "This AI Run is not authorized for preview."
            )

    else:

        if (
            run.status != "checking"
            or change_request.status != "checking"
        ):

            raise GitHubSecurityError(
                "Authorized validation run not found."
            )

    # 2. Prevent validation of superseded runs

    latest_run = AIRun.objects.filter(
        workspace_id=workspace_id,
        change_request=change_request,
    ).order_by("-attempt_number","-id").first()

    if not latest_run or latest_run.pk != run.pk:
        raise GitHubSecurityError(
            "This AI run has been superseded."
        )

    # 3. Verify the approved change plan

    plan = ChangePlan.objects.filter(
        workspace_id=workspace_id,
        change_request=change_request,
    ).order_by("-version_number").first()

    if (
        not plan
        or plan.pk != run.change_plan_id
        or plan.status != "approved"
        or not plan.approved_by_id
        or not plan.approved_at
        or not plan.target_files
    ):
        raise GitHubSecurityError(
            "Valid approved change plan required."
        )

    # 4. Verify the registered client website

    site = ClientSite.objects.filter(
        pk=change_request.site_id,
        workspace_id=workspace_id,
        is_active=True,
    ).first()

    if not site:
        raise GitHubSecurityError(
            "Authorized website not found."
        )

    # 6. Verify the expected AI branch

    expected_branch = (
        f"ai/change-{change_request.pk}"
    )

    if run.attempt_number > 1:
        expected_branch += (
            f"-attempt-{run.attempt_number}"
        )

    if run.branch_name != expected_branch:
        raise GitHubSecurityError(
            "Invalid AI branch."
        )

    # 7. Verify stored commit references

    for sha in (
        run.base_commit_sha,
        run.head_commit_sha,
    ):
        if not re.fullmatch(r"[a-f0-9]{40}", sha):
            raise GitHubSecurityError(
                "Invalid commit SHA."
            )

    if run.base_commit_sha == run.head_commit_sha:
        raise GitHubSecurityError(
            "No committed changes found."
        )

    if not run.pull_request_number:
        raise GitHubSecurityError(
            "Pull request is unavailable."
        )

    # 8. Load agency-specific GitHub credentials

    repo_url, token = github_repository_access(site)

    expected_repo = (
        f"{site.github_owner}/{site.github_repo}"
    ).lower()

    # 9. Verify actual GitHub pull request

    pr = _github_get(
        repo_url,
        token,
        f"/pulls/{run.pull_request_number}",
    )

    head = pr.get("head") or {}
    base = pr.get("base") or {}

    head_repo = head.get("repo") or {}
    base_repo = base.get("repo") or {}

    if (
        pr.get("number") != run.pull_request_number
        or pr.get("state") != "open"
        or pr.get("merged") is not False
        or pr.get("html_url") != run.pull_request_url
        or head.get("ref") != run.branch_name
        or head.get("sha") != run.head_commit_sha
        or base.get("ref") != site.github_branch
        or base.get("sha") != run.base_commit_sha
        or head_repo.get("full_name", "").lower()
        != expected_repo
        or base_repo.get("full_name", "").lower()
        != expected_repo
    ):
        raise GitHubSecurityError(
            "Pull request or commit verification failed."
        )

    # 10. Verify recorded changed files

    recorded_files = list(
        FileChange.objects.filter(
            ai_run=run,
            workspace_id=workspace_id,
        )
    )

    if not recorded_files:
        raise GitHubSecurityError(
            "No recorded file changes found."
        )

    recorded_paths = {
        item.file_path
        for item in recorded_files
    }

    approved_paths = set(plan.target_files)

    if (
        recorded_paths != approved_paths
        or any(
            item.change_type != "modified"
            for item in recorded_files
        )
    ):
        raise GitHubSecurityError(
            "Recorded changes exceed approved scope."
        )

    # 11. Verify actual PR files against stored records

    # Current demo requests are limited to 100 files.
    # Fail safely instead of accepting incomplete results.

    if not 1 <= pr.get("changed_files", 0) <= 100:
        raise GitHubSecurityError(
            "Unsupported pull request file count."
        )

    actual_files = _github_get(
        repo_url,
        token,
        f"/pulls/{run.pull_request_number}/files",
        params={"per_page": 100},
    )

    actual_paths = {
        item["filename"]
        for item in actual_files
    }

    if (
        len(actual_files) != pr["changed_files"]
        or actual_paths != recorded_paths
        or any(
            item["status"] != "modified"
            for item in actual_files
        )
    ):
        raise GitHubSecurityError(
            "Actual PR changes exceed approved scope."
        )

    # 12. Return verified context without credentials

    return {
        "workspace_id": workspace_id,
        "request_id": change_request.pk,
        "run_id": run.pk,
        "site_id": site.pk,
        "site_name": site.site_name,
        "owner": site.github_owner,
        "repository": site.github_repo,
        "base_branch": site.github_branch,
        "ai_branch": run.branch_name,
        "base_commit_sha": run.base_commit_sha,
        "head_commit_sha": run.head_commit_sha,
        "pull_request_number": run.pull_request_number,
        "pull_request_url": run.pull_request_url,
        "target_pages": plan.target_pages,
        "changed_files": sorted(actual_paths),
    }
