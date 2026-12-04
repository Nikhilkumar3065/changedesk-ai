from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.models import ChangeRequest

from core.services.identification_service import (
    identify_request,
    IdentificationError,
)


class Command(BaseCommand):

    help = "Identify websites and pages for pending requests."

    def add_arguments(self, parser):

        parser.add_argument(

            "--request-id",

            type=int,

            help="Identify one specific change request.",

        )

    def handle(self, *args, **options):

        requests = ChangeRequest.objects.filter(

            status="plan_pending"

        ).select_related(

            "workspace",

            "site",

        ).order_by("id")

        request_id = options.get("request_id")

        if request_id is not None:

            requests = requests.filter(
                pk=request_id
            )

        identified = 0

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
                f"Title: {change_request.title}"
            )

            try:

                result = identify_request(
                    change_request
                )

                change_request.refresh_from_db()

                if result == "identified":

                    identified += 1

                    self.stdout.write(

                        self.style.SUCCESS(
                            "Website identified successfully."
                        )

                    )

                    self.stdout.write(
                        f"Website: {change_request.site.site_name}"
                    )

                    self.stdout.write(
                        f"Page: {change_request.target_page}"
                    )

                elif result == "clarification_required":

                    clarification += 1

                    self.stdout.write(

                        self.style.WARNING(
                            "Clarification required."
                        )

                    )

                self.stdout.write(
                    f"Status: {change_request.status}"
                )

            except IdentificationError as error:

                failed += 1

                self.stderr.write(
                    str(error)
                )

            except Exception as error:

                failed += 1

                self.stderr.write(

                    self.style.ERROR(

                        "Identification failed: "
                        + type(error).__name__

                    )

                )

        self.stdout.write("\n" + "=" * 50)

        self.stdout.write(
            f"Identified: {identified}"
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
                "One or more requests failed identification."
            )