from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.models import ChangeRequest, EmailMessage

from core.services.notification_service import (
    send_received_notification,
    send_ready_notification,
    send_live_notification,
    NotificationError,
)


class Command(BaseCommand):

    help = "Send request acknowledgements or process one finalized ready or live notification."

    def add_arguments(self, parser):
        mode = parser.add_mutually_exclusive_group()
        mode.add_argument("--ready", action="store_true")
        mode.add_argument("--live", action="store_true")
        parser.add_argument("--workspace-id", type=int)
        parser.add_argument("--run-id", type=int)
        parser.add_argument("--deployment-id", type=int)

    def handle(self, *args, **options):

        workspace_id, run_id = options["workspace_id"], options["run_id"]
        deployment_id = options["deployment_id"]
        if options["ready"] or options["live"]:
            if options["ready"] and options["live"]:
                raise CommandError("Choose either --ready or --live.")
            ready = options["ready"]
            mode, id_flag = ("--ready", "--run-id") if ready else ("--live", "--deployment-id")
            target_id, extra_id = (run_id, deployment_id) if ready else (deployment_id, run_id)
            if not workspace_id or workspace_id < 1 or not target_id or target_id < 1 or extra_id is not None:
                raise CommandError(f"{mode} requires --workspace-id and {id_flag} with positive IDs.")
            process = send_ready_notification if ready else send_live_notification
            label = "Ready-for-review" if ready else "Approved and live"
            try:
                outcome = process(workspace_id, target_id)
            except NotificationError as error:
                raise CommandError(str(error)) from None
            self.stdout.write(
                f"{label} notification sent." if outcome == "sent"
                else f"{'Ready' if ready else 'Live'} notification already recorded. Check the Run Log for its delivery status."
            )
            return
        if any(value is not None for value in (workspace_id, run_id, deployment_id)):
            raise CommandError("Scoped IDs require --ready or --live.")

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

            try:

                result = send_received_notification(change_request)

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
