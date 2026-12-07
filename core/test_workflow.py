import base64
import hashlib
import struct
import zlib
from io import BytesIO, StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import requests
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import Client, SimpleTestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone
from django.test import override_settings
from django.core import signing

from core.models import AIExecutionSettings, ChangePlan, ChangeRequest, CheckResult, EmailMessage, WorkspaceMember
from core.services.ai_service import AIExecutionError, start_ai_run
from core.services.ai_tools import execute_tool, get_tools
from core.services.deployment_service import verify_live_website_content
from core.services.clarification_service import process_clarification_reply, send_clarification
from core.services.email_service import save_incoming_email, sync_mailbox
from core.services.github_service import GitHubSecurityError, GitHubService
from core.services.image_assets import image_replacements, inspect_image
from core.services.notification_service import NotificationError
from core.services.planning_service import is_allowed_path
from core.services.preview_storage import PREVIEW_SIGNING_SALT
from core.services.review_service import current_approval_evidence, send_back_run, sign_review
from core.services.validation_status import finalize_validation
from core.services.workflow_service import (
    claim_execution, process_execution, process_inboxes, process_notifications, process_validation,
    recover_interrupted_runs,
)
from core import test_ready_notification
from core.test_ready_notification import NotificationFixture


class WorkflowTests(NotificationFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.limits = AIExecutionSettings.objects.create(workspace=self.workspace, max_tool_calls=6)
        self.change = self.new_approved_request()

    def new_approved_request(self):
        change = ChangeRequest.objects.create(
            workspace=self.workspace, site=self.site, created_by=self.editor,
            status="approved", source="form", target_page=self.page,
        )
        ChangePlan.objects.create(
            workspace=self.workspace, change_request=change, status="approved", approved_by=self.editor,
            approved_at=timezone.now(), target_pages=[self.page], target_files=[self.page],
        )
        return change

    def queue(self, change=None):
        return start_ai_run(self.workspace.pk, (change or self.change).pk, self.editor.pk, publish=True, queued=True)

    def login(self, user, *, csrf=False, workspace=None):
        client = Client(enforce_csrf_checks=csrf)
        client.force_login(user)
        session = client.session
        session["active_workspace_id"] = (workspace or self.workspace).pk
        session.save()
        return client

    def test_editor_post_queues_once_and_renders_queued_state(self):
        client = self.login(self.editor, csrf=True)
        detail = reverse("request_detail", args=[self.change.pk])
        url = reverse("queue_ai", args=[self.change.pk])
        self.assertContains(client.get(detail), "Run AI")
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url).status_code, 403)
        for _ in range(2):
            self.assertEqual(client.post(url, {"csrfmiddlewaretoken": client.cookies["csrftoken"].value}).status_code, 302)
        run = self.change.ai_runs.get()
        self.assertEqual(run.status, "pending")
        self.assertEqual(run.execution_limits["max_tool_calls"], 6)
        rendered = client.get(detail)
        self.assertContains(rendered, "AI execution queued.")
        self.assertContains(rendered, "Open latest Run Log")
        self.assertNotContains(rendered, ">Run AI</button>")

    def test_reviewer_and_cross_workspace_editor_cannot_queue(self):
        url = reverse("queue_ai", args=[self.change.pk])
        self.assertEqual(self.login(self.reviewer).post(url).status_code, 403)
        WorkspaceMember.objects.create(workspace=self.other_workspace, user=self.editor, role="editor")
        self.assertEqual(self.login(self.editor, workspace=self.other_workspace).post(url).status_code, 404)
        self.assertFalse(self.change.ai_runs.exists())

    def test_pending_and_running_reserve_site_budget_and_claim_once(self):
        run = self.queue()
        other = self.new_approved_request()
        for attempt in range(2):
            with self.assertRaisesMessage(AIExecutionError, "Website execution limit reached"):
                self.queue(other)
            if not attempt:
                claimed, editor = claim_execution()
                self.assertEqual((claimed.pk, editor), (run.pk, self.editor.pk))
        self.assertIsNone(claim_execution())
        recover_interrupted_runs()
        run.refresh_from_db()
        self.assertEqual(run.status, "needs_human")
        self.assertEqual(run.termination_reason, "execution_interrupted")
        self.assertEqual(self.queue(other).status, "pending")

    def test_security_block_cannot_be_requeued_even_if_request_looks_approved(self):
        run = self.queue()
        run.status = "needs_human"
        run.termination_reason = "security_violation"
        run.save(update_fields=["status", "termination_reason"])
        ChangeRequest.objects.filter(pk=self.change.pk).update(status="approved")
        with self.assertRaisesMessage(AIExecutionError, "Security-blocked"):
            self.queue()

    def test_same_plan_retry_preserves_reviewer_authorization(self):
        context, evidence = current_approval_evidence(self.ai_run)
        with patch("core.services.review_service.build_validation_context", return_value=context):
            send_back_run(
                run=self.ai_run, reviewer=self.reviewer, token=sign_review(evidence, self.ai_run, self.reviewer.pk),
                comment="Clarify the heading.",
            )
        run = self.queue(self.change_request)
        self.assertEqual(run.attempt_number, 2)
        self.assertEqual(run.change_plan_id, self.plan.pk)
        self.assertTrue(run.tool_calls.filter(tool_name="reviewer_retry_started").exists())

    def test_editor_can_manually_revise_sent_back_plan_and_queue_after_fresh_approval(self):
        context, evidence = current_approval_evidence(self.ai_run)
        with patch("core.services.review_service.build_validation_context", return_value=context):
            send_back_run(
                run=self.ai_run, reviewer=self.reviewer,
                token=sign_review(evidence, self.ai_run, self.reviewer.pk),
                comment="Preserve unrelated content.", requires_plan_revision=True,
            )
        with self.assertRaisesMessage(AIExecutionError, "Fresh Editor plan approval is required"):
            self.queue(self.change_request)
        client = self.login(self.editor)
        detail = reverse("request_detail", args=[self.change_request.pk])
        action = reverse("plan_action", args=[self.change_request.pk])
        self.assertContains(client.get(detail), "Revise plan from Reviewer feedback")
        original_instructions = self.plan.planned_changes
        with patch("core.request_views.generate_change_plan") as generate:
            client.post(action, {"action": "revise", "plan_id": self.plan.pk})
            draft = ChangePlan.objects.get(change_request=self.change_request, version_number=2)
            self.assertEqual(draft.target_pages, self.plan.target_pages)
            self.assertEqual(draft.target_files, self.plan.target_files)
            self.assertContains(client.get(detail), "Save Draft Changes")
            self.assertNotContains(client.get(detail), ">Run AI</button>")
            client.post(action, {"action": "save_changes", "plan_id": draft.pk,
                                 "planned_changes": "Change only the approved heading.\nPreserve unrelated content."})
            client.post(action, {"action": "approve", "plan_id": draft.pk})
            generate.assert_not_called()
        draft.refresh_from_db()
        self.plan.refresh_from_db()
        self.assertEqual(draft.status, "approved")
        self.assertEqual(draft.planned_changes, ["Change only the approved heading.", "Preserve unrelated content."])
        self.assertEqual(self.plan.planned_changes, original_instructions)
        self.assertContains(client.get(detail), ">Run AI</button>")
        retry = self.queue(self.change_request)
        self.assertEqual((retry.attempt_number, retry.change_plan_id, retry.status), (2, draft.pk, "pending"))
        self.assertTrue(retry.tool_calls.filter(tool_name="reviewer_retry_started").exists())

    def test_execution_flows_into_validation_without_second_execution(self):
        run = self.queue()

        def publish(claimed, editor_id, *, publish):
            self.assertTrue(publish)
            self.assertEqual(claimed.pk, run.pk)
            claimed.status, claimed.termination_reason = "checking", "pull_request_created"
            claimed.save(update_fields=["status", "termination_reason"])
            ChangeRequest.objects.filter(pk=self.change.pk).update(status="checking")

        with patch("core.services.workflow_service.execute_reserved_ai_run", side_effect=publish) as ai, patch(
            "core.services.workflow_service.run_final_validation",
        ) as validate:
            process_execution()
            process_validation()
            process_execution()
        ai.assert_called_once()
        validate.assert_called_once_with(self.workspace.pk, run.pk, attempt_number=1)

    def test_scoped_cycle_claims_and_validates_only_its_queued_run(self):
        from core.management.commands import workflow_worker as command

        self.limits.max_concurrent_runs_per_site = 2
        self.limits.save(update_fields=["max_concurrent_runs_per_site"])
        unrelated = self.queue(self.new_approved_request())
        wanted = self.queue()
        db = MagicMock()
        cursor = db.cursor.return_value.__enter__.return_value
        cursor.fetchone.return_value = (True,)

        def publish(run, editor_id, *, publish):
            self.assertEqual((run.pk, editor_id, publish), (wanted.pk, self.editor.pk, True))
            self.assertEqual(run.execution_limits["max_tool_calls"], 6)
            run.status, run.termination_reason = "checking", "pull_request_created"
            run.save(update_fields=["status", "termination_reason"])
            ChangeRequest.objects.filter(pk=run.change_request_id).update(status="checking")

        with patch.object(command, "connection", db), patch.object(
            command, "configured_worker_connections", return_value=True,
        ), patch.multiple(
            command, recover_interrupted_runs=MagicMock(), process_notifications=MagicMock(),
            process_inboxes=MagicMock(),
        ), patch(
            "core.services.workflow_service.execute_reserved_ai_run", side_effect=publish,
        ) as execute, patch("core.services.workflow_service.run_final_validation") as validate:
            options = {"once": True, "workspace_id": self.workspace.pk, "request_id": self.change.pk, "stdout": StringIO()}
            with self.assertRaisesMessage(CommandError, "No authorized queued AI run"):
                call_command("workflow_worker", **{**options, "workspace_id": self.other_workspace.pk})
            call_command("workflow_worker", **options)
            with self.assertRaisesMessage(CommandError, "No authorized queued AI run"):
                call_command("workflow_worker", **options)
            execute.assert_called_once()
            validate.assert_called_once_with(self.workspace.pk, wanted.pk, attempt_number=1)
            command.process_notifications.assert_not_called()
            command.process_inboxes.assert_not_called()
            command.recover_interrupted_runs.assert_not_called()
            cursor.execute.assert_any_call("SELECT pg_try_advisory_lock(%s)", [command.WORKER_LOCK])
            cursor.execute.assert_any_call("SELECT pg_advisory_unlock(%s)", [command.WORKER_LOCK])
        unrelated.refresh_from_db()
        self.assertEqual(unrelated.status, "pending")

    def test_scoped_cycle_rejects_invalid_arguments_and_respects_busy_lock(self):
        from core.management.commands import workflow_worker as command

        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = (False,)
        with patch.object(command, "connection", db), patch.object(
            command, "configured_worker_connections", return_value=True,
        ), patch.object(command, "process_execution") as execute:
            for options in ({"request_id": 1}, {"once": True, "workspace_id": 1},
                            {"once": True, "workspace_id": -1, "request_id": 1},
                            {"workspace_id": 1, "request_id": 1}):
                with self.subTest(options=options), self.assertRaisesMessage(CommandError, "Scoped processing requires"):
                    call_command("workflow_worker", **options)
            db.cursor.assert_not_called()
            call_command("workflow_worker", once=True, workspace_id=1, request_id=1, stdout=StringIO())
            execute.assert_not_called()

    def test_interrupted_validation_can_resume_but_consumed_repair_is_never_replayed(self):
        run = self.queue()
        run.status, run.termination_reason = "checking", "pull_request_created"
        run.save(update_fields=["status", "termination_reason"])
        ChangeRequest.objects.filter(pk=self.change.pk).update(status="checking")
        CheckResult.objects.create(workspace=self.workspace, ai_run=run, page_path=self.page,
                                   check_type="missing_title", status="failed", attempt_number=1)
        recover_interrupted_runs()
        with patch("core.services.workflow_service.run_final_validation") as validate:
            process_validation()
            validate.assert_called_once_with(self.workspace.pk, run.pk, attempt_number=2)
            run.auto_fix_attempted, run.termination_reason = True, "repair_in_progress"
            run.save(update_fields=["auto_fix_attempted", "termination_reason"])
            recover_interrupted_runs()
            process_validation()
            validate.assert_called_once()
        run.refresh_from_db()
        self.assertTrue(run.auto_fix_attempted)
        self.assertEqual(run.status, "needs_human")
        self.assertEqual(run.termination_reason, "repair_interrupted")

    def test_validation_finalization_creates_committed_ready_dispatch_and_failure_is_nonfatal(self):
        run = self.ai_run
        ChangeRequest.objects.filter(pk=self.change_request.pk).update(status="checking")
        type(run).objects.filter(pk=run.pk).update(status="checking", termination_reason="pull_request_created")
        context = {
            "request_id": self.change_request.pk, "site_id": self.site.pk, "workspace_id": self.workspace.pk,
            "run_id": run.pk, "head_commit_sha": run.head_commit_sha, "base_commit_sha": run.base_commit_sha,
            "target_pages": [self.page], "changed_files": [self.page],
        }
        with patch("core.services.validation_status.build_validation_context", return_value=context):
            finalize_validation(self.workspace.pk, run.pk, {
                **context, "attempt_number": 1, "check_ids": list(run.check_results.values_list("pk", flat=True)),
                "screenshot_ids": list(run.screenshots.values_list("pk", flat=True)),
            })
        with patch("core.services.workflow_service.send_ready_notification", side_effect=NotificationError("mock")) as send:
            process_notifications()
            process_notifications()
        send.assert_called_once_with(self.workspace.pk, run.pk)
        run.refresh_from_db()
        self.change_request.refresh_from_db()
        self.assertEqual((run.status, self.change_request.status), ("completed", "needs_human_review"))

    def test_mailbox_failure_does_not_block_another_workspace(self):
        report = MagicMock()
        with patch("core.services.workflow_service.sync_mailbox", side_effect=[OSError(), {}]) as sync:
            process_inboxes(report)
        self.assertEqual([args.args[0].workspace_id for args in sync.call_args_list],
                         [self.workspace.pk, self.other_workspace.pk])
        self.assertTrue(all(args.kwargs["website_only"] for args in sync.call_args_list))
        report.assert_called_once()

    def test_imap_uses_the_scoped_mailbox_and_intake_filters_unrelated_and_duplicate_messages(self):
        imap = MagicMock()
        imap.select.return_value = ("OK", [])
        imap.response.return_value = ("UIDVALIDITY", [b"1"])
        imap.uid.side_effect = [("OK", [b""])]
        with patch("core.services.email_service.decrypt_credential", return_value="mock-imap") as decrypt, patch(
            "core.services.email_service.imaplib.IMAP4_SSL", return_value=imap,
        ):
            sync_mailbox(self.mailbox, max_seconds=10, website_only=True)
        decrypt.assert_called_once_with(self.mailbox.encrypted_app_password)
        imap.login.assert_called_once_with(self.mailbox.email_address, "mock-imap")
        self.mailbox.refresh_from_db()
        data = {
            "sender": self.recipient, "subject": "Lunch", "body": "Please change the lunch order",
            "message_id": "<fixture-unrelated@example.com>", "in_reply_to": "", "references": "",
            "auto_submitted": "no", "precedence": "", "is_mailing_list": False,
        }
        self.assertEqual(save_incoming_email(self.mailbox, 1, 1, data, website_only=True), "skipped")
        data.update(subject="Update website", body="Change the website heading",
                    message_id="<fixture-new@example.com>")
        self.assertEqual(save_incoming_email(self.mailbox, 2, 1, data, website_only=True), "created")
        self.assertEqual(save_incoming_email(self.mailbox, 3, 1, data, website_only=True), "duplicate")

    def test_scoped_clarification_replies_stay_in_the_original_thread(self):
        change = self.change_request
        change.status = "clarification_required"
        change.save(update_fields=["status"])
        self.assertEqual(send_clarification(change), "sent")
        self.assertEqual(send_clarification(change), "already_exists")
        clarification = EmailMessage.objects.get(thread=self.thread, notification_type="clarification")
        reply = {
            "sender": self.recipient, "subject": "Re: Membership request", "body": "The membership page heading.",
            "message_id": "<fixture-clarification@example.com>",
            "in_reply_to": clarification.message_id, "references": self.original_id,
            "auto_submitted": "no", "precedence": "", "is_mailing_list": False,
        }
        self.assertEqual(save_incoming_email(self.mailbox, 1, 1, reply, website_only=True), "reply")
        self.assertEqual(save_incoming_email(self.mailbox, 2, 1, reply, website_only=True), "duplicate")
        self.assertTrue(process_clarification_reply(change))
        self.assertFalse(process_clarification_reply(change))
        change.refresh_from_db()
        self.assertEqual(change.status, "plan_pending")
        self.assertEqual(change.description.count(reply["body"]), 1)


class LiveDispatchTests(NotificationFixture, TransactionTestCase):
    live_root = test_ready_notification.LiveNotificationTests.live_root
    merge_sha = test_ready_notification.LiveNotificationTests.merge_sha
    make_deployment = test_ready_notification.LiveNotificationTests.make_deployment

    def test_live_verification_dispatches_after_commit_and_preserves_live_on_failure(self):
        self.site.live_url = self.live_root
        self.site.save(update_fields=["live_url"])
        self.ai_run.refresh_from_db()
        from core.services.review_service import approve_run
        context, evidence = current_approval_evidence(self.ai_run)
        with patch("core.services.review_service.build_validation_context", return_value=context):
            approve_run(run=self.ai_run, reviewer=self.reviewer,
                        token=sign_review(evidence, self.ai_run, self.reviewer.pk), comment="Approved")
        deployment = self.make_deployment()
        with patch("core.services.workflow_service.send_live_notification", side_effect=NotificationError("mock")) as send:
            process_notifications()
            process_notifications()
        send.assert_called_once_with(self.workspace.pk, deployment.pk)
        deployment.refresh_from_db()
        self.assertEqual(deployment.status, "live")


def png(red):
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(bytes([0, red, 0, 0]))) + chunk(b"IEND", b""))


class ImageAssetTests(SimpleTestCase):
    target = "assets/banner.png"
    source = "assets/approved.png"

    def test_only_verified_scoped_rasters_can_replace_existing_bytes(self):
        service = GitHubService.__new__(GitHubService)
        service._check_authorization = MagicMock()
        service.prepare = MagicMock()
        service.image_replacements = image_replacements(
            [f"IMAGE_REPLACEMENT: {self.target} <- {self.source}"], {self.target}, is_allowed_path,
        )
        service._staged_files = {}
        service._committed_files = set()
        service._read_original = lambda path: png(1) if path == self.target else png(2)
        self.assertEqual(inspect_image(self.target, png(1))["width"], 1)
        self.assertEqual(service.read_file(self.target)["size"], len(png(1)))
        execute_tool(service, "replace_image", {"path": self.target, "source": self.source})
        self.assertEqual(service._staged_files[self.target], png(2))
        self.assertIn("replace_image", [tool["name"] for tool in get_tools(images=True)])
        self.assertNotIn("replace_image", [tool["name"] for tool in get_tools()])
        for source in ("../secret.png", "https://example.com/image.png", "assets/unapproved.png"):
            with self.subTest(source=source), self.assertRaises(GitHubSecurityError):
                execute_tool(service, "replace_image", {"path": self.target, "source": source})
        with self.assertRaises(GitHubSecurityError):
            service.write_file(self.target, "fake bytes")
        for content in (b"<svg/onload='x'>", png(1) + b"trailing data", b"MZ" * 60000):
            with self.assertRaises(ValueError):
                inspect_image(self.target, content)

    def test_binary_assets_are_compared_byte_for_byte_at_live_verification(self):
        content = png(2)

        def get(endpoint, params):
            self.assertEqual(endpoint, f"/contents/{self.target}")
            return {"path": self.target, "type": "file", "encoding": "base64", "size": len(content),
                    "content": base64.b64encode(content).decode()}

        response = requests.Response()
        response.status_code = 200
        response.raw = BytesIO(content)
        evidence = {"checked_files": []}
        import time
        with patch("requests.Session.get", return_value=response):
            verify_live_website_content(get, "https://example.com/", "a" * 40, [self.target], "/", evidence,
                                        time.monotonic() + 5)
        self.assertEqual(evidence["checked_files"][0]["observed_sha256"], hashlib.sha256(content).hexdigest())

    def test_git_tree_and_review_evidence_use_verified_binary_blob(self):
        service = GitHubService.__new__(GitHubService)
        service._check_authorization = MagicMock()
        service.create_ai_branch = MagicMock()
        service.prepare = MagicMock()
        service.base_commit_sha = service.head_commit_sha = "a" * 40
        service.branch_name = "ai/change-1"
        service.base_tree_sha = "b" * 40
        service.get_branch_info = MagicMock(return_value={"sha": service.base_commit_sha})
        service.change_request = SimpleNamespace(pk=1)
        service.allowed_write_files = {self.target}
        service._files = {self.target: {"mode": "100644"}}
        service._staged_files = {self.target: png(2)}
        service._committed_files = set()
        service._read_original = MagicMock(return_value=png(1))
        binary = png(2)
        oid = hashlib.sha1(f"blob {len(binary)}\0".encode() + binary).hexdigest()
        service._api = MagicMock(side_effect=[
            {"sha": oid}, {"sha": "c" * 40}, {"sha": "d" * 40}, {},
            {"files": [{"filename": self.target, "status": "modified"}]},
            {"type": "file", "encoding": "base64", "content": base64.b64encode(binary).decode()},
        ])
        service.commit_changes()
        blob, tree = service._api.call_args_list[:2]
        self.assertEqual(base64.b64decode(blob.kwargs["data"]["content"]), binary)
        self.assertEqual(tree.kwargs["data"]["tree"], [
            {"path": self.target, "mode": "100644", "type": "blob", "sha": oid},
        ])
        self.assertIn(hashlib.sha256(binary).hexdigest(), service.get_changed_files()[0]["diff"])

    def test_signed_preview_serves_exact_binary_without_login(self):
        with TemporaryDirectory() as directory, override_settings(
            PREVIEW_CACHE_ROOT=directory, ROOT_URLCONF="config.preview_urls",
            PREVIEW_ORIGIN="https://preview.example.com", ALLOWED_HOSTS=["preview.example.com"],
        ):
            bundle = "a" * 32
            asset = Path(directory) / bundle / "after" / self.target
            asset.parent.mkdir(parents=True)
            asset.write_bytes(png(2))
            token = signing.dumps({"bundle_id": bundle}, salt=PREVIEW_SIGNING_SALT)
            response = Client().get(f"/p/{token}/after/{self.target}", secure=True, HTTP_HOST="preview.example.com")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "image/png")
            self.assertEqual(b"".join(response.streaming_content), png(2))

    def test_bounded_worker_cycle_runs_each_stage_once(self):
        from core.management.commands import workflow_worker as command
        cursor = MagicMock()
        cursor.fetchone.return_value = [True]
        db = MagicMock()
        db.cursor.return_value.__enter__.return_value = cursor
        with patch.object(command, "connection", db), patch.object(
            command, "configured_worker_connections", return_value=True,
        ), patch.multiple(command, recover_interrupted_runs=MagicMock(), process_execution=MagicMock(),
                          process_validation=MagicMock(), process_notifications=MagicMock(),
                          process_inboxes=MagicMock()):
            call_command("workflow_worker", once=True, stdout=StringIO())
            for name in ("recover_interrupted_runs", "process_execution", "process_validation",
                         "process_notifications", "process_inboxes"):
                getattr(command, name).assert_called_once()
