from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.models import ChangeRequest

from core.services.planning_service import (
    generate_change_plan,
    PlanningError,
)


class Command(BaseCommand):

    help = "Generate AI plans for pending change requests."

    def add_arguments(self, parser):

        parser.add_argument(

            "--request-id",

            type=int,

            help="Generate a plan for a specific request."

        )

    def handle(self, *args, **options):

        requests = ChangeRequest.objects.filter(

            status="plan_pending",

            site__isnull=False,

        ).exclude(

            target_page=""

        ).select_related(

            "workspace",

            "site",

        ).order_by("id")

        request_id = options.get("request_id")

        if request_id is not None:

            requests = requests.filter(
                pk=request_id
            )

        generated = 0

        clarification = 0

        failed = 0

        for change_request in requests:

            self.stdout.write("\n" + "=" * 50)

            self.stdout.write(
                f"Request ID: {change_request.pk}"
            )

            self.stdout.write(
                f"Agency: {change_request.workspace.name}"
            )

            self.stdout.write(
                f"Website: {change_request.site.site_name}"
            )

            try:

                plan = generate_change_plan(
                    change_request
                )

                if plan is None:

                    clarification += 1

                    self.stdout.write(

                        self.style.WARNING(
                            "Additional information required."
                        )

                    )

                    continue

                generated += 1

                self.stdout.write(

                    self.style.SUCCESS(
                        "AI change plan generated successfully."
                    )

                )

                self.stdout.write(
                    f"Plan ID: {plan.pk}"
                )

                self.stdout.write(
                    f"Version: {plan.version_number}"
                )

                self.stdout.write(
                    f"Summary: {plan.summary}"
                )

                self.stdout.write(
                    f"Target pages: {plan.target_pages}"
                )

                self.stdout.write(
                    f"Target files: {plan.target_files}"
                )

                self.stdout.write("\nPlanned changes:")

                for index, change in enumerate(
                    plan.planned_changes,
                    start=1
                ):

                    self.stdout.write(
                        f"{index}. {change}"
                    )

                self.stdout.write(
                    f"Plan status: {plan.status}"
                )

            except PlanningError as error:

                failed += 1

                self.stderr.write(
                    str(error)
                )

            except Exception as error:

                failed += 1

                self.stderr.write(

                    "Planning failed: "

                    + type(error).__name__

                )

        self.stdout.write("\n" + "=" * 50)

        self.stdout.write(
            f"Plans generated: {generated}"
        )

        self.stdout.write(
            f"Clarification required: {clarification}"
        )

        self.stdout.write(
            f"Failed: {failed}"
        )

        self.stdout.write("=" * 50)

        if failed:

            raise CommandError(
                "One or more AI plans failed."
            )