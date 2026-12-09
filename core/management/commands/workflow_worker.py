import signal
import time

from django.core.management.base import BaseCommand, CommandError
from django.db import connection

from core.services.health_service import recover_interrupted_health_scans
from core.services.workflow_service import (
    WORKER_LOCK, configured_worker_connections, process_execution, process_inboxes,
    process_health_scan, process_notifications, process_validation, recover_interrupted_runs,
    process_web_job, recover_interrupted_web_jobs, schedule_health_scans,
)


class Command(BaseCommand):
    help = "Process queued ChangeDesk executions, validation, inboxes, notifications and health scans."

    def add_arguments(self, parser):
        parser.add_argument("--once", action="store_true", help="Process one bounded cycle and exit.")
        parser.add_argument("--workspace-id", type=int, help="Workspace of the queued request in scoped mode.")
        parser.add_argument("--request-id", type=int, help="Process one queued request without polling or dispatch.")
        parser.add_argument("--interval", type=int, default=15, help="Seconds between work cycles.")
        parser.add_argument("--inbox-interval", type=int, default=60, help="Minimum seconds between inbox polls.")

    def handle(self, *args, **options):
        workspace_id, request_id = options["workspace_id"], options["request_id"]
        scoped = workspace_id is not None or request_id is not None
        if scoped and (not options["once"] or not workspace_id or not request_id or min(workspace_id, request_id) < 1):
            raise CommandError("Scoped processing requires --once and positive --workspace-id and --request-id.")
        if min(options["interval"], options["inbox_interval"]) < 1:
            raise CommandError("Intervals must be positive.")
        if not configured_worker_connections():
            raise CommandError("The worker requires a PostgreSQL session connection.")
        with connection.cursor() as cursor:
            cursor.execute("SELECT pg_try_advisory_lock(%s)", [WORKER_LOCK])
            if not cursor.fetchone()[0]:
                self.stdout.write("Another workflow worker owns the processing session.")
                return
        session = connection.connection
        stopping = False

        def stop(*_):
            nonlocal stopping
            stopping = True

        def guarded(operation, **scope):
            try:
                if connection.connection is not session:
                    raise CommandError("Worker lost its processing session.")
                return operation(**scope)
            except Exception as error:
                self.stderr.write(f"{operation.__name__} stopped ({type(error).__name__}).")
                # Never reconnect and continue without owning the advisory lock.
                raise CommandError("Worker stopped. Inspect persisted operation status.") from None

        previous = {signum: signal.signal(signum, stop) for signum in (signal.SIGINT, signal.SIGTERM)}
        try:
            if scoped:
                run_id = guarded(process_execution, workspace_id=workspace_id, request_id=request_id)
                if run_id is None:
                    raise CommandError("No authorized queued AI run is available for the specified request.")
                if not stopping:
                    guarded(process_validation, workspace_id=workspace_id, run_id=run_id)
                return
            guarded(recover_interrupted_runs, web_only=True)
            guarded(recover_interrupted_web_jobs)
            next_inbox = 0
            health_site_cursor = 0
            health_recovery_cursor = 0
            while not stopping:
                guarded(process_execution, web_only=True)
                if not stopping:
                    guarded(process_validation, web_only=True)
                if not stopping:
                    guarded(process_notifications)
                mailbox_id = None
                if not stopping:
                    mailbox_id = guarded(process_web_job, report=self.stderr.write)
                if not stopping and time.monotonic() >= next_inbox:
                    guarded(process_inboxes, report=self.stderr.write, stop=lambda: stopping, exclude_mailbox_id=mailbox_id)
                    next_inbox = time.monotonic() + options["inbox_interval"]
                if not stopping:
                    if connection.connection is not session:
                        raise CommandError("Worker stopped after losing its processing session.")
                    health_recovery_cursor = guarded(
                        recover_interrupted_health_scans, after_scan_id=health_recovery_cursor,
                    )
                    health_site_cursor = guarded(schedule_health_scans, after_site_id=health_site_cursor)
                    guarded(process_health_scan)
                if options["once"]:
                    break
                for _ in range(options["interval"]):
                    if stopping:
                        break
                    time.sleep(1)
        finally:
            for signum, handler in previous.items():
                signal.signal(signum, handler)
            try:
                if connection.connection is session:
                    with connection.cursor() as cursor:
                        cursor.execute("SELECT pg_advisory_unlock(%s)", [WORKER_LOCK])
            finally:
                connection.close()
