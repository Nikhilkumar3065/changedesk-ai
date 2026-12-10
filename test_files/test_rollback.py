import base64
from contextlib import nullcontext
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

import requests
from django.contrib.auth import get_user_model
from django.test import Client, SimpleTestCase, TransactionTestCase
from django.urls import reverse

from core.models import Deployment, ToolCallLog, WorkspaceMember
from core.services.deployment_service import MergeError, _live_identity, _record_outcome, _reserve_merge, _save_live_check, verified_approval
from core.services.notification_service import LiveNotificationError, send_live_notification
from core.services.review_service import approve_run, current_approval_evidence, sign_review
from core.services.rollback_service import (
    CONFLICT, ROLLBACK_LIVE, ROLLBACK_PREPARED, ROLLBACK_RECONCILIATION, ROLLBACK_RESERVED,
    _blob_sha, reverse_file, rollback_change, verify_live_rollback,
)
from .test_ready_notification import NotificationFixture


class ExactReversalTests(SimpleTestCase):
    def test_exact_reversal_preserves_crlf_and_later_nonoverlapping_lines(self):
        previous = b"<head>\r\n</head>\r\n<h1>Original</h1>\r\n<footer>old</footer>\r\n"
        deployed = previous.replace(b"Original", b"Approved")
        later = deployed.replace(b"old", b"new")
        self.assertEqual(reverse_file(previous, deployed, deployed), previous)
        self.assertEqual(reverse_file(previous, deployed, later), previous.replace(b"old", b"new"))

    def test_overlap_and_indistinguishable_repeated_hunks_are_rejected(self):
        with self.assertRaisesMessage(MergeError, CONFLICT):
            reverse_file(b"start\nold\nend\n", b"start\nnew\nend\n", b"start\nlater\nend\n")
        deployed = b"left\nnew\nright\nleft\nnew\nright\nfooter\n"
        with self.assertRaisesMessage(MergeError, CONFLICT):
            reverse_file(deployed.replace(b"new", b"old", 1), deployed, deployed.replace(b"footer", b"later"))
        with self.assertRaisesMessage(MergeError, CONFLICT):
            reverse_file(b"start\nrestored\nend\n", b"start\nend\n", b"start\nnew\nend\n")


class GitHubRollbackFixture:
    previous = "b" * 40
    approved = "a" * 40
    deployed = "d" * 40
    base = "f" * 40
    prepared = "1" * 40
    merged = "2" * 40
    repo = "test-owner/test-gym"
    repo_url = "https://api.github.com/repos/" + repo
    live_url = "https://test-owner.github.io/test-gym/"
    page = "membership.html"
    pr_number = 3

    def __init__(self):
        old = (
            b"<!DOCTYPE html>\n<html>\n<head>\n</head>\n<body>\n<h1>Original</h1>\n"
            b"<p>Same</p>\n<footer>Original footer</footer>\n</body>\n</html>\n"
        )
        changed = old.replace(b"Original</h1>", b"Approved</h1>").replace(b"</head>", b"<title>Membership</title>\n</head>")
        current = changed.replace(b"Original footer", b"Later footer")
        self.files = {
            self.previous: {self.page: old, "styles.css": b"body{color:black}"},
            self.approved: {self.page: changed, "styles.css": b"body{color:black}"},
            self.deployed: {self.page: changed, "styles.css": b"body{color:black}"},
            self.base: {self.page: current, "styles.css": b"body{color:red}"},
        }
        self.tree_ids = {sha: str(index + 3) * 40 for index, sha in enumerate(self.files)}
        self.tree_ids[self.deployed] = self.tree_ids[self.approved]
        self.tree_ids[self.prepared] = self.tree_ids[self.merged] = "9" * 40
        self.main = self.base
        self.parents = {self.deployed: [self.previous, self.approved], self.prepared: [self.base],
                        self.merged: [self.base, self.prepared]}
        self.calls = []
        self.branch = None
        self.pr_exists = False
        self.merged_pr = False
        self.merge_timeout = False
        self.branch_failure = False
        self.change_main_after_commit = False
        self.change_main_after_pr = False
        self.race_at_merge = False
        self.forge_tree = False
        self.changed_public_content = False
        self.ref_reads = 0
        self.change_on_ref_read = None

    def get(self, repo_url, token, uri, params=None):
        if uri == "":
            return {"full_name": self.repo, "default_branch": "main", "allow_merge_commit": True}
        if uri == "/git/ref/heads/main":
            self.ref_reads += 1
            if self.ref_reads == self.change_on_ref_read:
                self.main = "8" * 40
            return {"object": {"sha": self.main}}
        if uri.startswith("/compare/"):
            return {"status": "ahead", "merge_base_commit": {"sha": uri.split("/")[-1].split("...")[0]}}
        if uri.startswith("/git/commits/"):
            sha = uri.rsplit("/", 1)[-1]
            return {"sha": sha, "tree": {"sha": self.tree_ids[sha]},
                    "parents": [{"sha": parent} for parent in self.parents.get(sha, [])]}
        if uri.startswith("/git/trees/"):
            tree = uri.rsplit("/", 1)[-1]
            sha = next(commit for commit in self.files if self.tree_ids[commit] == tree)
            return {"sha": tree, "truncated": False, "tree": [
                {"path": path, "mode": "100644", "type": "blob", "sha": _blob_sha(content)}
                for path, content in self.files[sha].items()
            ]}
        if uri.startswith("/git/blobs/"):
            blob = uri.rsplit("/", 1)[-1]
            data = next(content for tree in self.files.values() for content in tree.values() if _blob_sha(content) == blob)
            return {"sha": blob, "content": base64.b64encode(data).decode(), "encoding": "base64", "size": len(data)}
        if uri.startswith("/pulls/"):
            return self.pr(int(uri.rsplit("/", 1)[-1]))
        if uri == "/pages":
            return {"html_url": self.live_url, "public": True, "build_type": "legacy",
                    "source": {"branch": "main", "path": "/"}}
        if uri == "/pages/builds/latest":
            return {"commit": self.merged, "status": "built"}
        if uri.startswith("/contents/"):
            path = uri.removeprefix("/contents/")
            data = self.files[params["ref"]][path]
            return {"path": path, "type": "file", "encoding": "base64", "size": len(data),
                    "content": base64.b64encode(data).decode()}
        raise AssertionError(f"Unexpected mocked GitHub read {uri}")

    def pr(self, number):
        original = number == 2
        head = self.approved if original else self.prepared
        base = self.previous if original else self.base
        merged = original or self.merged_pr
        return {
            "number": number, "html_url": f"https://github.com/{self.repo}/pull/{number}",
            "state": "closed" if merged else "open", "merged": merged, "draft": False, "mergeable": True,
            "merge_commit_sha": self.deployed if original else self.merged if merged else None,
            "head": {"ref": "ai/change-1" if original else self.branch, "sha": head, "repo": {"full_name": self.repo}},
            "base": {"ref": "main", "sha": base, "repo": {"full_name": self.repo}},
        }

    def write(self, method, url, token, body, status):
        self.calls.append((method, url, body))
        if url.endswith("/git/refs"):
            if self.branch_failure:
                raise requests.ConnectionError("mock network failure")
            self.branch = body["ref"].removeprefix("refs/heads/")
            return {"ref": body["ref"], "object": {"sha": body["sha"]}}
        if url.endswith("/graphql"):
            additions = body["variables"]["input"]["fileChanges"]["additions"]
            files = self.files[self.base].copy()
            files.update({item["path"]: base64.b64decode(item["contents"]) for item in additions})
            if self.forge_tree:
                files["styles.css"] = b"Injected unrelated CSS"
            self.files[self.prepared] = self.files[self.merged] = files
            if self.change_main_after_commit:
                self.main = "8" * 40
            return {"data": {"createCommitOnBranch": {"commit": {"oid": self.prepared}}}}
        if url.endswith("/pulls"):
            self.pr_exists = True
            if self.change_main_after_pr:
                self.main = "8" * 40
            return self.pr(self.pr_number)
        if url.endswith("/merge"):
            self.merged_pr = True
            self.main = self.merged
            if self.race_at_merge:
                self.parents[self.merged] = ["8" * 40, self.prepared]
            if self.merge_timeout:
                raise requests.Timeout("mock timeout after remote merge")
            return {"merged": True, "sha": self.merged}
        raise AssertionError(f"Unexpected mocked GitHub write {url}")

    def archive(self, context, sha, destination):
        with ZipFile(destination, "w") as archive:
            for path, content in self.files[sha].items():
                archive.writestr("repository/" + path, content)

    def public_get(self, url, **kwargs):
        path = url.removeprefix(self.live_url)
        content = self.files[self.merged][path]
        if self.changed_public_content:
            content += b"\nDifferent published content"
        response = requests.Response()
        response.status_code = 200
        response.raw = BytesIO(content)
        return response


class RollbackWorkflowTests(NotificationFixture, TransactionTestCase):
    def setUp(self):
        super().setUp()
        self.github = GitHubRollbackFixture()
        self.site.live_url = self.github.live_url
        self.site.save(update_fields=["live_url"])
        self.ai_run.branch_name = "ai/change-1"
        self.ai_run.save(update_fields=["branch_name"])
        self.ai_run.refresh_from_db()
        context, evidence = current_approval_evidence(self.ai_run)
        with patch("core.services.review_service.build_validation_context", return_value=context):
            approve_run(run=self.ai_run, reviewer=self.reviewer,
                        token=sign_review(evidence, self.ai_run, self.reviewer.pk), comment="Approved")
        self.original = _reserve_merge(self.ai_run, self.reviewer, verified_approval(self.ai_run, self.reviewer))
        _record_outcome(self.original, status="deploying", merge_sha=self.github.deployed)
        self.original.refresh_from_db()
        _save_live_check(self.original, self.reviewer, _live_identity(self.original, self.reviewer), {
            "publication_method": "legacy", "publication_source": "/", "publication_status": "built",
            "observed_publication_sha": self.github.deployed, "live_content": "exact_match",
            "checked_files": [{"path": self.page, "expected_sha256": "e" * 64, "observed_sha256": "e" * 64}],
        }, "live", "Verified live.", sha=self.github.deployed)
        self.original.refresh_from_db()
        for target, replacement in (
            ("core.services.rollback_service._github_get", self.github.get),
            ("core.services.rollback_service._write", self.github.write),
            ("core.services.rollback_service._download_archive", self.github.archive),
            ("requests.Session.get", self.github.public_get),
        ):
            # Functions patched on a class need a bound wrapper; replacing
            # module-level functions with a bound fixture method is direct.
            if target == "requests.Session.get":
                mock = patch(target, side_effect=replacement)
            else:
                mock = patch(target, new=replacement)
            mock.start()
            self.addCleanup(mock.stop)
        credential = patch("core.services.rollback_service.github_repository_access",
                           return_value=(self.github.repo_url, "fixture-token"))
        credential.start()
        self.addCleanup(credential.stop)
        outbound = patch("requests.request", side_effect=AssertionError("Unexpected real request"))
        outbound.start()
        self.addCleanup(outbound.stop)

    def execute(self, reviewer=None, confirmed=True):
        return rollback_change(self.original, reviewer or self.reviewer, "Restore original heading", confirmed=confirmed)

    def browser(self, user, *, csrf=False):
        browser = Client(enforce_csrf_checks=csrf)
        browser.force_login(user)
        session = browser.session
        session["active_workspace_id"] = self.workspace.pk
        session.save()
        return browser

    def test_authorized_post_reverses_exact_change_preserves_later_content_and_verifies_live(self):
        client = self.browser(self.reviewer, csrf=True)
        detail = reverse("request_detail", args=[self.change_request.pk])
        form = client.get(detail)
        self.assertContains(form, "Undo Deployment")
        self.assertContains(form, self.github.deployed)
        token = client.cookies["csrftoken"].value
        response = client.post(reverse("rollback_deployment", args=[self.original.pk]), {
            "reason": "Restore original heading", "confirm_rollback": "yes", "csrfmiddlewaretoken": token,
        })
        self.assertRedirects(response, detail, fetch_redirect_response=False)
        rollback = Deployment.objects.get(rollback_of=self.original)
        self.assertEqual(rollback.status, "deploying")
        self.assertEqual(rollback.previous_commit_sha, self.github.base)
        self.assertEqual(rollback.deployed_commit_sha, self.github.merged)
        self.assertEqual(rollback.approved_by_id, self.reviewer.pk)
        self.assertEqual(self.github.files[self.github.merged][self.page],
                         self.github.files[self.github.previous][self.page].replace(b"Original footer", b"Later footer"))
        self.assertEqual(self.github.files[self.github.merged]["styles.css"], b"body{color:red}")
        payload = self.github.calls[1][2]["variables"]["input"]
        self.assertEqual(payload["expectedHeadOid"], self.github.base)
        self.assertEqual([item["path"] for item in payload["fileChanges"]["additions"]], [self.page])
        self.assertEqual(self.github.calls[-1][2]["sha"], self.github.prepared)
        reserved = self.ai_run.tool_calls.get(tool_name=ROLLBACK_RESERVED)
        self.assertEqual(reserved.arguments["reason"], "Restore original heading")
        self.assertEqual(reserved.arguments["rollback_of"], self.original.pk)
        prepared = self.ai_run.tool_calls.get(tool_name=ROLLBACK_PREPARED)
        self.assertIn("missing_title", [item["check"] for item in prepared.arguments["findings"]])
        pending = client.get(detail)
        self.assertContains(pending, "Live verification pending.")
        self.assertContains(pending, "Rollback HTML check findings")
        self.assertNotContains(pending, 'name="confirm_rollback"')
        self.change_request.refresh_from_db()
        self.assertEqual(self.change_request.status, "live")

        response = client.post(reverse("verify_deployment", args=[rollback.pk]), {"csrfmiddlewaretoken": token})
        self.assertRedirects(response, detail, fetch_redirect_response=False)
        rollback.refresh_from_db()
        self.original.refresh_from_db()
        self.change_request.refresh_from_db()
        self.assertEqual(self.change_request.status, "rolled_back")
        self.assertEqual(rollback.status, "live")
        self.assertIsNotNone(rollback.deployed_at)
        self.assertEqual(self.original.status, "live")
        self.assertEqual(self.original.deployed_commit_sha, self.github.deployed)
        self.assertEqual(self.original.previous_commit_sha, self.github.previous)
        self.assertEqual(self.ai_run.tool_calls.get(tool_name=ROLLBACK_LIVE).status, "success")
        self.assertContains(client.get(detail), "Rollback verified live")
        with self.assertRaises(LiveNotificationError):
            send_live_notification(self.workspace.pk, rollback.pk)
        self.smtp_factory.assert_not_called()

    def test_get_without_csrf_and_missing_confirmation_cannot_initiate_rollback(self):
        client = self.browser(self.reviewer, csrf=True)
        url = reverse("rollback_deployment", args=[self.original.pk])
        self.assertEqual(client.get(url).status_code, 405)
        self.assertEqual(client.post(url, {"reason": "undo", "confirm_rollback": "yes"}).status_code, 403)
        with self.assertRaisesMessage(MergeError, "confirm the rollback"):
            self.execute(confirmed=False)
        self.assertFalse(self.github.calls)

    def test_editor_and_admin_cannot_initiate_or_see_rollback_action(self):
        administrator = get_user_model().objects.create_user(username="rollback-admin-fixture")
        WorkspaceMember.objects.create(workspace=self.workspace, user=administrator, role="admin")
        url = reverse("rollback_deployment", args=[self.original.pk])
        for user in (self.editor, administrator):
            with self.subTest(user=user.username):
                client = self.browser(user)
                self.assertEqual(client.post(url, {"reason": "undo", "confirm_rollback": "yes"}).status_code, 403)
                self.assertNotContains(client.get(reverse("request_detail", args=[self.change_request.pk])), 'name="confirm_rollback"')
        self.assertFalse(self.github.calls)

    def test_cross_workspace_deployment_is_hidden(self):
        WorkspaceMember.objects.create(workspace=self.other_workspace, user=self.reviewer, role="reviewer")
        client = self.browser(self.reviewer)
        session = client.session
        session["active_workspace_id"] = self.other_workspace.pk
        session.save()
        self.assertEqual(client.post(reverse("rollback_deployment", args=[self.original.pk]), {
            "reason": "undo", "confirm_rollback": "yes",
        }).status_code, 404)
        self.assertFalse(self.github.calls)

    def test_unverified_or_inconsistent_original_deployment_cannot_rollback(self):
        self.original.status = "deploying"
        self.original.save(update_fields=["status"])
        with self.assertRaises(MergeError):
            self.execute()
        self.original.status = "live"
        self.original.save(update_fields=["status"])
        ToolCallLog.objects.filter(ai_run=self.ai_run, tool_name="reviewer_merge_result").update(status="failed")
        with self.assertRaisesMessage(MergeError, "approval evidence could not be verified"):
            self.execute()
        self.assertFalse(self.github.calls)

    def test_overlap_is_blocked_and_shown_in_request_history(self):
        self.github.files[self.github.base][self.page] = self.github.files[self.github.base][self.page].replace(
            b"Approved</h1>", b"Conflicting heading</h1>",
        )
        with self.assertRaisesMessage(MergeError, CONFLICT):
            self.execute()
        self.assertFalse(self.github.calls)
        self.assertFalse(Deployment.objects.filter(rollback_of=self.original).exists())
        self.assertContains(self.browser(self.reviewer).get(reverse("request_detail", args=[self.change_request.pk])), CONFLICT)

    def test_unrelated_prepared_tree_change_cannot_open_or_merge_pull_request(self):
        self.github.forge_tree = True
        with self.assertRaisesMessage(MergeError, ROLLBACK_RECONCILIATION):
            self.execute()
        self.assertFalse(self.github.pr_exists)
        self.assertFalse(self.github.merged_pr)
        self.assertEqual(Deployment.objects.get(rollback_of=self.original).status, "pending")

    def test_unexpected_head_movement_before_any_write_is_blocked(self):
        # Reads during initial planning, historical verification, then after reservation.
        self.github.change_on_ref_read = 3
        with self.assertRaisesMessage(MergeError, "No GitHub write was submitted"):
            self.execute()
        self.assertFalse(self.github.calls)
        self.assertEqual(Deployment.objects.get(rollback_of=self.original).status, "failed")

    def test_main_change_after_isolated_commit_blocks_pr_and_merge(self):
        self.github.change_main_after_commit = True
        with self.assertRaisesMessage(MergeError, "No rollback merge was submitted"):
            self.execute()
        self.assertFalse(self.github.pr_exists)
        self.assertFalse(self.github.merged_pr)

    def test_main_change_after_pr_creation_never_submits_merge(self):
        self.github.change_main_after_pr = True
        with self.assertRaisesMessage(MergeError, "No rollback merge was submitted"):
            self.execute()
        self.assertTrue(self.github.pr_exists)
        self.assertFalse(self.github.merged_pr)
        self.assertEqual(Deployment.objects.get(rollback_of=self.original).status, "pending")

    def test_merge_against_unexpected_parent_requires_reconciliation(self):
        self.github.race_at_merge = True
        with self.assertRaisesMessage(MergeError, ROLLBACK_RECONCILIATION):
            self.execute()
        self.assertTrue(self.github.merged_pr)
        operation = Deployment.objects.get(rollback_of=self.original)
        self.assertEqual(operation.status, "pending")
        self.assertFalse(operation.deployed_commit_sha)

    def test_later_site_deployment_does_not_preclude_reversing_earlier_change(self):
        Deployment.objects.create(
            workspace=self.workspace, site=self.site, change_request=self.change_request, ai_run=self.ai_run,
            approved_by=self.reviewer, status="live", deployed_commit_sha=self.github.base,
        )
        rollback = self.execute()
        self.assertEqual(rollback.rollback_of_id, self.original.pk)
        self.assertEqual(self.github.files[self.github.merged]["styles.css"], b"body{color:red}")

    def test_active_deployment_and_duplicate_verified_rollback_are_blocked(self):
        operation = Deployment.objects.create(
            workspace=self.workspace, site=self.site, change_request=self.change_request, ai_run=self.ai_run,
            approved_by=self.reviewer, status="pending",
        )
        with self.assertRaisesMessage(MergeError, "unresolved deployment or rollback"):
            self.execute()
        self.assertFalse(self.github.calls)
        operation.status = "failed"
        operation.save(update_fields=["status"])
        rollback = self.execute()
        with self.assertRaisesMessage(MergeError, "unresolved deployment or rollback"):
            self.execute()
        rollback.refresh_from_db()
        verify_live_rollback(rollback, self.reviewer)
        with self.assertRaisesMessage(MergeError, "has already been rolled back"):
            self.execute()

    def test_write_failure_and_uncertain_merge_hold_reservation(self):
        self.github.branch_failure = True
        with self.assertRaisesMessage(MergeError, ROLLBACK_RECONCILIATION):
            self.execute()
        operation = Deployment.objects.get(rollback_of=self.original)
        self.assertEqual(operation.status, "pending")
        count = len(self.github.calls)
        with self.assertRaisesMessage(MergeError, "unresolved deployment or rollback"):
            self.execute()
        self.assertEqual(len(self.github.calls), count)
        self.assertContains(
            self.browser(self.reviewer).get(reverse("request_detail", args=[self.change_request.pk])),
            ROLLBACK_RECONCILIATION,
        )

    def test_timeout_after_remote_merge_is_not_repeated(self):
        self.github.merge_timeout = True
        with self.assertRaisesMessage(MergeError, ROLLBACK_RECONCILIATION):
            self.execute()
        self.assertTrue(self.github.merged_pr)
        self.assertEqual(Deployment.objects.get(rollback_of=self.original).status, "pending")
        count = len(self.github.calls)
        with self.assertRaisesMessage(MergeError, "unresolved deployment or rollback"):
            self.execute()
        self.assertEqual(len(self.github.calls), count)

    def test_failed_public_content_verification_does_not_claim_rollback_live(self):
        rollback = self.execute()
        rollback.refresh_from_db()
        self.github.changed_public_content = True
        message = verify_live_rollback(rollback, self.reviewer)
        self.assertIn("differs", message)
        rollback.refresh_from_db()
        self.change_request.refresh_from_db()
        self.assertEqual(rollback.status, "deploying")
        self.assertIsNone(rollback.deployed_at)
        self.assertEqual(self.change_request.status, "live")
