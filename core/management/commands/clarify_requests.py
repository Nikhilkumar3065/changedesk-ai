from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.models import ChangeRequest

from core.services.clarification_service import (
    send_clarification,
    process_clarification_reply,
)

from core.services.notification_service import (
    NotificationError,
)


class Command(BaseCommand):

    help = "Send clarification emails and process client replies."

    def handle(self, *args, **options):

        requests = ChangeRequest.objects.filter(

            status="clarification_required",

            source="email",

        ).select_related(

            "workspace",

            "site",

        ).order_by("id")

        sent = 0

        updated = 0

        waiting = 0

        failed = 0

        for change_request in requests:

            self.stdout.write("\n" + "=" * 50)

            self.stdout.write(
                f"Request ID: {change_request.pk}"
            )

            self.stdout.write(
                f"Agency: {change_request.workspace.name}"
            )

            try:

                reply_processed = (
                    process_clarification_reply(
                        change_request
                    )
                )

                if reply_processed:

                    updated += 1

                    self.stdout.write(

                        self.style.SUCCESS(

                            "Client clarification received. "

                            "Original request updated."

                        )

                    )

                    continue

                result = send_clarification(
                    change_request
                )

                if result == "sent":

                    sent += 1

                    self.stdout.write(

                        self.style.SUCCESS(

                            "Clarification email sent."

                        )

                    )

                elif result == "already_exists":

                    waiting += 1

                    self.stdout.write(

                        "Clarification already recorded. "

                        "Check delivery status or await reply."

                    )

            except NotificationError as error:

                failed += 1

                self.stderr.write(
                    str(error)
                )

            except Exception as error:

                failed += 1

                self.stderr.write(

                    "Clarification failed: "

                    + type(error).__name__

                )

        self.stdout.write("\n" + "=" * 50)

        self.stdout.write(
            f"Clarification emails sent: {sent}"
        )

        self.stdout.write(
            f"Requests updated from replies: {updated}"
        )

        self.stdout.write(
            f"Existing clarifications: {waiting}"
        )

        self.stdout.write(
            f"Failed: {failed}"
        )

        self.stdout.write("=" * 50)

        if failed:

            raise CommandError(
                "One or more clarification operations failed."
            )