from django.contrib.auth import get_user_model

from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.services.ai_service import (
    run_ai_change,
    AIExecutionError,
)


User = get_user_model()


class Command(BaseCommand):

    help = "Execute approved website changes using Gemini."

    def write_output(self, message):
        encoding = getattr(self.stdout, "encoding", None)
        if encoding:
            message = message.encode(encoding, errors="backslashreplace").decode(encoding)
        self.stdout.write(message)

    def add_arguments(self, parser):

        parser.add_argument(

            "--workspace-id",

            type=int,

            required=True,

        )

        parser.add_argument(

            "--request-id",

            type=int,

            required=True,

        )

        parser.add_argument(

            "--editor",

            type=str,

            required=True,

        )

        parser.add_argument(

            "--publish",

            action="store_true",

            help=(
                "Create an AI branch, commit changes "
                "and open a pull request."
            ),

        )

    def handle(self, *args, **options):

        editor = User.objects.filter(

            username=options["editor"],

            is_active=True,

        ).first()

        if not editor:

            raise CommandError(
                "Editor account not found."
            )

        publish = options["publish"]

        self.stdout.write("=" * 50)

        self.stdout.write(
            "ChangeDesk AI Execution"
        )

        self.stdout.write(

            "Mode: GitHub publishing"

            if publish

            else "Mode: Stage-only verification"

        )

        self.stdout.write(
            f"Request ID: {options['request_id']}"
        )

        self.write_output(
            f"Editor: {editor.username}"
        )

        self.stdout.write("=" * 50)

        try:

            run, previews = run_ai_change(

                workspace_id=options["workspace_id"],

                request_id=options["request_id"],

                editor_id=editor.pk,

                publish=publish,

            )

        except AIExecutionError as error:

            raise CommandError(
                str(error)
            )

        self.stdout.write("\nExecution results")

        self.stdout.write(
            f"Run ID: {run.pk}"
        )

        self.stdout.write(
            f"Attempt: {run.attempt_number}"
        )

        self.stdout.write(
            f"Model: {run.model_name}"
        )

        self.stdout.write(
            f"Status: {run.status}"
        )

        self.stdout.write(
            f"AI rounds: {run.ai_round_count}"
        )

        self.stdout.write(
            f"Tool calls: {run.tool_call_count}"
        )

        self.stdout.write(
            f"Input tokens: {run.input_tokens}"
        )

        self.stdout.write(
            f"Output tokens: {run.output_tokens}"
        )

        self.stdout.write(
            f"Thinking tokens: {run.thinking_tokens}"
        )

        self.stdout.write(
            f"Total tokens: {run.total_tokens}"
        )

        self.stdout.write(
            f"Estimated cost: ${run.estimated_cost}"
        )

        self.stdout.write(
            f"Execution seconds: {run.execution_seconds}"
        )

        self.stdout.write(
            f"Termination reason: {run.termination_reason}"
        )

        self.stdout.write("\nTool call log:")

        for log in run.tool_calls.all():

            self.write_output(

                f"{log.tool_name} | "

                f"{log.status} | "

                f"{log.result_summary}"

            )

        # Display GitHub information even after partial failure

        if run.branch_name:

            self.stdout.write("\nGitHub information:")

            self.stdout.write(
                f"Branch: {run.branch_name}"
            )

            self.stdout.write(
                f"Base commit: {run.base_commit_sha or 'Unavailable'}"
            )

            self.stdout.write(
                f"Head commit: {run.head_commit_sha or 'Unavailable'}"
            )

            self.stdout.write(
                f"Pull request: {run.pull_request_url or 'Unavailable'}"
            )

        if run.status == "failed":

            raise CommandError(

                run.error_message

                or "AI execution failed."

            )

        if publish:

            if (
                run.status != "checking"
                or not run.pull_request_number
                or not run.head_commit_sha
            ):

                raise CommandError(
                    "GitHub publishing was not verified."
                )

            self.stdout.write("\nCommitted file changes:")

            for change in run.file_changes.all():

                self.write_output(
                    f"\nFile: {change.file_path}"
                )

                self.stdout.write(
                    f"Additions: {change.additions}"
                )

                self.stdout.write(
                    f"Deletions: {change.deletions}"
                )

                self.write_output(
                    change.diff_content
                )

            self.stdout.write("\n" + "=" * 50)

            self.stdout.write(

                self.style.SUCCESS(
                    "GitHub publishing: PASS"
                )

            )

            self.stdout.write(
                f"AI branch: {run.branch_name}"
            )

            self.stdout.write(
                f"Pull request: {run.pull_request_url}"
            )

            self.stdout.write(
                "Main branch unchanged: YES"
            )

            self.stdout.write(
                "Automatic merge: NO"
            )

            self.stdout.write(
                "Next status: Checking"
            )

            if run.tool_calls.filter(
                workspace_id=run.workspace_id, tool_name="reviewer_retry_started",
            ).exists():
                self.stdout.write(
                    f"Validate this retry with manage.py validate_changes "
                    f"--workspace-id {run.workspace_id} --run-id {run.pk}"
                )

        else:

            self.stdout.write("\nStaged file changes:")

            for preview in previews:

                self.write_output(
                    f"\nFile: {preview['file']}"
                )

                self.write_output(
                    preview["diff"]
                )

            self.stdout.write("\n" + "=" * 50)

            self.stdout.write(

                self.style.SUCCESS(
                    "Stage-only verification: PASS"
                )

            )

            self.stdout.write(
                "GitHub commits: None"
            )

            self.stdout.write(
                "Pull requests created: None"
            )

        self.stdout.write("=" * 50)
