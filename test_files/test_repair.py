from base64 import b64decode
from contextlib import nullcontext
from decimal import Decimal
from io import BytesIO, TextIOWrapper
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.test import SimpleTestCase, TestCase

from core.models import AIRun, ChangePlan, ChangeRequest, ClientSite, Workspace, WorkspaceMember
from core.services.github_service import GitHubSecurityError, GitHubServiceError
from core.services.repair_execution import reserve_repair_attempt, verify_staged_repair
from core.services.repair_github_service import RepairGitHubService
from core.services.repair_publish_service import publish_repair_commit
from core.services.repair_scope import RepairVerificationError
from core.services.review_service import ApprovalError, current_approval_evidence
from core.services.validation_context import preview_run_allowed


class StagedTitleRepairTests(SimpleTestCase):
    path = "membership.html"
    original = '<html>\r\n<head>\r\n</head>\r\n<body><p>999/-</p></body>\r\n</html>'
    title = "<title>Membership | FitZone Gym</title>"

    def test_repair_staging_restores_only_uniform_crlf_and_publishes_exact_bytes(self):
        context = {
            "workspace_id": 1, "request_id": 1, "ai_branch": "ai/change-1",
            "base_commit_sha": "a" * 40, "head_commit_sha": "b" * 40,
            "pull_request_number": 1, "owner": "test-owner", "repository": "test-site",
            "base_branch": "main", "target_pages": [self.path], "changed_files": [self.path],
        }
        for original in (
            self.original,
            self.original.replace("\r\n", "\n"),
            self.original.replace("\r\n", "\n", 1),
        ):
            with self.subTest(original=original), TemporaryDirectory() as directory:
                (Path(directory) / self.path).write_bytes(original.encode())
                service = RepairGitHubService(
                    directory, context, [self.path], [self.path],
                    site=SimpleNamespace(live_url="https://example.com"),
                )
                self.assertEqual(service.read_file(self.path), original)
                submitted = original.replace("\r\n", "\n").replace(
                    "</head>", f"    {self.title}\n</head>",
                )
                service.write_file(self.path, submitted)
                decision = {"failed_checks": [
                    {"page_path": self.path, "check_type": "missing_title", "details": {}},
                ]}
                if "\r\n" in original and "\n" in original.replace("\r\n", ""):
                    self.assertEqual(service.get_staged_files()[self.path], submitted)
                    with self.assertRaises(RepairVerificationError):
                        verify_staged_repair(service, decision)
                    continue

                self.assertEqual(verify_staged_repair(service, decision)["improved_checks"], 1)
                commit_input = service.build_commit_input()
                self.assertEqual(commit_input["expectedHeadOid"], context["head_commit_sha"])
                newline = "\r\n" if "\r\n" in original else "\n"
                expected = original.replace("</head>", f"    {self.title}{newline}</head>")
                contents = commit_input["fileChanges"]["additions"][0]["contents"]
                self.assertEqual(b64decode(contents), expected.encode())

    def verify(self, content, path=None):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            (root / self.path).write_bytes(self.original.encode())
            service = SimpleNamespace(
                root=root,
                context={"target_pages": [self.path], "changed_files": [self.path]},
                site=SimpleNamespace(live_url="https://example.com"),
                allowed_write_files={self.path},
                _read_original=lambda path: (root / path).read_bytes().decode(),
                get_staged_files=lambda: {path or self.path: content},
            )
            return verify_staged_repair(service, {"failed_checks": [
                {"page_path": self.path, "check_type": "missing_title", "details": {}},
            ]})

    def test_title_only_repair_passes_scope_and_staged_validation(self):
        for title in (self.title, f"    {self.title}\r\n", "  <title>\r\n  Membership\r\n  </title>\r\n"):
            with self.subTest(title=title):
                content = self.original.replace("</head>", title + "</head>")
                self.assertEqual(self.verify(content)["improved_checks"], 1)

    def test_unsafe_markup_and_unrelated_changes_remain_blocked(self):
        plain = self.original.replace("</head>", self.title + "</head>")
        cases = [
            (plain.replace("999/-", "899/-"), "unrelated_html_changes"),
            (plain.replace("</body>", "<p>New copy</p></body>"), "unrelated_html_changes"),
            (plain.replace("<body>", '<body class="extra">'), "unrelated_html_changes"),
            (plain.replace("<p>", '<p onclick="example()">'), "unrelated_html_changes"),
            (plain.replace("<title>", '<title onclick="example()">'), "unsafe_title_markup"),
            (plain.replace(self.title, "<title><script></script></title>"), "unsafe_title_markup"),
            (plain.replace("<p>", '<p><a href="extra.html">Extra</a>'), "unrelated_html_structure"),
            (plain.replace("\r\n", "\n"), "unrelated_html_changes"),
        ]
        for content, code in cases:
            with self.subTest(code=code):
                with self.assertRaises(RepairVerificationError) as error:
                    self.verify(content)
                self.assertEqual(error.exception.code, code)
        with self.assertRaises(RepairVerificationError) as error:
            self.verify(plain, "unapproved.html")
        self.assertEqual(error.exception.code, "unauthorized_file")
        self.assertIsNone(error.exception.path)

    def test_staged_validation_rejects_regression_after_scope_passes(self):
        plain = self.original.replace("</head>", self.title + "</head>")
        before = {"missing_title": {"status": "failed"}, "broken_link": {"status": "passed"}}
        after = {"missing_title": {"status": "passed"}, "broken_link": {"status": "failed"}}
        with patch("core.services.repair_execution.check_html_page", side_effect=[before, after]):
            with self.assertRaises(RepairVerificationError) as error:
                self.verify(plain)
        self.assertEqual(error.exception.code, "validation_regression")
        self.assertEqual(error.exception.stage, "staged_validation")


class RepairWorkflowTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        workspace = Workspace.objects.create(name="Test agency", slug="test-agency")
        cls.editor = get_user_model().objects.create_user(username="test-editor")
        WorkspaceMember.objects.create(workspace=workspace, user=cls.editor, role="editor")
        site = ClientSite.objects.create(
            workspace=workspace, created_by=cls.editor, site_name="Test website",
            github_owner="test-owner", github_repo="test-site",
        )
        request = ChangeRequest.objects.create(
            workspace=workspace, site=site, title="Test change", status="checking",
        )
        plan = ChangePlan.objects.create(
            workspace=workspace, change_request=request, status="approved",
            approved_by=cls.editor, target_files=["membership.html"],
        )
        cls.ai_run = AIRun.objects.create(
            workspace=workspace, change_request=request, change_plan=plan, status="checking",
            estimated_cost=Decimal("0"), head_commit_sha="a" * 40,
            base_commit_sha="b" * 40, pull_request_number=2,
            termination_reason="pull_request_created",
            execution_limits={"max_tool_calls": 10, "max_ai_rounds": 10, "max_output_tokens": 100,
                              "max_execution_seconds": 60, "max_estimated_cost": "1"},
        )

    def setUp(self):
        self.decision = {
            "eligible": True, "run_id": self.ai_run.pk, "workspace_id": self.ai_run.workspace_id,
            "head_commit_sha": self.ai_run.head_commit_sha,
        }
        self.service = SimpleNamespace(plan=self.ai_run.change_plan)

    def exercise_repair_workflow(self, *, remaining_failure=False, unauthorized=False):
        from contextlib import ExitStack

        from django.test import override_settings
        from django.urls import reverse

        from core.models import AIExecutionSettings, CheckResult, FileChange, Screenshot
        from core.services.validation_status import run_final_validation

        run = self.ai_run
        change = run.change_request
        site = change.site
        page = "membership.html"
        old_head, new_head = run.head_commit_sha, "c" * 40
        context = {
            "workspace_id": run.workspace_id, "request_id": change.pk, "run_id": run.pk,
            "site_id": site.pk, "site_name": site.site_name, "owner": site.github_owner,
            "repository": site.github_repo, "base_branch": site.github_branch,
            "base_commit_sha": run.base_commit_sha, "pull_request_number": run.pull_request_number,
            "ai_branch": f"ai/change-{change.pk}", "pull_request_url": "",
            "target_pages": [page], "changed_files": [page],
        }
        run.execution_limits["max_auto_fix_attempts"] = 1
        run.save(update_fields=["execution_limits"])
        AIExecutionSettings.objects.create(workspace_id=run.workspace_id, max_auto_fix_attempts=1)
        FileChange.objects.create(workspace_id=run.workspace_id, ai_run=run, file_path=page, change_type="modified")

        with TemporaryDirectory() as temp, ExitStack() as stack:
            root = Path(temp)
            stack.enter_context(override_settings(BASE_DIR=root))
            snapshots = {}
            for head in (old_head, new_head):
                snapshots[head] = root / head
                snapshots[head].mkdir()
                (snapshots[head] / "logo.png").write_bytes(b"existing asset")
            initial = StagedTitleRepairTests.original
            if remaining_failure:
                initial = initial.replace("</body>", '<img src="logo.png"></body>')
            (snapshots[old_head] / page).write_bytes(initial.encode())
            repaired = initial.replace("</head>", "<title>Membership</title></head>")

            def current_context(*args, **kwargs):
                sha = AIRun.objects.get(pk=run.pk).head_commit_sha
                return {**context, "head_commit_sha": sha}

            def snapshot(**kwargs):
                info = current_context()
                return nullcontext({"context": info, "after_directory": snapshots[info["head_commit_sha"]]})

            def capture(**kwargs):
                sha = current_context()["head_commit_sha"]
                results = []
                for kind, commit in (("before", run.base_commit_sha), ("after", sha)):
                    path = Path("screenshots") / f"workspace-{run.workspace_id}" / f"run-{run.pk}" / commit / "page.png"
                    (root / path).parent.mkdir(parents=True, exist_ok=True)
                    (root / path).write_bytes(b"\x89PNG\r\n\x1a\nfixture")
                    shot, _ = Screenshot.objects.get_or_create(
                        workspace_id=run.workspace_id, ai_run=run, page_path=page, screenshot_type=kind,
                        commit_sha=commit, defaults={"storage_path": path.as_posix()},
                    )
                    results.append(shot)
                return results

            def gemini(*, service, repair_prompt, **kwargs):
                self.assertIn('"check_type": "missing_title"', repair_prompt)
                self.assertIn(page, repair_prompt)
                self.assertEqual(service.read_file(page), initial)
                update = repaired.replace("999/-", "899/-") if unauthorized else repaired
                service.write_file(page, update)

            def publish(*, service, **kwargs):
                self.assertEqual(service.build_commit_input()["expectedHeadOid"], old_head)
                (snapshots[new_head] / page).write_bytes(service.get_staged_files()[page].encode())
                return new_head

            for module in ("validation_workflow", "validation_status", "repair_service"):
                stack.enter_context(patch(f"core.services.{module}.build_validation_context", side_effect=current_context))
            for module in ("validation_service", "repair_github_service"):
                stack.enter_context(patch(f"core.services.{module}.create_website_snapshots", side_effect=snapshot))
            stack.enter_context(patch("core.services.validation_workflow.run_screenshot_capture", side_effect=capture))
            model = stack.enter_context(patch("core.services.repair_execution.execute_gemini", side_effect=gemini))
            publisher = stack.enter_context(patch("core.services.repair_execution.publish_repair_commit", side_effect=publish))
            stack.enter_context(patch("core.services.repair_execution.verify_published_repair", return_value=[
                {"filename": page, "patch": "+<title>Membership</title>", "additions": 1, "deletions": 0},
            ]))
            result = run_final_validation(run.workspace_id, run.pk)
            run.refresh_from_db()
            change.refresh_from_db()
            model.assert_called_once()
            self.assertTrue(run.auto_fix_attempted)
            self.assertEqual(CheckResult.objects.get(ai_run=run, attempt_number=1, check_type="missing_title").status, "failed")
            audit = run.tool_calls.get(tool_name="automatic_repair")
            self.client.force_login(self.editor)
            if unauthorized:
                publisher.assert_not_called()
                self.assertEqual((change.status, run.head_commit_sha), ("needs_human", old_head))
                self.assertTrue(result["security_blocked"])
                self.assertEqual(audit.arguments["reason_code"], "unrelated_html_changes")
                return
            publisher.assert_called_once()
            self.assertEqual((run.head_commit_sha, result["attempt_number"]), (new_head, 2))
            self.assertEqual(CheckResult.objects.get(ai_run=run, attempt_number=2, check_type="missing_title").status, "passed")
            self.assertEqual(change.status, "needs_human" if remaining_failure else "needs_human_review")
            self.assertEqual(audit.status, "failed" if remaining_failure else "success")
            report = self.client.get(reverse("validation_detail", args=[run.pk]))
            self.assertContains(report, "Failed checks before automatic repair")
            self.assertContains(report, "Automatic Repair Attempted")
            self.assertContains(self.client.get(reverse("run_log", args=[change.pk])), audit.result_summary)

    def test_title_repair_revalidates_and_reaches_human_review(self):
        self.exercise_repair_workflow()

    def test_partial_repair_revalidates_and_needs_human(self):
        self.exercise_repair_workflow(remaining_failure=True)

    def test_unrelated_repair_changes_are_blocked_before_publication(self):
        self.exercise_repair_workflow(unauthorized=True)

    def test_reservation_cannot_be_consumed_twice(self):
        reserve_repair_attempt(self.service, self.decision)
        with self.assertRaisesMessage(GitHubServiceError, "Automatic repair already attempted"):
            reserve_repair_attempt(self.service, self.decision)

    def test_reservation_rejects_exhausted_budget(self):
        AIRun.objects.filter(pk=self.ai_run.pk).update(tool_call_count=10)
        with self.assertRaisesMessage(GitHubServiceError, "Repair execution budget exhausted"):
            reserve_repair_attempt(self.service, self.decision)
        self.ai_run.refresh_from_db()
        self.assertFalse(self.ai_run.auto_fix_attempted)

    def test_expected_head_protected_before_publish(self):
        context = {"request_id": self.ai_run.change_request_id, "base_branch": "main",
                   "owner": "test-owner", "repository": "test-site"}
        service = RepairGitHubService.__new__(RepairGitHubService)
        service.context = context
        service.branch_name = f"ai/change-{self.ai_run.change_request_id}"
        service.base_commit_sha = self.ai_run.base_commit_sha
        service.head_commit_sha = self.ai_run.head_commit_sha
        service.allowed_write_files = {"membership.html"}
        service._files = {"membership.html": None}
        service._staged_files = {"membership.html": "<title>Example</title>"}
        self.assertEqual(service.build_commit_input()["expectedHeadOid"], self.ai_run.head_commit_sha)
        run = reserve_repair_attempt(self.service, self.decision)
        service.plan = run.change_plan
        service.head_commit_sha = "c" * 40
        with patch("core.services.repair_publish_service.build_validation_context", return_value=context), \
                patch("core.services.repair_publish_service.requests.post") as post:
            with self.assertRaises(RepairVerificationError) as error:
                publish_repair_commit(run, service, deadline=0)
        self.assertEqual(error.exception.code, "repair_reservation_mismatch")
        post.assert_not_called()

    def test_command_reports_recorded_security_block_without_refinalizing(self):
        prefix = "core.services.repair_execution."
        evidence = {
            **self.decision, "request_id": self.ai_run.change_request_id, "site_name": "Test website",
            "attempt_number": 1, "pull_request_number": 2, "base_commit_sha": self.ai_run.base_commit_sha,
            "validated_pages": ["membership.html"], "total_checks": 1, "passed_checks": 0,
            "failed_checks_count": 1, "warning_checks": 0, "error_checks": 0,
            "total_screenshots": 0, "check_ids": [16], "screenshot_ids": [], "all_checks_passed": False,
            "failed_checks": [{"check_id": 16, "check_type": "missing_title",
                               "page_path": "membership.html", "status": "failed"}],
        }
        with patch(prefix + "run_validation_workflow", return_value=evidence) as validate, \
                patch(prefix + "get_repair_context", return_value=self.decision), \
                patch(prefix + "open_repair_service", return_value=nullcontext((self.service, self.decision))), \
                patch(prefix + "execute_repair_staging"), \
                patch(prefix + "verify_staged_repair", side_effect=RepairVerificationError(
                    "private exception payload", "unsafe_title_markup", path="membership.html",
                )), \
                patch(prefix + "publish_repair_commit") as publish, \
                patch("core.services.validation_status.finalize_validation") as finalize:
            output = BytesIO()
            stream = TextIOWrapper(output, encoding="utf-8")
            call_command("validate_changes", workspace_id=self.ai_run.workspace_id,
                         run_id=self.ai_run.pk, stdout=stream)
            stream.flush()
            rendered = output.getvalue().decode()
        self.assertIn("AI Run status: needs_human", rendered)
        self.assertIn("Check #16: missing_title", rendered)
        self.assertIn("SECURITY BLOCK", rendered)
        validate.assert_called_once()
        publish.assert_not_called()
        finalize.assert_not_called()
        self.ai_run.refresh_from_db()
        self.assertTrue(self.ai_run.auto_fix_attempted)
        self.assertEqual(self.ai_run.status, "needs_human")
        self.assertEqual(self.ai_run.change_request.status, "needs_human")
        self.assertEqual(self.ai_run.termination_reason, "security_violation")
        audit = self.ai_run.tool_calls.get(tool_name="automatic_repair", status="blocked")
        self.assertEqual(audit.result_summary, "security_violation")
        self.assertEqual(audit.arguments, {
            "stage": "html_scope", "reason_code": "unsafe_title_markup",
            "path": "membership.html", "outcome": "blocked",
        })
        self.assertFalse(AIRun.objects.filter(
            workspace=self.ai_run.workspace, status__in=("pending", "running", "checking"),
        ).exists())
        self.assertFalse(preview_run_allowed(self.ai_run))
        with self.assertRaises(ApprovalError):
            current_approval_evidence(self.ai_run)

    def test_published_command_reports_success_on_windows_code_page(self):
        diff = "-\u20b9999 / month\n+999/-"
        self.ai_run.file_changes.create(
            workspace=self.ai_run.workspace, file_path="membership.html",
            change_type="modified", diff_content=diff,
        )
        for encoding, expected in (("cp1252", r"\u20b9"), ("utf-8", "\u20b9")):
            with self.subTest(encoding=encoding):
                buffer = BytesIO()
                stream = TextIOWrapper(buffer, encoding=encoding)
                with patch("core.management.commands.run_ai.run_ai_change", return_value=(self.ai_run, [])):
                    call_command("run_ai", workspace_id=self.ai_run.workspace_id,
                                 request_id=self.ai_run.change_request_id, editor=self.editor.username,
                                 publish=True, stdout=stream)
                stream.flush()
                output = buffer.getvalue().decode(encoding)
                self.assertIn(expected, output)
                self.assertIn("GitHub publishing: PASS", output)
                self.assertEqual(self.ai_run.file_changes.get().diff_content, diff)
