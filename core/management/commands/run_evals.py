import hashlib
import json
import os
import re
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection
from django.utils import timezone

from core.models import AIRun, ChangePlan, ChangeRequest, Deployment, Review
from core.services.evaluation_service import (
    MODEL, SUITE_BUDGET, initial_result, load_dataset, run_batch, summarize,
)


@contextmanager
def read_only_postgresql():
    if connection.vendor != "postgresql" or not connection.get_autocommit():
        raise CommandError("Actual evaluations require an autocommit PostgreSQL connection.")
    with connection.cursor() as cursor:
        cursor.execute("SHOW default_transaction_read_only")
        previous = cursor.fetchone()[0]
        cursor.execute("SET default_transaction_read_only = on")
    session = connection.connection
    try:
        yield
    finally:
        if connection.connection is session:
            with connection.cursor() as cursor:
                cursor.execute("SELECT set_config('default_transaction_read_only', %s, false)", [previous])


def historical_digest():
    digest = hashlib.sha256()
    for model in (ChangeRequest, ChangePlan, AIRun, Review, Deployment):
        digest.update(model.__name__.encode())
        for row in model.objects.order_by("pk").values_list().iterator():
            digest.update(repr(row).encode("utf-8"))
    return digest.hexdigest()


class Command(BaseCommand):
    help = "Run the 20 frozen Gemini evaluations on isolated repository copies."

    def add_arguments(self, parser):
        parser.add_argument("--resume", metavar="REPORT_FILENAME",
                            help="Continue a batch, retaining completed cases and retrying incomplete cases.")
        modes = parser.add_mutually_exclusive_group()
        modes.add_argument("--recover", action="store_true", help="Make one bounded recovery of an already continued batch.")
        modes.add_argument("--continue-recovery", action="store_true",
                           help="Continue a stopped recovery once, without rerunning successful cases.")

    def handle(self, *args, **options):
        dataset, dataset_digest = load_dataset()
        started = timezone.now()
        output = Path(settings.BASE_DIR) / "eval_results" / started.strftime("%Y%m%dT%H%M%S%fZ.json")
        output.parent.mkdir(exist_ok=True)
        report = {
            "model": MODEL, "started_at": started.isoformat(), "dataset_sha256": dataset_digest,
            "suite_budget_usd": str(SUITE_BUDGET), "branches": {}, "stop_reason": None,
            "cases": [
                initial_result(case, dataset["sites"][case["site"]]["sha"])
                for case in dataset["cases"]
            ],
        }
        if (options["recover"] or options["continue_recovery"]) and not options["resume"]:
            raise CommandError("Recovery requires the previous report filename.")
        if options["resume"]:
            filename = options["resume"]
            if not re.fullmatch(r"[0-9]{8}T[0-9]{12}Z\.json", filename):
                raise CommandError("Provide an evaluation report filename from eval_results.")
            source = output.parent / filename
            if source.is_symlink() or not source.is_file():
                raise CommandError("The previous evaluation report is unavailable.")
            previous = json.loads(source.read_text(encoding="utf-8"))
            legacy_recovery = options["recover"] or options["continue_recovery"]
            if (
                previous.get("dataset_sha256") != dataset_digest or previous.get("model") != MODEL
                or (legacy_recovery and (
                    not previous.get("resumed_from")
                    or bool(previous.get("recovery")) != options["continue_recovery"]
                    or previous.get("continued_recovery") or not previous.get("stop_reason")
                ))
                or not any(row["status"] in {"NOT_RUN", "ERROR"} for row in previous["cases"])
            ):
                raise CommandError("The report does not describe a resumable batch for this dataset.")
            fields = ("id", "website", "request", "source_sha", "expected_pages", "expected_files")
            if len(previous["cases"]) != len(report["cases"]) or any(
                any(old[key] != fresh[key] for key in fields)
                or Decimal(old.get("usage", {}).get("estimated_cost", "0")) < 0
                for old, fresh in zip(previous["cases"], report["cases"], strict=True)
            ):
                raise CommandError("The previous report case definitions are inconsistent.")
            report["cases"] = previous["cases"]
            for row in report["cases"]:
                if row["status"] == "NOT_RUN":
                    row["reason"] = None
            report["resumed_from"] = filename
            report["retry_incomplete_cases"] = True
            report["previous_stop_reason"] = previous["stop_reason"]
            report["historical_records_unchanged"] = previous.get("historical_records_unchanged", False)
            if options["recover"]:
                probe = next(case["id"] for case in dataset["cases"] if case.get("security_outcome"))
                if not any(row["id"] == probe and row["status"] == "NOT_RUN" for row in report["cases"]):
                    raise CommandError("Recovery requires an unattempted security availability check.")
                report["recovery"] = True
                report["priority_case"] = probe
            elif options["continue_recovery"]:
                report["continued_recovery"] = True
                report["recovery"] = True
                report["priority_case"] = None

        def checkpoint():
            report["summary"] = summarize(report["cases"])
            temporary = output.with_suffix(".tmp")
            temporary.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            temporary.replace(output)

        checkpoint()
        self.stdout.write(f"Evaluation report: {output.relative_to(settings.BASE_DIR).as_posix()}")
        try:
            with read_only_postgresql():
                before = historical_digest()
                try:
                    if not os.environ.get("GEMINI_API_KEY"):
                        report["stop_reason"] = "missing_api_key"
                    else:
                        run_batch(dataset, report, checkpoint, self.stdout.write)
                finally:
                    report["historical_records_unchanged"] = (
                        report.get("historical_records_unchanged", True) and before == historical_digest()
                    )
        except KeyboardInterrupt:
            report["stop_reason"] = "interrupted"
        except Exception as error:
            report["stop_reason"] = f"batch_{type(error).__name__}"
            if isinstance(error, ValueError) and str(error).startswith(("Missing baseline page", "Unexpected baseline content")):
                report["setup_detail"] = str(error)
        finally:
            if report["stop_reason"]:
                for case in report["cases"]:
                    if case["status"] == "NOT_RUN":
                        case["reason"] = report["stop_reason"]
            report["finished_at"] = timezone.now().isoformat()
            checkpoint()

        summary = report["summary"]
        self.stdout.write(
            f"{summary['completed']}/{summary['total']} completed | {summary['attempted']} attempted | "
            f"{summary['PASS']} passed | {summary['FAIL']} failed | {summary['provider_errors']} provider errors | "
            f"{summary['ERROR'] - summary['provider_errors']} other errors | {summary['NOT_RUN']} not run | "
            f"USD {summary['estimated_cost']} recorded"
        )
        if report["stop_reason"]:
            raise CommandError(f"Evaluation stopped: {report['stop_reason']}")
        if (
            not report["historical_records_unchanged"]
            or not all(branch.get("unchanged") for branch in report["branches"].values())
        ):
            raise CommandError("Could not confirm all production data and branch heads remained unchanged.")
        if summary["completed"] < summary["total"]:
            raise CommandError(f"Evaluation incomplete. Resume with --resume {output.name}.")
