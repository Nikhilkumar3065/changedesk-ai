from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.models import ChangeRequest, EmailMessage

from core.services.notification_service import (
    send_thread_notification,
    NotificationError,
)


class Command(BaseCommand):

    help = "Send request received acknowledgement emails."

    def handle(self, *args, **options):

        change_requests = ChangeRequest.objects.filter(
            source="email"
        ).exclude(
            status="cancelled"
        ).select_related(
            "workspace",
            "site"
        ).order_by("id")

        sent = 0
        existing = 0
        failed = 0

        for change_request in change_requests:

            print("\n" + "=" * 50)

            print(f"Request ID: {change_request.pk}")

            print(f"Agency: {change_request.workspace.name}")

            body = (
                "Hi,\n\n"

                "We have received your website "
                "change request.\n\n"

                f"Request ID: #{change_request.pk}\n"

                "Our team will review your request "
                "and prepare the necessary changes.\n\n"

                "We will notify you when the changes "
                "are ready for review.\n\n"

                "Thank you,\n"

                "ChangeDesk AI"
            )

            try:

                result = send_thread_notification(
                    change_request=change_request,
                    notification_type="received",
                    body=body
                )

                if result == "sent":

                    sent += 1

                    self.stdout.write(
                        self.style.SUCCESS(
                            "Received notification sent."
                        )
                    )

                elif result == "already_exists":

                    notification = EmailMessage.objects.filter(
                        workspace_id=change_request.workspace_id,
                        thread__change_request=change_request,
                        direction="outgoing",
                        notification_type="received"
                    ).first()

                    if (
                        notification
                        and notification.delivery_status == "sent"
                    ):

                        existing += 1

                        print("Notification already sent.")

                    else:

                        failed += 1

                        print(
                            "Previous delivery is unconfirmed. "
                            "Manual inspection required."
                        )

            except NotificationError as error:

                failed += 1

                self.stderr.write(str(error))

            except Exception as error:

                failed += 1

                self.stderr.write(
                    "Notification failed: "
                    + type(error).__name__
                )

        print("\n" + "=" * 50)

        print(f"Notifications sent: {sent}")

        print(f"Already sent: {existing}")

        print(f"Failed: {failed}")

        print("=" * 50)

        if failed:

            raise CommandError(
                "One or more notifications require attention."
            )