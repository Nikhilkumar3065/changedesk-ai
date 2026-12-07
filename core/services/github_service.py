import base64
import hashlib
import requests

from urllib.parse import quote

from core.models import (
    ChangeRequest,
    ChangePlan,
    ClientSite,
    GitHubCredential,
)

from core.encryption import decrypt_credential
from core.services.image_assets import binary_diff, image_format, image_replacements, inspect_image

from core.services.planning_service import (
    is_allowed_path,
)

from core.services.identification_service import (
    ALLOWED_REPOSITORIES,
)


GITHUB_API = "https://api.github.com"

MAX_FILE_BYTES = 100000

MAX_SEARCH_FILES = 20


class GitHubServiceError(Exception):
    pass


class GitHubSecurityError(GitHubServiceError):
    pass


class GitHubService:

    # ==========================================
    # Initialize authorized execution context
    # ==========================================

    def __init__(self, workspace_id, request_id):

        self.workspace_id = workspace_id

        self.change_request = (
            ChangeRequest.objects.filter(

                pk=request_id,

                workspace_id=workspace_id,

                status__in=[
                    "approved",
                    "ai_building",
                ],

            ).first()
        )

        if not self.change_request:

            raise GitHubSecurityError(
                "An authorized approved request is required."
            )

        self.plan = ChangePlan.objects.filter(

            workspace_id=workspace_id,

            change_request=self.change_request,

        ).order_by("-version_number").first()

        if (

            not self.plan

            or self.plan.status != "approved"

            or not self.plan.approved_by_id

            or not self.plan.approved_at

        ):

            raise GitHubSecurityError(
                "An approved change plan is required."
            )

        self.site = ClientSite.objects.filter(

            pk=self.change_request.site_id,

            workspace_id=workspace_id,

            is_active=True,

        ).first()

        if not self.site:

            raise GitHubSecurityError(
                "Authorized client website not found."
            )

        if (

            self.site.github_owner.lower()
            != "nikhilkumar3065"

            or self.site.github_repo.lower()
            not in ALLOWED_REPOSITORIES

        ):

            raise GitHubSecurityError(
                "Repository is not allowed."
            )

        # Block ambiguous cross-workspace registrations

        if ClientSite.objects.filter(

            github_owner__iexact=self.site.github_owner,

            github_repo__iexact=self.site.github_repo,

        ).exclude(

            workspace_id=workspace_id

        ).exists():

            raise GitHubSecurityError(
                "Repository is registered in another workspace."
            )

        self.credential = GitHubCredential.objects.filter(

            workspace_id=workspace_id,

            is_active=True,

            connection_status="connected",

        ).first()

        if not self.credential:

            raise GitHubSecurityError(
                "Agency GitHub credentials are unavailable."
            )

        if (

            self.credential.github_owner.lower()

            != self.site.github_owner.lower()

        ):

            raise GitHubSecurityError(
                "GitHub owner mismatch."
            )

        self._token = decrypt_credential(
            self.credential.encrypted_token
        )

        self.owner = self.site.github_owner

        self.repo = self.site.github_repo

        self.base_branch = self.site.github_branch

        # Demo repositories use main as their base branch

        if self.base_branch != "main":

            raise GitHubSecurityError(
                "Unsupported demo base branch."
            )

        self.branch_name = (
            f"ai/change-{self.change_request.pk}"
        )

        self.repo_url = (

            f"{GITHUB_API}/repos/"

            f"{quote(self.owner, safe='')}/"

            f"{quote(self.repo, safe='')}"

        )

        self.allowed_write_files = set(
            self.plan.target_files
        )
        try:
            self.image_replacements = image_replacements(
                self.plan.planned_changes, self.allowed_write_files, self.validate_path,
            )
        except ValueError as error:
            raise GitHubSecurityError(str(error)) from None

        if not self.allowed_write_files:

            raise GitHubSecurityError(
                "Approved plan has no target files."
            )

        for path in self.allowed_write_files:

            self.validate_path(path)

        self.base_commit_sha = None

        self.head_commit_sha = None

        self.base_tree_sha = None

        self._files = {}

        self._file_cache = {}

        self._staged_files = {}

        self._committed_files = set()

        self._branch_created = False

        self.pull_request_number = None

        self.pull_request_url = None


    # ==========================================
    # GitHub API request
    # ==========================================

    def _api(
        self,
        method,
        endpoint="",
        data=None,
        params=None,
        expected=(200,)
    ):

        try:

            response = requests.request(

                method=method,

                url=self.repo_url + endpoint,

                headers={

                    "Authorization":
                        f"Bearer {self._token}",

                    "Accept":
                        "application/vnd.github+json",

                    "X-GitHub-Api-Version":
                        "2022-11-28",

                },

                json=data,

                params=params,

                timeout=(5, 20),

                allow_redirects=False,

            )

        except requests.RequestException:

            raise GitHubServiceError(
                "GitHub connection failed."
            ) from None

        if response.status_code not in expected:

            raise GitHubServiceError(

                f"GitHub API operation failed: "

                f"HTTP {response.status_code}"

            )

        if response.status_code == 204:

            return None

        return response.json()


    # ==========================================
    # Validate file paths
    # ==========================================

    def validate_path(self, path):

        if not is_allowed_path(path):

            raise GitHubSecurityError(
                "Unauthorized file path blocked."
            )

        blocked_directories = {

            "config",

            "credentials",

            "secrets",

            "node_modules",

            "vendor",

        }

        blocked_names = {

            "credentials.js",

            "config.js",

            "token.js",

            "secrets.js",

        }

        parts = path.lower().split("/")

        if any(

            part in blocked_directories

            for part in parts[:-1]

        ):

            raise GitHubSecurityError(
                "Restricted directory blocked."
            )

        if parts[-1] in blocked_names:

            raise GitHubSecurityError(
                "Restricted file blocked."
            )

        return path


    # ==========================================
    # Recheck approval and workspace
    # ==========================================

    def _check_authorization(self):

        valid_request = ChangeRequest.objects.filter(

            pk=self.change_request.pk,

            workspace_id=self.workspace_id,

            site_id=self.site.pk,

            status__in=[
                "approved",
                "ai_building",
            ],

        ).exists()

        if not valid_request:

            raise GitHubSecurityError(
                "Request is no longer authorized."
            )

        latest_plan = ChangePlan.objects.filter(

            workspace_id=self.workspace_id,

            change_request_id=self.change_request.pk,

        ).order_by("-version_number").first()

        if (

            not latest_plan

            or latest_plan.pk != self.plan.pk

            or latest_plan.status != "approved"

            or latest_plan.approved_by_id
            != self.plan.approved_by_id

            or latest_plan.approved_at
            != self.plan.approved_at

            or latest_plan.target_files
            != self.plan.target_files

            or latest_plan.target_pages
            != self.plan.target_pages

            or latest_plan.summary
            != self.plan.summary

            or latest_plan.planned_changes
            != self.plan.planned_changes

        ):

            raise GitHubSecurityError(
                "Approved plan changed or is unavailable."
            )

        valid_site = ClientSite.objects.filter(

            pk=self.site.pk,

            workspace_id=self.workspace_id,

            is_active=True,

            github_owner=self.owner,

            github_repo=self.repo,

            github_branch=self.base_branch,

            updated_at=self.site.updated_at,

        ).exists()

        if not valid_site:

            raise GitHubSecurityError(
                "Website configuration changed."
            )

        if ClientSite.objects.filter(

            github_owner__iexact=self.owner,

            github_repo__iexact=self.repo,

        ).exclude(

            workspace_id=self.workspace_id

        ).exists():

            raise GitHubSecurityError(
                "Cross-workspace repository conflict."
            )

        valid_credential = GitHubCredential.objects.filter(

            pk=self.credential.pk,

            workspace_id=self.workspace_id,

            is_active=True,

            connection_status="connected",

            github_owner=self.credential.github_owner,

            encrypted_token=self.credential.encrypted_token,

        ).exists()

        if not valid_credential:

            raise GitHubSecurityError(
                "GitHub credentials changed."
            )


    # ==========================================
    # Repository information
    # ==========================================

    def get_repository_info(self):

        self._check_authorization()

        data = self._api("GET")

        if data["full_name"].lower() != (

            f"{self.owner}/{self.repo}".lower()

        ):

            raise GitHubSecurityError(
                "Repository identity mismatch."
            )

        return {

            "owner": self.owner,

            "repository": self.repo,

            "default_branch": data["default_branch"],

            "repository_url": data["html_url"],

        }


    # ==========================================
    # Authorized branch information
    # ==========================================

    def get_branch_info(self, ai_branch=False):

        self._check_authorization()

        if ai_branch and not self._branch_created:

            raise GitHubServiceError(
                "AI branch has not been created."
            )

        branch = (

            self.branch_name

            if ai_branch

            else self.base_branch

        )

        encoded = quote(branch, safe="/")

        data = self._api(

            "GET",

            f"/git/ref/heads/{encoded}"

        )

        return {

            "branch": branch,

            "sha": data["object"]["sha"],

        }


    # ==========================================
    # Load a fixed repository snapshot
    # ==========================================

    def prepare(self):

        self._check_authorization()

        if self.base_commit_sha:

            return

        repository = self.get_repository_info()

        if (

            repository["default_branch"]

            != self.base_branch

        ):

            raise GitHubSecurityError(
                "Default branch mismatch."
            )

        branch = self.get_branch_info()

        base_sha = branch["sha"]

        commit = self._api(

            "GET",

            f"/git/commits/{base_sha}"

        )

        tree_sha = commit["tree"]["sha"]

        tree = self._api(

            "GET",

            f"/git/trees/{tree_sha}",

            params={"recursive": "1"},

        )

        if tree.get("truncated"):

            raise GitHubServiceError(
                "Repository file listing is incomplete."
            )

        files = {}

        for item in tree.get("tree", []):

            if item.get("type") != "blob":

                continue

            if item.get("mode") not in (
                "100644",
                "100755"
            ):

                continue

            path = item.get("path", "")
            if image_format(path) and item.get("mode") != "100644":
                continue

            try:

                self.validate_path(path)

            except GitHubSecurityError:

                continue

            if item.get("size", 0) > MAX_FILE_BYTES:

                continue

            files[path] = item

        if not (self.allowed_write_files | set(self.image_replacements.values())).issubset(
            files.keys()
        ):

            raise GitHubSecurityError(
                "Approved target files are unavailable."
            )

        self._files = files

        self.base_commit_sha = base_sha

        self.head_commit_sha = base_sha

        self.base_tree_sha = tree_sha


    # ==========================================
    # List authorized files
    # ==========================================

    def list_files(self):

        self.prepare()

        images = set(self.image_replacements) | set(self.image_replacements.values())
        return sorted(path for path in self._files if not image_format(path) or path in images)


    # ==========================================
    # Read original file
    # ==========================================

    def _read_original(self, path):

        self.prepare()

        self.validate_path(path)

        if path not in self._files:

            raise GitHubSecurityError(
                "File is not available in this repository."
            )

        if path in self._file_cache:

            return self._file_cache[path]

        sha = self._files[path]["sha"]

        blob = self._api(

            "GET",

            f"/git/blobs/{sha}"

        )

        if blob.get("encoding") != "base64":

            raise GitHubServiceError(
                "Unsupported file encoding."
            )

        content = base64.b64decode(
            blob["content"]
        )

        if len(content) > MAX_FILE_BYTES:

            raise GitHubServiceError(
                "File exceeds permitted size."
            )

        if image_format(path):
            try:
                inspect_image(path, content)
            except ValueError as error:
                raise GitHubSecurityError(str(error)) from None
            self._file_cache[path] = content
            return content

        try:

            text = content.decode("utf-8")

        except UnicodeDecodeError:

            raise GitHubServiceError(
                "File is not supported UTF-8 text."
            ) from None

        self._file_cache[path] = text

        return text


    # ==========================================
    # Read current working copy
    # ==========================================

    def read_file(self, path):

        self._check_authorization()

        self.validate_path(path)
        if image_format(path):
            if path not in self.image_replacements and path not in self.image_replacements.values():
                raise GitHubSecurityError("Image inspection is outside the approved plan.")
            content = self._staged_files.get(path)
            return inspect_image(path, self._read_original(path) if content is None else content)

        if path in self._staged_files:

            return self._staged_files[path]

        return self._read_original(path)


    # ==========================================
    # Search authorized website files
    # ==========================================

    def search_files(self, query):

        self._check_authorization()

        if (

            not isinstance(query, str)

            or not query.strip()

            or len(query) > 200

        ):

            raise GitHubServiceError(
                "Invalid search query."
            )

        query = query.strip().lower()

        paths = [path for path in self.list_files() if not image_format(path)]

        if len(paths) > MAX_SEARCH_FILES:

            raise GitHubServiceError(
                "Repository exceeds demo search limit."
            )

        matches = []

        for path in paths:

            content = self.read_file(path)

            for number, line in enumerate(

                content.splitlines(),

                start=1

            ):

                if query in line.lower():

                    matches.append({

                        "file": path,

                        "line_number": number,

                        "text": line[:500],

                    })

                    if len(matches) >= 50:

                        return matches

        return matches


    # ==========================================
    # Stage authorized file changes
    # ==========================================

    def write_file(self, path, content):

        self._check_authorization()

        self.prepare()

        self.validate_path(path)
        if image_format(path):
            raise GitHubSecurityError("Use the approved image replacement tool for raster assets.")

        if self._committed_files:

            raise GitHubServiceError(
                "This execution has already been committed."
            )

        if path not in self.allowed_write_files:

            raise GitHubSecurityError(
                "File is outside the approved change plan."
            )

        if path not in self._files:

            raise GitHubSecurityError(
                "Creating new files is not permitted."
            )

        if (

            not isinstance(content, str)

            or not content.strip()

            or "\x00" in content

        ):

            raise GitHubServiceError(
                "Invalid file content."
            )

        if len(content.encode("utf-8")) > MAX_FILE_BYTES:

            raise GitHubServiceError(
                "File exceeds permitted size."
            )

        original = self._read_original(path)

        if content == original:

            self._staged_files.pop(
                path,
                None
            )

            return {

                "file": path,

                "status": "unchanged",

            }

        self._staged_files[path] = content

        return {

            "file": path,

            "status": "staged",

        }


    # ==========================================
    # Create isolated AI branch
    # ==========================================

    def replace_image(self, path, source):
        self._check_authorization()
        self.prepare()
        if self._committed_files or self.image_replacements.get(path) != source:
            raise GitHubSecurityError("Image replacement is outside the approved plan.")
        original = self._read_original(path)
        content = self._read_original(source)
        if content == original:
            self._staged_files.pop(path, None)
            return {"file": path, "status": "unchanged"}
        self._staged_files[path] = content
        return {"file": path, "status": "staged"}

    def create_ai_branch(self):

        self._check_authorization()

        self.prepare()

        if self._branch_created:

            return self.branch_name

        if not self._staged_files:

            raise GitHubServiceError(
                "No file changes have been staged."
            )

        # Reject stale website snapshots

        current = self.get_branch_info()

        if current["sha"] != self.base_commit_sha:

            raise GitHubServiceError(
                "Main branch changed during execution."
            )

        self._api(

            "POST",

            "/git/refs",

            data={

                "ref": f"refs/heads/{self.branch_name}",

                "sha": self.base_commit_sha,

            },

            expected=(201,),

        )

        self._branch_created = True

        return self.branch_name


    # ==========================================
    # Commit all staged changes
    # ==========================================

    def commit_changes(self):

        self._check_authorization()

        if not self._staged_files:

            raise GitHubServiceError(
                "No staged changes to commit."
            )

        if self._committed_files:

            raise GitHubServiceError(
                "Changes have already been committed."
            )

        self.create_ai_branch()

        current = self.get_branch_info(
            ai_branch=True
        )

        if current["sha"] != self.base_commit_sha:

            raise GitHubServiceError(
                "AI branch changed unexpectedly."
            )

        tree_entries = []

        for path, content in self._staged_files.items():

            self.validate_path(path)

            if path not in self.allowed_write_files:

                raise GitHubSecurityError(
                    "Unauthorized staged file blocked."
                )

            entry = {

                "path": path,

                "mode": self._files[path]["mode"],

                "type": "blob",

            }
            if isinstance(content, bytes):
                blob = self._api(
                    "POST", "/git/blobs", data={"content": base64.b64encode(content).decode(), "encoding": "base64"},
                    expected=(201,),
                )
                expected_sha = hashlib.sha1(
                    f"blob {len(content)}\0".encode() + content, usedforsecurity=False,
                ).hexdigest()
                if blob.get("sha") != expected_sha:
                    raise GitHubSecurityError("GitHub image blob did not match the staged binary.")
                entry["sha"] = blob["sha"]
            else:
                entry["content"] = content
            tree_entries.append(entry)

        new_tree = self._api(

            "POST",

            "/git/trees",

            data={

                "base_tree": self.base_tree_sha,

                "tree": tree_entries,

            },

            expected=(201,),

        )

        commit = self._api(

            "POST",

            "/git/commits",

            data={

                "message": (

                    f"ChangeDesk AI: request "

                    f"#{self.change_request.pk}"

                ),

                "tree": new_tree["sha"],

                "parents": [
                    self.base_commit_sha
                ],

            },

            expected=(201,),

        )

        self._check_authorization()

        branch = quote(
            self.branch_name,
            safe="/"
        )

        # Never force-push

        self._api(

            "PATCH",

            f"/git/refs/heads/{branch}",

            data={

                "sha": commit["sha"],

                "force": False,

            },

        )

        self.head_commit_sha = commit["sha"]

        self._committed_files = set(
            self._staged_files.keys()
        )

        return {

            "branch": self.branch_name,

            "base_commit_sha": self.base_commit_sha,

            "head_commit_sha": self.head_commit_sha,

            "changed_files": sorted(
                self._committed_files
            ),

        }


    # ==========================================
    # Retrieve changed files and differences
    # ==========================================

    def get_changed_files(self):

        self._check_authorization()

        if (

            not self.head_commit_sha

            or self.head_commit_sha
            == self.base_commit_sha

        ):

            return []

        comparison = self._api(

            "GET",

            (

                f"/compare/{self.base_commit_sha}"

                f"...{self.head_commit_sha}"

            ),

        )

        changes = []

        for item in comparison.get("files", []):

            path = item["filename"]

            if (

                path not in self.allowed_write_files

                or path not in self._committed_files

                or item["status"] != "modified"

            ):

                raise GitHubSecurityError(
                    "Unexpected repository change detected."
                )

            diff = item.get("patch", "")
            if image_format(path):
                file_data = self._api(
                    "GET", f"/contents/{quote(path, safe='/')}", params={"ref": self.head_commit_sha},
                )
                if (
                    file_data.get("type") != "file" or file_data.get("encoding") != "base64"
                    or base64.b64decode(file_data["content"]) != self._staged_files.get(path)
                ):
                    raise GitHubSecurityError("Committed image differs from the authorized binary content.")
                diff = binary_diff(self._read_original(path), self._staged_files[path])
            changes.append({

                "file_path": path,

                "status": item["status"],

                "additions": item.get("additions", 0),

                "deletions": item.get("deletions", 0),

                "diff": diff,

            })

        returned_paths = {

            change["file_path"]

            for change in changes

        }

        if returned_paths != self._committed_files:

            raise GitHubServiceError(
                "Changed file verification is incomplete."
            )

        return changes


    def get_commit_diff(self):

        return self.get_changed_files()


    # ==========================================
    # Create pull request
    # ==========================================

    def open_pull_request(self, run):

        self._check_authorization()

        if (
            run.workspace_id != self.workspace_id
            or run.change_request_id != self.change_request.pk
            or run.change_plan_id != self.plan.pk
            or run.status != "running"
            or run.branch_name != self.branch_name
        ):

            raise GitHubSecurityError(
                "Invalid AI run context."
            )

        if not self._committed_files:

            raise GitHubServiceError(
                "No committed changes are available."
            )

        if self.pull_request_number:

            return {
                "number": self.pull_request_number,
                "url": self.pull_request_url,
            }

        current = self.get_branch_info(
            ai_branch=True
        )

        if current["sha"] != self.head_commit_sha:

            raise GitHubSecurityError(
                "AI branch changed unexpectedly."
            )

        if (
            self.get_branch_info()["sha"]
            != self.base_commit_sha
        ):

            raise GitHubServiceError(
                "Base branch changed before pull request creation."
            )

        changes = self.get_changed_files()

        if not changes:

            raise GitHubServiceError(
                "No verified file changes found."
            )

        files_text = "\n".join(

            f"- `{change['file_path']}`"

            for change in changes

        )

        planned_changes = "\n".join(

            f"- {change}"

            for change in self.plan.planned_changes

        )

        body = f"""
## ChangeDesk AI

### Request Information

- Change Request ID: {self.change_request.pk}
- AI Run ID: {run.pk}
- Attempt: {run.attempt_number}
- Website: {self.site.site_name}
- Approved Plan Version: {self.plan.version_number}
- AI Model: {run.model_name}

### Approved Plan Summary

{self.plan.summary}

### Modified Files

{files_text}

### Intended Changes

{planned_changes}

### Review Status

Awaiting automated validation and human review.

This pull request has not been merged or deployed.
"""

        pull_request = self._api(

            "POST",

            "/pulls",

            data={

                "title": (
                    f"ChangeDesk AI: request "
                    f"#{self.change_request.pk}"
                ),

                "head": self.branch_name,

                "base": self.base_branch,

                "body": body,

            },

            expected=(201,),

        )

        self.pull_request_number = pull_request["number"]

        self.pull_request_url = pull_request["html_url"]

        return {

            "number": self.pull_request_number,

            "url": self.pull_request_url,

            "branch": self.branch_name,

            "base": self.base_branch,

        }
