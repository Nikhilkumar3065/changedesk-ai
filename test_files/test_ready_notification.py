import smtplib
from contextlib import contextmanager
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.core import signing
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.test import Client, TransactionTestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AIRun, ChangePlan, ChangeRequest, CheckResult, ClientSite, Deployment, EmailMessage, EmailThread,
    FileChange, Mailbox, Screenshot, ToolCallLog, Workspace, WorkspaceMember,
)
from core.services.clarification_service import send_clarification
from core.services.github_service import GitHubServiceError
from core.services.deployment_service import (
    LIVE_AUDIT, _live_identity, _record_outcome, _reserve_merge, _save_live_check, verified_approval,
)
from core.services.notification_service import (
    LIVE_NOTIFICATION, READY_NOTIFICATION, LiveNotificationError, NotificationError,
    ReadyNotificationError, send_live_notification, send_ready_notification,
)
from core.services.preview_storage import PREVIEW_SIGNING_SALT
from core.services.review_service import approve_run, current_approval_evidence, sign_review
from core.services.validation_status import finalize_validation
from core.services.validation_workflow import REQUIRED_CHECK_TYPES


class NotificationFixture:
    page = "membership.html"
    original_id = "<original@example.com>"
    client_id = "<client-reply@example.com>"
    recipient = "client@example.com"

    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.root = Path(root.name)
        config = override_settings(BASE_DIR=self.root, PREVIEW_CACHE_ROOT=self.root / "cache")
        config.enable()
        self.addCleanup(config.disable)

        self.workspace = Workspace.objects.create(name="Test workspace", slug="notification-test")
        self.other_workspace = Workspace.objects.create(name="Other workspace", slug="other-notification-test")
        self.editor = get_user_model().objects.create_user(username="test-notify-editor")
        self.reviewer = get_user_model().objects.create_user(username="test-notify-reviewer")
        WorkspaceMember.objects.create(workspace=self.workspace, user=self.editor, role="editor")
        WorkspaceMember.objects.create(workspace=self.workspace, user=self.reviewer, role="reviewer")
        self.site = ClientSite.objects.create(
            workspace=self.workspace, created_by=self.editor, site_name="Test gym",
            github_owner="test-owner", github_repo="test-gym",
        )
        self.change_request = ChangeRequest.objects.create(
            workspace=self.workspace, site=self.site, created_by=self.editor,
            title="Update heading", target_page=self.page, status="needs_human_review",
            source="email", requester_email=self.recipient,
        )
        self.plan = ChangePlan.objects.create(
            workspace=self.workspace, change_request=self.change_request, status="approved",
            approved_by=self.editor, approved_at=timezone.now(), summary="Update membership heading",
            target_pages=[self.page], target_files=[self.page],
        )
        self.ai_run = self.make_ready_run(1, "a" * 40)
        self.mailbox = Mailbox.objects.create(
            workspace=self.workspace, email_address="agency@example.com",
            connection_status="connected", encrypted_app_password="mock-encrypted",
        )
        Mailbox.objects.create(
            workspace=self.other_workspace, email_address="other@example.com",
            connection_status="connected", encrypted_app_password="other-mock",
        )
        self.thread = EmailThread.objects.create(
            workspace=self.workspace, mailbox=self.mailbox, change_request=self.change_request,
            subject="Membership request", sender_email=self.recipient,
            original_message_id=self.original_id, latest_message_id=self.client_id,
        )
        for message_id, references in ((self.original_id, ""), (self.client_id, self.original_id)):
            EmailMessage.objects.create(
                workspace=self.workspace, mailbox=self.mailbox, thread=self.thread, direction="incoming",
                message_id=message_id, references=references, sender=self.recipient,
                recipient=self.mailbox.email_address, subject=self.thread.subject, delivery_status="received",
            )

        self.smtp_patch = patch("core.services.notification_service.smtplib.SMTP_SSL")
        self.smtp_factory = self.smtp_patch.start()
        self.addCleanup(self.smtp_patch.stop)
        self.smtp = self.smtp_factory.return_value.__enter__.return_value
        self.smtp.send_message.side_effect = self.accept_message
        credential = patch("core.services.notification_service.decrypt_credential", return_value="mock-password")
        credential.start()
        self.addCleanup(credential.stop)
        preview = patch("core.services.preview_storage.create_website_snapshots", side_effect=self.snapshots)
        self.snapshotter = preview.start()
        self.addCleanup(preview.stop)
        write = patch("requests.post", side_effect=AssertionError("Unexpected network write"))
        write.start()
        self.addCleanup(write.stop)
        ai = patch("core.services.ai_service.execute_gemini", side_effect=AssertionError("Unexpected AI execution"))
        ai.start()
        self.addCleanup(ai.stop)

    def make_ready_run(self, attempt, head):
        run = AIRun.objects.create(
            workspace=self.workspace, change_request=self.change_request, change_plan=self.plan,
            attempt_number=attempt, status="completed", termination_reason="validation_passed",
            model_name="test", base_commit_sha="b" * 40, head_commit_sha=head,
            branch_name=f"ai/change-{self.change_request.pk}", pull_request_number=2,
            pull_request_url="https://github.com/test-owner/test-gym/pull/2", completed_at=timezone.now(),
        )
        FileChange.objects.create(workspace=self.workspace, ai_run=run, file_path=self.page, change_type="modified")
        for kind in REQUIRED_CHECK_TYPES:
            CheckResult.objects.create(
                workspace=self.workspace, ai_run=run, check_type=kind, page_path=self.page,
                status="passed", attempt_number=1, details={"commit_sha": head},
            )
        for version, sha in (("before", run.base_commit_sha), ("after", head)):
            storage_path = Path("screenshots") / f"workspace-{self.workspace.pk}" / f"run-{run.pk}" / sha / "page.png"
            full_path = self.root / storage_path
            full_path.parent.mkdir(parents=True)
            full_path.write_bytes(b"\x89PNG\r\n\x1a\nfixture")
            Screenshot.objects.create(
                workspace=self.workspace, ai_run=run, page_path=self.page, screenshot_type=version,
                storage_path=storage_path.as_posix(), commit_sha=sha,
            )
        ToolCallLog.objects.create(
            workspace=self.workspace, ai_run=run, tool_name="validation_finalization", status="success",
            result_summary="validation_passed", arguments={"validation_attempt": 1, "head_commit_sha": head},
        )
        return run

    @contextmanager
    def snapshots(self, workspace_id, run_id, *, for_preview):
        self.assertTrue(for_preview)
        run = AIRun.objects.get(pk=run_id, workspace_id=workspace_id)
        with TemporaryDirectory(dir=self.root) as directory:
            root = Path(directory)
            for name in ("before", "after"):
                (root / name).mkdir()
                (root / name / self.page).write_text(f"<h1>{name} {run.head_commit_sha}</h1>")
            yield {
                "context": {"head_commit_sha": run.head_commit_sha, "target_pages": [self.page],
                            "site_name": self.site.site_name},
                "before_directory": root / "before", "after_directory": root / "after",
            }

    def accept_message(self, message):
        self.assertTrue(transaction.get_autocommit())
        return {}

    def send(self, run=None):
        return send_ready_notification(self.workspace.pk, (run or self.ai_run).pk)

    def ready_messages(self):
        return EmailMessage.objects.filter(notification_type="ready")

    def assert_blocked(self, reason):
        with self.assertRaises(ReadyNotificationError) as raised:
            self.send()
        self.assertEqual(raised.exception.code, reason)
        self.smtp_factory.assert_not_called()
        self.assertFalse(self.ready_messages().exists())
        audit = self.ai_run.tool_calls.filter(tool_name=READY_NOTIFICATION).latest("id")
        self.assertEqual(audit.arguments["reason_code"], reason)


@override_settings(PREVIEW_ORIGIN="https://preview.example.com")
class ReadyNotificationTests(NotificationFixture, TransactionTestCase):
    def test_command_sends_with_verified_mailbox_recipient_thread_and_preview(self):
        stream = StringIO()
        call_command("notify_received", ready=True, workspace_id=self.workspace.pk,
                     run_id=self.ai_run.pk, stdout=stream)
        self.assertIn("notification sent", stream.getvalue())
        self.smtp.login.assert_called_once_with(self.mailbox.email_address, "mock-password")
        message = self.smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], self.recipient)
        self.assertEqual(message["Subject"], "Re: Membership request")
        self.assertEqual(message["In-Reply-To"], self.client_id)
        self.assertEqual(message["References"], f"{self.original_id} {self.client_id}")
        body = message.get_content()
        for text in (f"Request: #{self.change_request.pk}", "Test gym", self.plan.summary,
                     "Awaiting human approval", "have not yet been published"):
            self.assertIn(text, body)

        url = next(line for line in body.splitlines() if line.startswith("https://"))
        parts = urlsplit(url)
        token = parts.path.split("/")[2]
        claims = signing.loads(token, salt=PREVIEW_SIGNING_SALT)
        self.assertEqual(claims["workspace_id"], self.workspace.pk)
        self.assertEqual(claims["run_id"], self.ai_run.pk)
        self.assertEqual(claims["head_commit"], self.ai_run.head_commit_sha)
        with override_settings(ROOT_URLCONF="config.preview_urls", ALLOWED_HOSTS=[parts.hostname]):
            response = Client().get(parts.path, secure=True, HTTP_HOST=parts.hostname)
            self.assertEqual(response.status_code, 200)
            self.assertIn(self.ai_run.head_commit_sha.encode(), b"".join(response.streaming_content))
            self.assertEqual(Client().get(parts.path.replace(token, "invalid"), secure=True,
                                          HTTP_HOST=parts.hostname).status_code, 404)
        outgoing = self.ready_messages().get()
        self.assertEqual(outgoing.delivery_status, "sent")
        self.assertEqual(outgoing.mailbox_id, self.mailbox.pk)
        self.assertEqual(outgoing.thread_id, self.thread.pk)
        self.assertNotIn(token, outgoing.body)
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.original_message_id, self.original_id)
        self.assertEqual(self.thread.latest_message_id, outgoing.message_id)

        browser_client = Client()
        browser_client.force_login(self.reviewer)
        session = browser_client.session
        session["active_workspace_id"] = self.workspace.pk
        session.save()
        for name, args in (
            ("request_detail", [self.change_request.pk]),
            ("validation_detail", [self.ai_run.pk]),
            ("run_log", [self.change_request.pk]),
        ):
            response = browser_client.get(reverse(name, args=args))
            self.assertContains(response, "Ready-for-review")
            self.assertNotContains(response, token)
            if name == "request_detail":
                self.assertContains(response, "Available until expiry")

    def test_duplicate_reservation_cannot_send_twice_and_retry_can_send(self):
        self.assertEqual(self.send(), "sent")
        self.assertEqual(self.send(), "already_exists")
        self.smtp.send_message.assert_called_once()
        retry = self.make_ready_run(2, "c" * 40)
        self.assertEqual(self.send(retry), "sent")
        self.assertEqual(self.ready_messages().count(), 2)
        self.assertEqual(self.smtp.send_message.call_count, 2)

    def test_local_preview_origin_is_blocked_and_can_be_processed_after_configuration(self):
        for origin in ("http://localhost:8001", "https://localhost", "https://127.0.0.1",
                       "https://127.1", "https://10.1.2.3", "https://preview.local",
                       "https://preview.example.com#"):
            with self.subTest(origin=origin), override_settings(PREVIEW_ORIGIN=origin):
                self.assert_blocked("preview_origin_unavailable")
        self.snapshotter.assert_not_called()
        self.assertEqual(self.send(), "sent")

    def test_security_blocked_run_is_ineligible(self):
        ToolCallLog.objects.create(workspace=self.workspace, ai_run=self.ai_run,
                                   tool_name="automatic_repair", status="blocked")
        self.assert_blocked("not_review_ready")

    def test_uncertain_repair_is_ineligible(self):
        AIRun.objects.filter(pk=self.ai_run.pk).update(auto_fix_attempted=True)
        self.assert_blocked("not_review_ready")

    def test_superseded_run_is_ineligible(self):
        self.make_ready_run(2, "c" * 40)
        self.assert_blocked("not_review_ready")

    def test_incomplete_validation_is_ineligible(self):
        self.ai_run.check_results.filter(check_type="missing_title").delete()
        self.assert_blocked("not_review_ready")

    def test_validation_still_running_and_open_transactions_cannot_send(self):
        with transaction.atomic():
            with self.assertRaisesMessage(NotificationError, "requires committed validation"):
                self.send()
        self.assertFalse(self.ai_run.tool_calls.filter(tool_name=READY_NOTIFICATION).exists())
        AIRun.objects.filter(pk=self.ai_run.pk).update(status="checking")
        self.assert_blocked("not_review_ready")

    def test_draft_plan_is_ineligible(self):
        ChangePlan.objects.filter(pk=self.plan.pk).update(status="draft")
        self.assert_blocked("not_review_ready")

    def test_cross_workspace_is_rejected_without_creating_an_audit(self):
        with self.assertRaises(ReadyNotificationError):
            send_ready_notification(self.other_workspace.pk, self.ai_run.pk)
        self.assertFalse(self.ai_run.tool_calls.filter(tool_name=READY_NOTIFICATION).exists())
        self.smtp_factory.assert_not_called()

    def test_disconnected_or_missing_original_mailbox_does_not_fall_back(self):
        Mailbox.objects.filter(pk=self.mailbox.pk).update(is_active=False)
        self.assert_blocked("disconnected_mailbox")
        # A foreign workspace mailbox cannot serve as the original mailbox.
        other = Mailbox.objects.get(workspace=self.other_workspace)
        EmailThread.objects.filter(pk=self.thread.pk).update(mailbox=other)
        self.assert_blocked("missing_thread")
        Mailbox.objects.filter(pk=self.mailbox.pk).update(workspace=self.other_workspace)
        self.assert_blocked("missing_mailbox")

    def test_form_without_original_email_is_reported_safely(self):
        ChangeRequest.objects.filter(pk=self.change_request.pk).update(source="form")
        EmailThread.objects.filter(pk=self.thread.pk).update(change_request=None)
        self.assert_blocked("missing_thread")

    def test_recipient_mismatch_is_blocked(self):
        ChangeRequest.objects.filter(pk=self.change_request.pk).update(requester_email="other-client@example.com")
        self.assert_blocked("invalid_recipient")

    def test_preview_generation_error_and_head_mismatch_are_blocked(self):
        self.snapshotter.side_effect = GitHubServiceError("private error payload")
        self.assert_blocked("preview_failed")
        with patch("core.services.preview_storage.create_preview_bundle", return_value={
            "head_commit_sha": "c" * 40, "after_url": "https://preview.example.com/p/unused/after/membership.html",
        }):
            self.assert_blocked("preview_failed")

    @override_settings(
        CHANGEDESK_STORAGE_BACKEND="supabase",
        SUPABASE_URL="https://storage.example.com",
        SUPABASE_PREVIEWS_BUCKET="changedesk-previews",
        SUPABASE_SECRET_KEY="mock-storage-secret",
    )
    def test_ready_command_reports_storage_failure_and_can_prepare_on_next_attempt(self):
        def response(status):
            mock = MagicMock()
            mock.__enter__.return_value = mock
            mock.status_code = status
            mock.text = "private upstream error"
            return mock

        with patch("core.services.storage_service.requests.request") as storage:
            storage.side_effect = [response(503), response(200), response(200)]
            with self.assertRaisesMessage(
                CommandError, "Private preview storage rejected the request. HTTP 503.",
            ) as raised:
                call_command("notify_received", ready=True, workspace_id=self.workspace.pk, run_id=self.ai_run.pk)
            audit = self.ai_run.tool_calls.filter(tool_name=READY_NOTIFICATION).latest("id")
            self.assertEqual(audit.arguments["reason_code"], "preview_failed")
            self.assertEqual(audit.arguments["preview_failure"], "storage_http")
            self.assertEqual(audit.arguments["preview_http_status"], 503)
            self.assertNotIn("private upstream error", str(raised.exception) + str(audit.arguments))
            self.assertNotIn("mock-storage-secret", str(raised.exception) + str(audit.arguments))
            self.smtp_factory.assert_not_called()
            self.assertFalse(self.ready_messages().exists())

            call_command(
                "notify_received", ready=True, workspace_id=self.workspace.pk,
                run_id=self.ai_run.pk, stdout=StringIO(),
            )

        self.assertEqual([call.args[0] for call in storage.call_args_list], ["POST", "POST", "POST"])
        self.smtp.send_message.assert_called_once()
        self.assertIn("https://preview.example.com/p/", self.smtp.send_message.call_args.args[0].get_content())
        self.assertEqual(self.ready_messages().get().delivery_status, "sent")

    def test_smtp_rejection_is_failed_and_records_only_safe_information(self):
        self.smtp.send_message.side_effect = smtplib.SMTPDataError(550, b"private error payload")
        with self.assertRaisesMessage(ReadyNotificationError, "SMTP rejected the email"):
            self.send()
        self.assertEqual(self.ready_messages().get().delivery_status, "failed")
        self.assertFalse(self.ai_run.tool_calls.filter(result_summary__contains="private").exists())

    def test_authentication_and_pre_send_timeout_are_failed(self):
        for error, code in (
            (smtplib.SMTPAuthenticationError(535, b"private info"), "smtp_authentication_failed"),
            (TimeoutError("private info"), "smtp_timeout"),
        ):
            with self.subTest(code=code):
                run = self.make_ready_run(self.ai_run.attempt_number + 1, str(self.ai_run.attempt_number) * 40)
                self.ai_run = run
                self.smtp.login.side_effect = error
                with self.assertRaises(ReadyNotificationError) as raised:
                    self.send()
                self.assertEqual(raised.exception.code, code)
        self.assertEqual(self.ready_messages().filter(delivery_status="failed").count(), 2)
        self.smtp.send_message.assert_not_called()

    def test_uncertain_acceptance_is_pending_and_not_resent(self):
        self.smtp.send_message.side_effect = TimeoutError("private error payload")
        with self.assertRaises(ReadyNotificationError) as raised:
            self.send()
        self.assertEqual(raised.exception.code, "smtp_uncertain")
        self.assertEqual(self.ready_messages().get().delivery_status, "pending")
        self.assertEqual(self.send(), "already_exists")
        self.smtp.send_message.assert_called_once()
        reviewer = Client()
        reviewer.force_login(self.reviewer)
        response = reviewer.get(reverse("request_detail", args=[self.change_request.pk]))
        self.assertContains(response, "Delivery unconfirmed")
        self.assertContains(response, "Do not resend automatically")

    def test_transient_presend_error_retries_without_duplicate_reservation(self):
        self.smtp.login.side_effect = [TimeoutError(), None]
        with patch("core.services.notification_service.time.sleep"):
            self.assertEqual(self.send(), "sent")
        self.assertEqual(self.smtp.login.call_count, 2)
        self.smtp.send_message.assert_called_once()
        self.assertEqual(self.ready_messages().get().delivery_status, "sent")

    def test_validation_commit_succeeds_before_notification_failure(self):
        ChangeRequest.objects.filter(pk=self.change_request.pk).update(status="checking")
        AIRun.objects.filter(pk=self.ai_run.pk).update(status="checking", termination_reason="pull_request_created")
        context = {
            "request_id": self.change_request.pk, "site_id": self.site.pk, "workspace_id": self.workspace.pk,
            "run_id": self.ai_run.pk, "head_commit_sha": self.ai_run.head_commit_sha,
            "base_commit_sha": self.ai_run.base_commit_sha, "target_pages": [self.page], "changed_files": [self.page],
        }
        with patch("core.services.validation_status.build_validation_context", return_value=context):
            finalize_validation(self.workspace.pk, self.ai_run.pk, {
                **context, "attempt_number": 1, "check_ids": list(self.ai_run.check_results.values_list("pk", flat=True)),
                "screenshot_ids": list(self.ai_run.screenshots.values_list("pk", flat=True)),
            })
        self.smtp_factory.assert_not_called()
        self.smtp.send_message.side_effect = smtplib.SMTPDataError(550, b"rejected")
        with self.assertRaises(ReadyNotificationError):
            self.send()
        self.ai_run.refresh_from_db()
        self.change_request.refresh_from_db()
        self.assertEqual(self.ai_run.status, "completed")
        self.assertEqual(self.change_request.status, "needs_human_review")

    def test_existing_acknowledgement_and_clarification_still_use_the_thread(self):
        call_command("notify_received", stdout=StringIO())
        self.assertEqual(EmailMessage.objects.get(notification_type="received").delivery_status, "sent")
        self.change_request.status = "clarification_required"
        self.change_request.save(update_fields=["status"])
        self.assertEqual(send_clarification(self.change_request), "sent")
        clarification = EmailMessage.objects.get(notification_type="clarification")
        self.assertEqual(clarification.delivery_status, "sent")
        self.assertEqual(clarification.in_reply_to, self.client_id)
        self.assertEqual(clarification.thread_id, self.thread.pk)


@override_settings(PREVIEW_ORIGIN="https://preview.example.com")
class LiveNotificationTests(NotificationFixture, TransactionTestCase):
    live_root = "https://test-owner.github.io/test-gym/"
    merge_sha = "d" * 40

    def setUp(self):
        super().setUp()
        self.site.live_url = self.live_root
        self.site.save(update_fields=["live_url"])
        self.ai_run.refresh_from_db()
        context, evidence = current_approval_evidence(self.ai_run)
        with patch("core.services.review_service.build_validation_context", return_value=context):
            approve_run(
                run=self.ai_run, reviewer=self.reviewer,
                token=sign_review(evidence, self.ai_run, self.reviewer.pk), comment="Approved",
            )

    def make_deployment(self, *, merged=True, live=True, source="/"):
        approval = verified_approval(self.ai_run, self.reviewer)
        deployment = _reserve_merge(self.ai_run, self.reviewer, approval)
        if merged:
            _record_outcome(deployment, status="deploying", merge_sha=self.merge_sha)
            deployment.refresh_from_db()
        if live:
            identity = _live_identity(deployment, self.reviewer)
            evidence = {
                "publication_method": "legacy", "publication_status": "built",
                "observed_publication_sha": self.merge_sha, "live_content": "exact_match",
                "checked_files": [{"path": self.page, "expected_sha256": "e" * 64,
                                   "observed_sha256": "e" * 64}],
            }
            if source is not None:
                evidence["publication_source"] = source
            _save_live_check(
                deployment, self.reviewer, identity, evidence, "live",
                "GitHub Pages publication and public file contents are verified live.", sha=self.merge_sha,
            )
            deployment.refresh_from_db()
        return deployment

    def send_live(self, deployment):
        return send_live_notification(self.workspace.pk, deployment.pk)

    def live_messages(self):
        return EmailMessage.objects.filter(notification_type="live")

    def assert_live_blocked(self, deployment, code="not_verified_live"):
        with self.assertRaises(LiveNotificationError) as raised:
            self.send_live(deployment)
        self.assertEqual(raised.exception.code, code)
        self.smtp_factory.assert_not_called()
        self.assertFalse(self.live_messages().exists())

    def test_verified_live_command_delivers_canonical_page_and_renders_status(self):
        deployment = self.make_deployment()
        stream = StringIO()
        call_command("notify_received", live=True, workspace_id=self.workspace.pk,
                     deployment_id=deployment.pk, stdout=stream)
        self.assertIn("Approved and live notification sent", stream.getvalue())
        self.smtp.login.assert_called_once_with(self.mailbox.email_address, "mock-password")
        message = self.smtp.send_message.call_args.args[0]
        self.assertEqual(message["To"], self.recipient)
        self.assertEqual(message["Subject"], "Re: Membership request")
        self.assertEqual(message["In-Reply-To"], self.client_id)
        self.assertEqual(message["References"], f"{self.original_id} {self.client_id}")
        body = message.get_content()
        for text in (f"Request: #{self.change_request.pk}", self.site.site_name, self.plan.summary,
                     self.live_root + self.page, "has been approved and is now live"):
            self.assertIn(text, body)
        self.assertNotIn("preview.example.com", body)
        self.assertNotIn(self.ai_run.pull_request_url, body)
        outgoing = self.live_messages().get()
        self.assertEqual(outgoing.thread_id, self.thread.pk)
        self.assertEqual(outgoing.mailbox_id, self.mailbox.pk)
        self.assertEqual(outgoing.delivery_status, "sent")
        self.assertIn(self.merge_sha, outgoing.message_id)
        self.snapshotter.assert_not_called()
        browser_client = Client()
        browser_client.force_login(self.reviewer)
        for name, args in (
            ("request_detail", [self.change_request.pk]),
            ("validation_detail", [self.ai_run.pk]),
            ("run_log", [self.change_request.pk]),
        ):
            response = browser_client.get(reverse(name, args=args))
            self.assertContains(response, "Approved and live email")
            self.assertContains(response, "Approved and live notification sent.")
            self.assertContains(response, f'href="{self.live_root}{self.page}"')

    def test_received_ready_and_live_share_the_thread_and_latest_confirmed_reply(self):
        call_command("notify_received", stdout=StringIO())
        self.assertEqual(self.send(), "sent")
        ready = self.ready_messages().get()
        received = EmailMessage.objects.get(notification_type="received")
        self.assertEqual(received.thread_id, ready.thread_id)
        deployment = self.make_deployment(source=None)
        self.assertEqual(self.send_live(deployment), "sent")
        outgoing = self.live_messages().get()
        self.assertEqual(outgoing.thread_id, ready.thread_id)
        self.assertEqual(outgoing.in_reply_to, ready.message_id)
        self.assertEqual(outgoing.references.split(), [self.original_id, self.client_id, ready.message_id])
        message = self.smtp.send_message.call_args.args[0]
        self.assertIn(f"\n{self.live_root}\n", message.get_content())
        self.thread.refresh_from_db()
        self.assertEqual(self.thread.original_message_id, self.original_id)
        self.assertEqual(self.thread.latest_message_id, outgoing.message_id)

    def test_failed_ready_delivery_does_not_prevent_live_delivery(self):
        self.smtp.send_message.side_effect = smtplib.SMTPDataError(550, b"rejected")
        with self.assertRaises(ReadyNotificationError):
            self.send()
        self.smtp.send_message.side_effect = self.accept_message
        self.assertEqual(self.send_live(self.make_deployment()), "sent")
        self.assertEqual(self.live_messages().get().in_reply_to, self.client_id)

    def test_scoped_live_command_rejects_missing_and_conflicting_arguments(self):
        for options in (
            {"live": True}, {"live": True, "workspace_id": 1, "deployment_id": -1},
            {"live": True, "workspace_id": 1, "deployment_id": 1, "run_id": 1},
            {"live": True, "ready": True}, {"deployment_id": 1},
        ):
            with self.subTest(options=options), self.assertRaises(CommandError):
                call_command("notify_received", stdout=StringIO(), **options)
        self.smtp_factory.assert_not_called()

    def test_approval_without_merge_cannot_send(self):
        self.assert_live_blocked(self.make_deployment(merged=False, live=False))

    def test_merge_without_verification_and_failed_or_uncertain_status_cannot_send(self):
        deployment = self.make_deployment(live=False)
        self.assert_live_blocked(deployment)
        for state in ("failed", "pending"):
            with self.subTest(state=state):
                Deployment.objects.filter(pk=deployment.pk).update(status=state, error_message="Uncertain outcome")
                self.assert_live_blocked(deployment)

    def test_later_failed_verification_blocks_previously_live_record(self):
        deployment = self.make_deployment()
        ToolCallLog.objects.create(
            workspace=self.workspace, ai_run=self.ai_run, tool_name=LIVE_AUDIT, status="failed",
            arguments={"deployment_id": deployment.pk, "outcome": "unsafe"},
        )
        self.assert_live_blocked(deployment)

    def test_rollback_is_excluded(self):
        deployment = self.make_deployment()
        Deployment.objects.filter(pk=deployment.pk).update(deployment_type="rollback")
        self.assert_live_blocked(deployment)

    def test_newer_deployment_or_rollback_supersedes_notification(self):
        deployment = self.make_deployment()
        newer = Deployment.objects.create(
            workspace=self.workspace, site=self.site, change_request=self.change_request,
            ai_run=self.ai_run, approved_by=self.reviewer, status="pending", deployment_type="rollback",
        )
        self.assert_live_blocked(deployment)
        Deployment.objects.filter(pk=newer.pk).update(status="live", deployment_type="deployment")
        self.assert_live_blocked(deployment)

    def test_cross_workspace_deployment_cannot_create_a_delivery_or_audit(self):
        deployment = self.make_deployment()
        with self.assertRaises(LiveNotificationError):
            send_live_notification(self.other_workspace.pk, deployment.pk)
        self.assertFalse(self.ai_run.tool_calls.filter(tool_name=LIVE_NOTIFICATION).exists())
        self.smtp_factory.assert_not_called()

    def test_inconsistent_approval_or_publication_evidence_is_rejected(self):
        deployment = self.make_deployment()
        audit = self.ai_run.tool_calls.get(tool_name=LIVE_AUDIT)
        original = audit.arguments.copy()
        for changes in ({"live_content": "different"}, {"observed_publication_sha": "f" * 40},
                        {"verified_at": "invalid"}, {"checked_files": []}):
            with self.subTest(changes=changes):
                ToolCallLog.objects.filter(pk=audit.pk).update(arguments={**original, **changes})
                self.assert_live_blocked(deployment)
        ToolCallLog.objects.filter(pk=audit.pk).update(arguments=original)
        ChangePlan.objects.filter(pk=self.plan.pk).update(summary="Changed after approval")
        self.assert_live_blocked(deployment)

    def test_unregistered_live_url_is_rejected(self):
        deployment = self.make_deployment()
        for url in ("http://localhost:8001", self.ai_run.pull_request_url, "https://preview.example.com"):
            with self.subTest(url=url):
                ClientSite.objects.filter(pk=self.site.pk).update(live_url=url)
                Deployment.objects.filter(pk=deployment.pk).update(live_url=url)
                self.assert_live_blocked(deployment)

    def test_security_blocked_run_is_rejected(self):
        deployment = self.make_deployment()
        ToolCallLog.objects.create(workspace=self.workspace, ai_run=self.ai_run,
                                   tool_name="automatic_repair", status="blocked")
        self.assert_live_blocked(deployment)

    def test_reservation_blocks_duplicate_during_smtp_and_on_later_runs(self):
        deployment = self.make_deployment()

        def send_while_reserved(message):
            self.assertEqual(self.live_messages().get().delivery_status, "pending")
            self.assertEqual(self.send_live(deployment), "already_exists")
            return self.accept_message(message)

        self.smtp.send_message.side_effect = send_while_reserved
        self.assertEqual(self.send_live(deployment), "sent")
        self.assertEqual(self.send_live(deployment), "already_exists")
        self.assertEqual(self.live_messages().count(), 1)
        self.smtp.send_message.assert_called_once()

    def test_missing_and_disconnected_original_mailbox_are_reported(self):
        deployment = self.make_deployment()
        Mailbox.objects.filter(pk=self.mailbox.pk).update(connection_status="disconnected")
        self.assert_live_blocked(deployment, "disconnected_mailbox")
        Mailbox.objects.filter(pk=self.mailbox.pk).update(workspace=self.other_workspace)
        self.assert_live_blocked(deployment, "missing_mailbox")

    def test_form_without_thread_does_not_send(self):
        deployment = self.make_deployment()
        ChangeRequest.objects.filter(pk=self.change_request.pk).update(source="form")
        EmailThread.objects.filter(pk=self.thread.pk).update(change_request=None)
        self.assert_live_blocked(deployment, "missing_thread")

    def test_confirmed_smtp_failure_preserves_live_status(self):
        deployment = self.make_deployment()
        self.smtp.send_message.side_effect = smtplib.SMTPDataError(550, b"private failure details")
        with self.assertRaisesMessage(LiveNotificationError, "SMTP rejected the email"):
            self.send_live(deployment)
        self.assertEqual(self.live_messages().get().delivery_status, "failed")
        self.assertFalse(self.ai_run.tool_calls.filter(result_summary__contains="private").exists())
        deployment.refresh_from_db()
        self.change_request.refresh_from_db()
        self.assertEqual(deployment.status, "live")
        self.assertEqual(self.change_request.status, "live")
        self.assertEqual(deployment.deployed_commit_sha, self.merge_sha)

    def test_uncertain_smtp_acceptance_stays_pending_and_is_not_resent(self):
        deployment = self.make_deployment()
        self.smtp.send_message.side_effect = TimeoutError("private timeout details")
        with self.assertRaisesMessage(LiveNotificationError, "SMTP acceptance could not be confirmed"):
            self.send_live(deployment)
        self.assertEqual(self.live_messages().get().delivery_status, "pending")
        self.assertEqual(self.send_live(deployment), "already_exists")
        self.smtp.send_message.assert_called_once()
        browser_client = Client()
        browser_client.force_login(self.reviewer)
        response = browser_client.get(reverse("request_detail", args=[self.change_request.pk]))
        self.assertContains(response, "Delivery unconfirmed")
        self.assertContains(response, "Do not resend automatically")

    def test_cannot_send_before_the_verification_transaction_commits(self):
        deployment = self.make_deployment()
        with transaction.atomic(), self.assertRaisesMessage(NotificationError, "requires committed"):
            self.send_live(deployment)
        self.smtp_factory.assert_not_called()
        self.assertFalse(self.live_messages().exists())
