from django.core.management.base import (
    BaseCommand,
    CommandError,
)

from core.models import Mailbox

from core.services.email_service import (
    sync_mailbox,
    EmailSyncError,
)


class Command(BaseCommand):

    help = "Synchronize agency Gmail inboxes."

    def add_arguments(self, parser):

        parser.add_argument(

            "--initialize",

            action="store_true",

            help=(
                "Initialize inbox cursors without "
                "importing historical emails."
            ),

        )

    def handle(self, *args, **options):

        initialize = options["initialize"]

        mailboxes = Mailbox.objects.filter(

            is_active=True,

            connection_status="connected",

        ).exclude(

            encrypted_app_password=""

        ).select_related("workspace")

        total_created = 0

        total_failed = 0

        if not mailboxes.exists():

            self.stdout.write(
                self.style.WARNING(
                    "No connected agency inboxes found."
                )
            )

            return

        for mailbox in mailboxes:

            self.stdout.write(
                "\n" + "=" * 50
            )

            self.stdout.write(
                mailbox.workspace.name
            )

            self.stdout.write(
                "=" * 50
            )

            try:

                result = sync_mailbox(

                    mailbox,

                    initialize=initialize

                )

                if result.get("initialized"):

                    self.stdout.write(

                        self.style.SUCCESS(
                            "Inbox initialized successfully."
                        )

                    )

                else:

                    self.stdout.write(
                        f"New requests: {result['created']}"
                    )

                    self.stdout.write(
                        f"Replies: {result['reply']}"
                    )

                    self.stdout.write(
                        f"Duplicates: {result['duplicate']}"
                    )

                    self.stdout.write(
                        f"Skipped: {result['skipped']}"
                    )

                    total_created += result["created"]

                    self.stdout.write(

                        self.style.SUCCESS(
                            "Inbox synchronization completed."
                        )

                    )

            except EmailSyncError as error:

                total_failed += 1

                self.stderr.write(
                    str(error)
                )

            except Exception as error:

                total_failed += 1

                self.stderr.write(

                    self.style.ERROR(

                        "Synchronization failed: "
                        + type(error).__name__

                    )

                )

        self.stdout.write(
            "\n" + "=" * 50
        )

        self.stdout.write(
            f"Total new requests: {total_created}"
        )

        self.stdout.write(
            f"Failed mailboxes: {total_failed}"
        )

        self.stdout.write(
            "=" * 50
        )

        if total_failed:

            raise CommandError(
                "One or more mailboxes failed to synchronize."
            )