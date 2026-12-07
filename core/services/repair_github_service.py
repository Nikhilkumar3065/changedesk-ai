import base64
import re
from core.services.image_assets import image_format

from pathlib import Path
from contextlib import contextmanager

from core.models import AIRun

from core.services.github_service import (
    GitHubService,
    GitHubServiceError,
    GitHubSecurityError,
    MAX_FILE_BYTES,
    MAX_SEARCH_FILES,
)

from core.services.preview_service import (
    create_website_snapshots,
)

from core.services.repair_service import (
    get_repair_context,
)


# ==========================================
# Restricted GitHub repair service
# ==========================================

class RepairGitHubService:

    def __init__(
        self,
        directory,
        context,
        approved_files,
        failed_pages,
        plan=None,
        site=None,
    ):

        self.root = Path(directory).resolve()

        self.context = dict(context)

        self.plan = plan
        self.site = site

        self.workspace_id = context["workspace_id"]

        self.branch_name = context["ai_branch"]

        self.base_commit_sha = context[
            "base_commit_sha"
        ]

        self.head_commit_sha = context[
            "head_commit_sha"
        ]

        self.pull_request_number = context[
            "pull_request_number"
        ]

        self.approved_files = set(
            approved_files
        )

        self.allowed_write_files = set(
            failed_pages
        )

        if not self.allowed_write_files:

            raise GitHubSecurityError(
                "No authorized repair pages."
            )

        if not self.allowed_write_files.issubset(
            self.approved_files
        ):

            raise GitHubSecurityError(
                "Repair exceeds approved file scope."
            )

        if not self.allowed_write_files.issubset(
            set(context["changed_files"])
        ):

            raise GitHubSecurityError(
                "Repair files are outside the existing PR."
            )

        self._files = {}

        self._file_cache = {}

        self._staged_files = {}

        self._read_paths = set()

        self.prepare()

    # ======================================
    # Reuse existing path restrictions
    # ======================================

    def validate_path(self, path):

        return GitHubService.validate_path(
            self,
            path,
        )

    # ======================================
    # Load exact AI head snapshot
    # ======================================

    def prepare(self):

        if not self.root.is_dir():

            raise GitHubServiceError(
                "Repair snapshot is unavailable."
            )

        files = {}

        for file in self.root.rglob("*"):

            if (
                not file.is_file()
                or file.is_symlink()
            ):
                continue

            resolved = file.resolve()

            if not resolved.is_relative_to(
                self.root
            ):
                continue

            path = file.relative_to(
                self.root
            ).as_posix()
            if image_format(path):
                continue

            try:

                self.validate_path(path)

            except GitHubSecurityError:

                continue

            if file.stat().st_size > MAX_FILE_BYTES:
                continue

            files[path] = resolved

        if not self.allowed_write_files.issubset(
            files.keys()
        ):

            raise GitHubSecurityError(
                "Authorized repair files are unavailable."
            )

        for path in self.allowed_write_files:

            if not path.lower().endswith(
                (".html", ".htm")
            ):

                raise GitHubSecurityError(
                    "Automatic repair supports HTML files only."
                )

        self._files = files

    # ======================================
    # List authorized files
    # ======================================

    def list_files(self):

        return sorted(
            self._files.keys()
        )

    # ======================================
    # Read original AI head content
    # ======================================

    def _read_original(self, path):

        self.validate_path(path)

        if path not in self._files:

            raise GitHubSecurityError(
                "Unauthorized repair file."
            )

        if path in self._file_cache:

            return self._file_cache[path]

        try:

            content = self._files[path].read_bytes()

            if len(content) > MAX_FILE_BYTES:

                raise GitHubServiceError(
                    "Repair file exceeds size limit."
                )

            text = content.decode("utf-8")

        except (OSError, UnicodeDecodeError):

            raise GitHubServiceError(
                "Unable to read repair file."
            ) from None

        self._file_cache[path] = text

        return text

    # ======================================
    # Read original or staged content
    # ======================================

    def read_file(self, path):

        original = self._read_original(path)

        self._read_paths.add(path)

        return self._staged_files.get(
            path,
            original,
        )

    # ======================================
    # Search authorized website files
    # ======================================

    def search_files(self, query):

        if (
            not isinstance(query, str)
            or not query.strip()
        ):

            raise GitHubServiceError(
                "Invalid search query."
            )

        paths = self.list_files()

        if len(paths) > MAX_SEARCH_FILES:

            raise GitHubServiceError(
                "Repository exceeds repair search limit."
            )

        query = query.strip().lower()

        matches = []

        for path in paths:

            content = self._staged_files.get(path)

            if content is None:

                content = self._read_original(path)

            for number, line in enumerate(
                content.splitlines(),
                start=1,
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

    # ======================================
    # Stage authorized repair changes
    # ======================================

    def write_file(self, path, content):

        self.validate_path(path)

        if path not in self.allowed_write_files:

            raise GitHubSecurityError(
                "File is outside authorized repair scope."
            )

        if path not in self._files:

            raise GitHubSecurityError(
                "Creating files during repair is forbidden."
            )

        if path not in self._read_paths:

            raise GitHubSecurityError(
                "Read the file before modifying it."
            )

        if (
            not isinstance(content, str)
            or not content.strip()
            or "\x00" in content
        ):

            raise GitHubServiceError(
                "Invalid repair content."
            )

        original = self._read_original(path)
        # Restore uniform CRLF when the tool returns LF-only text.
        # Mixed endings stay intact for the exact scope comparison.
        if "\r\n" in original and "\r" not in content:
            without_crlf = original.replace("\r\n", "")
            if "\r" not in without_crlf and "\n" not in without_crlf:
                content = content.replace("\n", "\r\n")

        if len(content.encode("utf-8")) > MAX_FILE_BYTES:

            raise GitHubServiceError(
                "Repair content exceeds size limit."
            )

        if content == original:

            self._staged_files.pop(
                path,
                None,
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

    # ======================================
    # Retrieve staged repair files
    # ======================================

    def get_staged_files(self):

        return dict(
            self._staged_files
        )

    # ======================================
    # Prepare exact-head GitHub commit input
    # ======================================

    def build_commit_input(self):

        if not self._staged_files:

            raise GitHubServiceError(
                "No repair changes have been staged."
            )

        request_id = self.context["request_id"]

        expected_pattern = (
            rf"ai/change-{request_id}"
            rf"(?:-attempt-[0-9]+)?"
        )

        if not re.fullmatch(
            expected_pattern,
            self.branch_name,
        ):

            raise GitHubSecurityError(
                "Unauthorized repair branch."
            )

        if (
            self.context["base_branch"] != "main"
            or self.branch_name == "main"
        ):

            raise GitHubSecurityError(
                "Repair cannot modify the main branch."
            )

        if not re.fullmatch(
            r"[a-f0-9]{40}",
            self.head_commit_sha,
        ):

            raise GitHubSecurityError(
                "Invalid repair head commit."
            )

        if (
            self.head_commit_sha
            == self.base_commit_sha
        ):

            raise GitHubSecurityError(
                "Repair requires an existing AI commit."
            )

        additions = []

        for path, content in sorted(
            self._staged_files.items()
        ):

            self.validate_path(path)

            if (
                path not in self.allowed_write_files
                or path not in self._files
            ):

                raise GitHubSecurityError(
                    "Unauthorized staged repair blocked."
                )

            encoded = base64.b64encode(
                content.encode("utf-8")
            ).decode("ascii")

            additions.append({
                "path": path,
                "contents": encoded,
            })

        return {

            "branch": {

                "repositoryNameWithOwner": (
                    f"{self.context['owner']}/"
                    f"{self.context['repository']}"
                ),

                "branchName": self.branch_name,
            },

            "expectedHeadOid": self.head_commit_sha,

            "message": {

                "headline": (
                    f"fix: automatic validation repair "
                    f"for request #{request_id}"
                ),
            },

            "fileChanges": {

                "additions": additions,

            },
        }


# ==========================================
# Open verified automatic repair workspace
# ==========================================

@contextmanager
def open_repair_service(
    workspace_id,
    run_id,
):

    decision = get_repair_context(
        workspace_id=workspace_id,
        run_id=run_id,
    )

    if not decision["eligible"]:

        raise GitHubServiceError(
            f"Automatic repair unavailable: "
            f"{decision['reason']}"
        )

    with create_website_snapshots(
        workspace_id=workspace_id,
        run_id=run_id,
    ) as snapshots:

        context = snapshots["context"]

        if (
            context["head_commit_sha"]
            != decision["head_commit_sha"]
        ):

            raise GitHubSecurityError(
                "Repair snapshot commit changed."
            )

        run = AIRun.objects.select_related(
            "change_plan",
            "change_request__site",
        ).get(
            pk=run_id,
            workspace_id=workspace_id,
            status="checking",
            change_request__workspace_id=workspace_id,
            change_request__status="checking",
            change_request__site__workspace_id=workspace_id,
            change_plan__workspace_id=workspace_id,
            change_plan__status="approved",
            head_commit_sha=context["head_commit_sha"],
        )

        if (
            run.change_plan.change_request_id
            != run.change_request_id
        ):

            raise GitHubSecurityError(
                "Invalid repair plan."
            )

        failed_pages = {

            check["page_path"]

            for check in decision["failed_checks"]

        }

        service = RepairGitHubService(
            directory=snapshots["after_directory"],
            context=context,
            approved_files=run.change_plan.target_files,
            failed_pages=failed_pages,
            plan=run.change_plan,
            site=run.change_request.site,
        )

        yield service, decision
