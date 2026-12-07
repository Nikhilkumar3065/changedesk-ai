from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from playwright.sync_api import (
    Error as PlaywrightError,
)
from core.models import ToolCallLog

from core.services.validation_status import (
    run_final_validation,
)

from core.services.github_service import (
    GitHubSecurityError,
    GitHubServiceError,
)


class Command(BaseCommand):

    help = (
        "Validate an AI-generated website change, "
        "capture before-and-after screenshots, "
        "attempt automatic repair when required, "
        "and finalize validation status."
    )

    def add_arguments(self, parser):

        parser.add_argument(
            "--workspace-id",
            type=int,
            required=True,
        )

        parser.add_argument(
            "--run-id",
            type=int,
            required=True,
        )

        parser.add_argument(
            "--attempt-number",
            type=int,
            default=1,
        )

    def handle(self, *args, **options):

        workspace_id = options["workspace_id"]

        run_id = options["run_id"]
        if ToolCallLog.objects.filter(
            workspace_id=workspace_id, ai_run_id=run_id, tool_name="workflow_queued",
            ai_run__status__in=("pending", "running", "checking"),
        ).exists():
            raise CommandError("This queued run is owned by the workflow worker.")

        attempt_number = options[
            "attempt_number"
        ]

        self.stdout.write(
            self.style.WARNING(
                "Starting ChangeDesk AI validation..."
            )
        )

        # ==========================================
        # Run complete validation workflow
        # ==========================================

        try:

            result = run_final_validation(
                workspace_id=workspace_id,
                run_id=run_id,
                attempt_number=attempt_number,
            )

        except GitHubSecurityError:

            raise CommandError(
                "Validation authorization failed. "
                "Workspace, repository or commit "
                "verification was unsuccessful."
            ) from None

        except (
            GitHubServiceError,
            PlaywrightError,
            OSError,
            ValueError,
        ):

            raise CommandError(
                "Validation could not be completed. "
                "Check the validation, screenshot, "
                "automatic repair and finalization "
                "services before retrying."
            ) from None

        # ==========================================
        # Display validation summary
        # ==========================================

        self.stdout.write("=" * 55)

        self.stdout.write(
            "CHANGEDESK AI - VALIDATION SUMMARY"
        )

        self.stdout.write("=" * 55)

        self.stdout.write(
            f"Workspace ID: {result['workspace_id']}"
        )

        self.stdout.write(
            f"Request ID: {result['request_id']}"
        )

        self.stdout.write(
            f"AI Run ID: {result['run_id']}"
        )

        self.stdout.write(
            f"Website: {result['site_name']}"
        )

        attempt_label = (
            "Validation evidence attempt"
            if result.get("repair_finalized")
            else "Attempt"
        )
        self.stdout.write(f"{attempt_label}: {result['attempt_number']}")

        self.stdout.write(
            f"Pull request: #{result['pull_request_number']}"
        )

        self.stdout.write(
            f"Base commit: {result['base_commit_sha']}"
        )

        self.stdout.write(
            f"Head commit: {result['head_commit_sha']}"
        )

        self.stdout.write("-" * 55)

        # ==========================================
        # Display validated pages
        # ==========================================

        self.stdout.write("Validated pages:")

        for page in result["validated_pages"]:

            self.stdout.write(
                f"  - {page}"
            )

        self.stdout.write("-" * 55)

        # ==========================================
        # Display automated check results
        # ==========================================

        self.stdout.write(
            f"Total checks: {result['total_checks']}"
        )

        self.stdout.write(
            self.style.SUCCESS(
                f"Passed: {result['passed_checks']}"
            )
        )

        self.stdout.write(
            f"Failed: {result['failed_checks_count']}"
        )

        self.stdout.write(
            f"Warnings: {result['warning_checks']}"
        )

        self.stdout.write(
            f"Errors: {result['error_checks']}"
        )

        self.stdout.write(
            f"Screenshots: {result['total_screenshots']}"
        )

        self.stdout.write(
            f"Check IDs: {result['check_ids']}"
        )

        self.stdout.write(
            f"Screenshot IDs: {result['screenshot_ids']}"
        )

        self.stdout.write("-" * 55)

        # ==========================================
        # Display validation outcome
        # ==========================================

        if result["security_blocked"]:

            self.stdout.write(
                self.style.ERROR(
                    "VALIDATION BLOCKED: "
                    "SECURITY VIOLATION DETECTED."
                )
            )

        elif result["all_checks_passed"]:

            self.stdout.write(
                self.style.SUCCESS(
                    "VALIDATION COMPLETED: "
                    "ALL HTML CHECKS PASSED."
                )
            )

        else:

            self.stdout.write(
                self.style.WARNING(
                    "VALIDATION COMPLETED: "
                    "ISSUES DETECTED."
                )
            )

        for check in result["failed_checks"]:

            self.stdout.write(
                f"Check #{check['check_id']}: "
                f"{check['check_type']} | "
                f"{check['page_path']} | "
                f"{check['status']}"
            )

        # ==========================================
        # Display automatic repair information
        # ==========================================

        self.stdout.write("-" * 55)

        self.stdout.write(
            "AUTOMATIC REPAIR INFORMATION"
        )

        self.stdout.write("-" * 55)

        self.stdout.write(
            f"Automatic repair: {result['repair_status']}"
        )

        self.stdout.write(
            f"Repair reason: {result['repair_reason']}"
        )

        if "improved_checks" in result:

            self.stdout.write(
                f"Improved checks: {result['improved_checks']}"
            )

        # ==========================================
        # Display final request and AI Run statuses
        # ==========================================

        self.stdout.write("-" * 55)

        self.stdout.write(
            "FINAL WORKFLOW STATUS"
        )

        self.stdout.write("-" * 55)

        self.stdout.write(
            f"Request status: {result['request_status']}"
        )

        self.stdout.write(
            f"AI Run status: {result['run_status']}"
        )

        self.stdout.write(
            f"Termination reason: {result['termination_reason']}"
        )

        # ==========================================
        # Display next action
        # ==========================================

        if result["security_blocked"]:

            self.stdout.write(
                self.style.ERROR(
                    "SECURITY BLOCK: Approval and "
                    "deployment forbidden."
                )
            )

        elif (
            result["request_status"]
            == "needs_human_review"
        ):

            self.stdout.write(
                self.style.SUCCESS(
                    "Next action: Human Reviewer inspection."
                )
            )

        elif (
            result["request_status"]
            == "needs_human"
        ):

            self.stdout.write(
                self.style.WARNING(
                    "Next action: Human intervention required."
                )
            )

        self.stdout.write(
            "Automatic merge: NO"
        )

        self.stdout.write("=" * 55)
