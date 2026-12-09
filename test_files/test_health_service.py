from contextlib import ExitStack
from datetime import timedelta
from io import BytesIO, StringIO
from pathlib import Path
from unittest.mock import MagicMock, Mock, patch
from zipfile import ZipFile

from django.contrib.auth import get_user_model
from django.contrib.admin.models import LogEntry
from django.core.management import call_command
from django.db import transaction
from django.test import Client, TestCase, TransactionTestCase
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AIRun, ChangePlan, ChangeRequest, ClientSite, GitHubCredential, HealthIssue, HealthScan, Workspace, WorkspaceMember,
)
from core.services import health_service
from core.services.health_service import (
    MAX_IMAGE_SIZE_BYTES, HealthScanError, claim_health_scan, execute_health_scan, reserve_health_scan,
)
from core.services.health_draft_service import HealthDraftError, decide_health_draft, generate_health_drafts
from core.services.validation_service import check_html_page
from core.services.workflow_service import process_health_scan, schedule_health_scans


class HealthScanTests(TransactionTestCase):
    owner = "Nikhilkumar3065"
    repository = "careplus-clinic"
    commit = "a" * 40

    def setUp(self):
        self.workspace = Workspace.objects.create(name="Health scan test", slug="health-scan-test")
        self.other = Workspace.objects.create(name="Other workspace", slug="other-health-workspace")
        user = get_user_model().objects.create_user(username="health_scan_test")
        self.site = ClientSite.objects.create(
            workspace=self.workspace, created_by=user, site_name="CarePlus",
            site_slug="careplus", github_owner=self.owner, github_repo=self.repository,
            github_branch="main", live_url="https://example.test/careplus/",
        )
        self.credential = GitHubCredential.objects.create(
            workspace=self.workspace, github_owner=self.owner, connection_status="connected",
            encrypted_token="fixture-encrypted",
        )
        stack = self.enterContext(ExitStack())
        for module in ("validation_context", "preview_service"):
            stack.enter_context(patch(f"core.services.{module}.decrypt_credential", return_value="fixture-token"))
        self.get = stack.enter_context(patch("requests.get", side_effect=self.github_get))
        for operation in ("post", "put", "patch", "delete", "request"):
            writer = stack.enter_context(patch(f"requests.{operation}", side_effect=AssertionError("GitHub write attempted")))
            self.addCleanup(writer.assert_not_called)
        self.repository_url = f"https://api.github.com/repos/{self.owner}/{self.repository}"
        self.archive_url = f"https://codeload.github.com/demo/legacy.zip/{self.commit}"
        self.repository_info = {"full_name": f"{self.owner}/{self.repository}", "default_branch": "main"}
        self.ref = {"ref": "refs/heads/main", "object": {"type": "commit", "sha": self.commit}}
        self.files = {
            "repo/index.html": '<title>Home</title><a href="about.htm">About</a>',
            "repo/about.htm": '<title>About</title><a href="missing.html">Missing link</a>',
            "repo/assets/style.css": "body {}",
        }
        self.snapshots_seen = []

    def reserve(self, **kwargs):
        return reserve_health_scan(self.workspace.pk, self.site.pk, **kwargs)

    def github_get(self, url, **kwargs):
        self.assertTrue(transaction.get_autocommit())
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.status_code = 200
        if url == self.archive_url:
            self.assertNotIn("Authorization", kwargs.get("headers", {}))
            buffer = BytesIO()
            with ZipFile(buffer, "w") as archive:
                for name, content in self.files.items():
                    archive.writestr(name, content)
            response.iter_content.return_value = [buffer.getvalue()]
            return response
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer fixture-token")
        if url == self.repository_url:
            response.json.return_value = self.repository_info
        elif url == self.repository_url + "/git/ref/heads/main":
            response.json.return_value = self.ref
        elif url == self.repository_url + "/zipball/" + self.commit:
            response.status_code = 302
            response.headers = {"Location": self.archive_url}
        else:
            self.fail(f"Unexpected network request: {url}")
        return response

    def test_reserves_manual_and_scheduled_without_network(self):
        first = self.reserve()
        self.assertEqual((first.workspace_id, first.site_id, first.status, first.trigger_type),
                         (self.workspace.pk, self.site.pk, "pending", "manual"))
        HealthScan.objects.filter(pk=first.pk).update(status="completed")
        self.assertEqual(self.reserve(trigger_type="scheduled").trigger_type, "scheduled")
        self.get.assert_not_called()

    def test_rejects_cross_workspace_or_inactive_sites(self):
        with self.assertRaises(HealthScanError):
            reserve_health_scan(self.other.pk, self.site.pk)
        ClientSite.objects.filter(pk=self.site.pk).update(is_active=False)
        with self.assertRaises(HealthScanError):
            self.reserve()
        self.assertFalse(HealthScan.objects.exists())
        self.get.assert_not_called()

    def test_rejects_other_workspace_credentials(self):
        GitHubCredential.objects.filter(pk=self.credential.pk).update(workspace=self.other)
        with self.assertRaises(HealthScanError):
            self.reserve()
        self.get.assert_not_called()

    def test_cannot_reserve_or_claim_duplicate(self):
        scan = self.reserve()
        with self.assertRaisesMessage(HealthScanError, "already pending or running"):
            self.reserve()
        self.assertFalse(claim_health_scan(self.other.pk, scan.pk))
        self.assertTrue(claim_health_scan(self.workspace.pk, scan.pk))
        self.assertFalse(claim_health_scan(self.workspace.pk, scan.pk))
        with self.assertRaisesMessage(HealthScanError, "already pending or running"):
            self.reserve()
        with self.assertRaisesMessage(HealthScanError, "No pending"):
            execute_health_scan(self.workspace.pk, scan.pk)
        self.get.assert_not_called()

    def test_configured_repository_and_branch_are_enforced_at_reservation(self):
        for field, value in (("github_repo", "unregistered"), ("github_branch", "dev")):
            with self.subTest(field=field):
                old = getattr(self.site, field)
                ClientSite.objects.filter(pk=self.site.pk).update(**{field: value})
                with self.assertRaises(HealthScanError):
                    self.reserve()
                ClientSite.objects.filter(pk=self.site.pk).update(**{field: old})
        self.get.assert_not_called()

    def test_remote_default_branch_mismatch_and_invalid_ref_fail_without_archive(self):
        self.repository_info["default_branch"] = "dev"
        scan = self.reserve()
        with self.assertLogs("core.services.health_service", level="WARNING"):
            with self.assertRaises(HealthScanError):
                execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertEqual(scan.status, "failed")
        self.assertEqual(self.get.call_count, 1)
        self.repository_info["default_branch"] = "main"
        self.ref["object"]["sha"] = "invalid"
        scan = self.reserve()
        with self.assertLogs("core.services.health_service", level="WARNING"):
            with self.assertRaises(HealthScanError):
                execute_health_scan(self.workspace.pk, scan.pk)
        self.assertEqual(self.get.call_count, 3)

    def test_execution_rechecks_site_after_reservation(self):
        scan = self.reserve()
        ClientSite.objects.filter(pk=self.site.pk).update(is_active=False)
        with self.assertLogs("core.services.health_service", level="WARNING"):
            with self.assertRaises(HealthScanError):
                execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertEqual(scan.status, "failed")
        self.get.assert_not_called()

    def test_archive_traversal_is_rejected_and_snapshot_is_cleaned(self):
        from core.services.preview_service import _extract_archive

        self.files["repo/../escape.html"] = "<title>unsafe path</title>"
        scan = self.reserve()

        def observe(archive, snapshot):
            self.snapshots_seen.append(archive.parent)
            return _extract_archive(archive, snapshot)

        with patch("core.services.health_service._extract_archive", side_effect=observe):
            with self.assertLogs("core.services.health_service", level="WARNING"):
                with self.assertRaises(HealthScanError):
                    execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertEqual(scan.status, "failed")
        self.assertFalse(self.snapshots_seen[0].exists())
        self.assertFalse(scan.issues.exists())

    def test_uses_one_pinned_archive_checks_pages_and_persists_mapped_results(self):
        previous = self.reserve()
        HealthScan.objects.filter(pk=previous.pk).update(status="completed", pages_checked=7, issues_found=1)
        previous_issue = HealthIssue.objects.create(
            workspace=self.workspace, site=self.site, health_scan=previous, page_path="old.html",
            issue_type="missing_title", description="Existing evidence",
        )
        scan = self.reserve()
        def observe(snapshot, page, live_url, **kwargs):
            self.snapshots_seen.append(Path(snapshot).parent)
            return check_html_page(snapshot, page, live_url, **kwargs)

        with patch("core.services.health_service.check_html_page", side_effect=observe):
            result, checks = execute_health_scan(self.workspace.pk, scan.pk)
        self.assertEqual((result.status, result.pages_checked, result.issues_found), ("completed", 2, 1))
        self.assertIsNotNone(result.completed_at)
        issue = result.issues.get()
        self.assertEqual((issue.workspace_id, issue.site_id, issue.health_scan_id),
                         (self.workspace.pk, self.site.pk, scan.pk))
        self.assertEqual((issue.page_path, issue.issue_type, issue.severity, issue.status),
                         ("about.htm", "broken_link", "medium", "draft_created"))
        self.assertEqual(issue.description, "Broken internal link 'missing.html': Target file does not exist.")
        self.assertIn("existing page or anchor", issue.suggested_fix)
        self.assertEqual(checks["index.html"]["broken_link"]["status"], "passed")
        self.assertTrue(self.snapshots_seen)
        self.assertTrue(all(not path.exists() for path in self.snapshots_seen))
        self.assertEqual([call.args[0] for call in self.get.call_args_list], [
            self.repository_url, self.repository_url + "/git/ref/heads/main",
            self.repository_url + "/zipball/" + self.commit, self.archive_url,
        ])
        previous.refresh_from_db()
        self.assertEqual((previous.status, previous.pages_checked, previous.issues_found), ("completed", 7, 1))
        self.assertTrue(HealthIssue.objects.filter(pk=previous_issue.pk).exists())

    def test_nested_links_and_valid_anchors_pass_with_unverified_external_link_reported(self):
        self.files = {
            "repo/index.html": '<title>Home</title><a id="contact"></a><a href="pages/info.html">Info</a>',
            "repo/pages/info.html": (
                '<title>Info</title>'
                '<a href="../index.html#contact">Contact</a>'
                '<a href="https://outside.example.test/not-fetched">External</a>'
                '<a href="https://example.com/rate-limited?token=private-marker">Rate limited</a>'
            ),
        }
        import ipaddress

        with patch("core.services.external_links._resolve", return_value=[ipaddress.ip_address("93.184.216.34")]), patch(
            "core.services.external_links._request", return_value=(429, None),
        ):
            result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)
        self.assertEqual((result.pages_checked, result.issues_found), (2, 0))
        self.assertFalse(result.issues.exists())
        links = checks["pages/info.html"]["broken_link"]
        self.assertEqual(links["status"], "warning")
        self.assertEqual(links["details"]["unverified_links"][0]["status"], "blocked")
        result.refresh_from_db()
        self.assertEqual({item["status"] for item in result.external_link_warnings}, {"blocked", "unverified"})
        self.assertFalse(ChangeRequest.objects.filter(workspace=self.workspace).exists())
        user = self.site.created_by
        WorkspaceMember.objects.create(workspace=self.workspace, user=user, role="reviewer")
        self.client.force_login(user)
        response = self.client.get(reverse("site_health_history", args=[self.site.pk, result.pk]))
        self.assertContains(response, "External links requiring inspection")
        self.assertContains(response, "Unsafe external destination")
        self.assertContains(response, "External availability unverified (HTTP 429)")
        self.assertNotContains(response, "private-marker")
        self.assertEqual(self.get.call_count, 4)

    def test_external_broken_links_create_health_drafts_and_share_scan_cache(self):
        import ipaddress

        broken = '<a href="https://public.example.com/gone?token=private-marker">External</a>'
        self.files = {
            "repo/index.html": f"<title>Home</title>{broken}{broken}",
            "repo/about.html": f"<title>About</title>{broken}",
        }
        with patch("core.services.external_links._resolve", return_value=[ipaddress.ip_address("93.184.216.34")]), patch(
            "core.services.external_links._request", side_effect=[(404, None), (404, None)],
        ) as outbound:
            scan = self.reserve(trigger_type="scheduled")
            result, checks = execute_health_scan(self.workspace.pk, scan.pk)
        self.assertEqual(result.issues_found, 2)
        self.assertEqual(outbound.call_count, 2)
        self.assertEqual(checks["index.html"]["broken_link"]["details"]["broken_link_count"], 2)
        for issue in result.issues.select_related("draft_request"):
            self.assertEqual(issue.issue_type, "broken_link")
            self.assertIn("Broken external link 'https://public.example.com/gone'", issue.description)
            self.assertNotIn("private-marker", issue.draft_request.description)

    def test_missing_anchor_and_invalid_relative_path_keep_validator_reasons(self):
        self.files = {
            "repo/index.html": '<title>Home</title>',
            "repo/pages/info.html": (
                '<title>Info</title>'
                '<a href="../index.html#missing">Missing section</a>'
                r'<a href="bad\\path.html">Invalid path</a>'
            ),
        }
        result, _ = execute_health_scan(self.workspace.pk, self.reserve().pk)
        descriptions = list(result.issues.values_list("description", flat=True))
        self.assertEqual(result.issues_found, 2)
        self.assertTrue(any("Anchor not found: #missing" in value and "index.html" in value for value in descriptions))
        self.assertTrue(any("Unsafe relative path" in value for value in descriptions))

    def test_duplicate_links_on_one_page_collapse_but_other_pages_are_independent(self):
        link = '<a href="missing.html">Missing</a>'
        self.files = {
            "repo/index.html": f"<title>Home</title>{link}\n{link}",
            "repo/about.htm": f"<title>About</title>{link}",
        }
        result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)
        self.assertEqual(checks["index.html"]["broken_link"]["details"]["broken_link_count"], 2)
        self.assertEqual(result.issues_found, result.issues.count())
        self.assertEqual(list(result.issues.order_by("page_path").values_list("page_path", flat=True)),
                         ["about.htm", "index.html"])

    def test_all_four_issue_types_persist_together(self):
        self.files["repo/pages/team.html"] = '<img src="../assets/team.jpg">'
        self.files["repo/assets/team.jpg"] = b"x" * (MAX_IMAGE_SIZE_BYTES + 1)
        scan = self.reserve()

        result, checks = execute_health_scan(self.workspace.pk, scan.pk)

        self.assertEqual((result.status, result.pages_checked, result.issues_found), ("completed", 3, 4))
        self.assertCountEqual(result.issues.values_list("issue_type", flat=True),
                              ["broken_link", "missing_alt", "missing_title", "large_image"])
        self.assertEqual(result.issues.count(), result.issues_found)
        for issue in result.issues.all():
            self.assertEqual((issue.workspace_id, issue.site_id, issue.health_scan_id),
                             (self.workspace.pk, self.site.pk, scan.pk))
            draft = issue.draft_request
            self.assertEqual((draft.workspace_id, draft.site_id, draft.source, draft.status, issue.status),
                             (self.workspace.pk, self.site.pk, "health_scan", "draft", "draft_created"))
            self.assertIsNone(draft.created_by_id)
            self.assertEqual((draft.target_page, draft.requester_email), (issue.page_path, self.site.client_email))
            self.assertIn(issue.description, draft.description)
            self.assertIn(issue.suggested_fix, draft.description)
        self.assertCountEqual(ChangeRequest.objects.values_list("title", flat=True), [
            "Fix broken internal link in about.htm",
            "Add missing image alt attribute in pages/team.html",
            "Correct missing page title in pages/team.html",
            "Optimize oversized image referenced by pages/team.html",
        ])
        issue = result.issues.get(issue_type="missing_alt")
        self.assertEqual((issue.page_path, issue.severity, issue.status), ("pages/team.html", "medium", "draft_created"))
        self.assertEqual(issue.description, "Image '../assets/team.jpg' is missing an alt attribute.")
        self.assertIn("descriptive alt text", issue.suggested_fix)
        self.assertIn('alt=""', issue.suggested_fix)
        self.assertEqual(checks["pages/team.html"]["missing_image"]["status"], "passed")
        title_issue = result.issues.get(issue_type="missing_title")
        self.assertEqual((title_issue.page_path, title_issue.severity, title_issue.status),
                         ("pages/team.html", "medium", "draft_created"))
        self.assertEqual(title_issue.description, "Missing HTML title element.")
        self.assertIn("exactly one non-empty <title>", title_issue.suggested_fix)
        large_image = result.issues.get(issue_type="large_image")
        self.assertEqual((large_image.page_path, large_image.severity, large_image.status),
                         ("pages/team.html", "medium", "draft_created"))
        self.assertEqual(
            large_image.description,
            "Image 'assets/team.jpg' is 2097153 bytes, exceeding the 2097152-byte limit.",
        )
        self.assertIn("preserving visual quality", large_image.suggested_fix)
        self.assertIn("2 MiB (2,097,152 bytes)", large_image.draft_request.description)

    def test_below_and_at_image_size_limit_pass(self):
        self.assertEqual(MAX_IMAGE_SIZE_BYTES, 2097152)
        self.files = {
            "repo/index.html": '<title>Home</title><img src="below.jpg" alt=""><img src="at.jpg" alt="">',
            "repo/below.jpg": b"x" * (MAX_IMAGE_SIZE_BYTES - 1),
            "repo/at.jpg": b"x" * MAX_IMAGE_SIZE_BYTES,
        }

        result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual((result.pages_checked, result.issues_found), (1, 0))
        self.assertFalse(result.issues.exists())
        self.assertEqual(checks["index.html"]["large_image"]["status"], "passed")

    def test_large_images_are_deduplicated_by_resolved_target_per_page(self):
        self.files = {
            "repo/index.html": (
                '<title>Home</title><img src="team.jpg" alt="">'
                '<img src="team.jpg" alt=""><img src="./team.jpg?v=2" alt="">'
                '<img src="office.png" alt="">'
            ),
            "repo/pages/about.html": '<title>About</title><img src="../team.jpg" alt="">',
            "repo/team.jpg": b"x" * (MAX_IMAGE_SIZE_BYTES + 1),
            "repo/office.png": b"x" * (MAX_IMAGE_SIZE_BYTES + 2),
        }

        result, _ = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual((result.pages_checked, result.issues_found), (2, 3))
        self.assertEqual(result.issues.count(), 3)
        self.assertCountEqual(result.issues.values_list("page_path", "issue_type", "description"), [
            ("index.html", "large_image", "Image 'team.jpg' is 2097153 bytes, exceeding the 2097152-byte limit."),
            ("index.html", "large_image", "Image 'office.png' is 2097154 bytes, exceeding the 2097152-byte limit."),
            ("pages/about.html", "large_image", "Image 'team.jpg' is 2097153 bytes, exceeding the 2097152-byte limit."),
        ])

    def test_size_check_skips_missing_external_unsafe_and_non_file_targets(self):
        self.files = {
            "repo/index.html": (
                '<title>Home</title><img src="missing.jpg" alt="">'
                '<img src="https://outside.example.test/photo.jpg" alt="">'
                '<img src="%2e%2e/photo.jpg" alt=""><img src="folder.jpg" alt="">'
            ),
            "repo/folder.jpg/photo.jpg": b"x" * (MAX_IMAGE_SIZE_BYTES + 1),
        }

        result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual(self.get.call_count, 4)
        self.assertEqual(result.issues_found, 0)
        self.assertFalse(result.issues.exists())
        self.assertEqual(checks["index.html"]["large_image"]["status"], "passed")
        details = checks["index.html"]["missing_image"]["details"]
        self.assertCountEqual([image["reason"] for image in details["missing_images"]], [
            "Image file does not exist", "Unsafe image path", "Image file does not exist",
        ])
        self.assertEqual(details["skipped_image_count"], 1)

    def test_default_html_validation_keeps_the_same_four_checks(self):
        self.files = {
            "repo/index.html": '<title>Home</title><img src="large.jpg" alt="Team">',
            "repo/large.jpg": b"x" * (MAX_IMAGE_SIZE_BYTES + 1),
        }
        default_results = {}

        def observe(snapshot, page, live_url, **kwargs):
            default_results.update(check_html_page(snapshot, page, live_url))
            return check_html_page(snapshot, page, live_url, **kwargs)

        with patch("core.services.health_service.check_html_page", side_effect=observe):
            result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual(result.issues.get().issue_type, "large_image")
        self.assertEqual(set(default_results), {"broken_link", "missing_alt", "missing_image", "missing_title"})
        self.assertTrue(all(check["status"] == "passed" for check in default_results.values()))
        self.assertEqual(default_results, {
            kind: checks["index.html"][kind] for kind in default_results
        })

    def test_descriptive_and_empty_alt_do_not_produce_issues(self):
        self.files = {
            "repo/index.html": '<title>Home</title><img src="team.jpg" alt="Clinic team"><img src="border.png" alt="">',
        }

        result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual(result.issues_found, 0)
        self.assertFalse(result.issues.exists())
        self.assertEqual(checks["index.html"]["missing_alt"]["status"], "passed")
        self.assertEqual(checks["index.html"]["missing_alt"]["details"]["empty_alt_count"], 1)
        self.assertEqual(checks["index.html"]["missing_image"]["status"], "failed")

    def test_missing_alt_duplicates_collapse_per_page_and_external_images_are_not_fetched(self):
        local = '<img src="team.jpg">'
        external = '<img src="https://outside.example.test/banner.png">'
        self.files = {
            "repo/index.html": f"<title>Home</title>{local}\n{local}\n{external}\n<img>",
            "repo/about.htm": f"<title>About</title>{local}",
        }

        result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual(checks["index.html"]["missing_alt"]["details"]["missing_alt_count"], 4)
        self.assertEqual(checks["index.html"]["missing_image"]["details"]["skipped_image_count"], 1)
        self.assertEqual(self.get.call_count, 4)
        self.assertEqual(result.issues_found, 4)
        self.assertCountEqual(result.issues.values_list("page_path", "issue_type", "description"), [
            ("about.htm", "missing_alt", "Image 'team.jpg' is missing an alt attribute."),
            ("index.html", "missing_alt", "Image 'team.jpg' is missing an alt attribute."),
            ("index.html", "missing_alt", "Image 'https://outside.example.test/banner.png' is missing an alt attribute."),
            ("index.html", "missing_alt", "Image without a src on line 4 is missing an alt attribute."),
        ])

    def test_title_validation_reasons_are_grouped_by_page(self):
        self.files = {
            "repo/missing.html": "<p>Welcome</p>",
            "repo/empty.html": "<title></title>",
            "repo/whitespace.html": "<title> \n </title>",
            "repo/multiple.html": "<title>Home</title>\n<title></title>",
            "repo/unclosed.html": "<title>Home",
            "repo/valid.html": "<title>Home</title>",
        }

        result, checks = execute_health_scan(self.workspace.pk, self.reserve().pk)

        self.assertEqual((result.pages_checked, result.issues_found), (6, 5))
        self.assertEqual(checks["valid.html"]["missing_title"]["status"], "passed")
        self.assertCountEqual(result.issues.values_list("page_path", "issue_type", "description"), [
            ("missing.html", "missing_title", "Missing HTML title element."),
            ("empty.html", "missing_title", "Empty HTML title on line 1."),
            ("whitespace.html", "missing_title", "Empty HTML title on line 1."),
            ("multiple.html", "missing_title", "Multiple HTML title elements (2 found). Empty HTML title on line 2."),
            ("unclosed.html", "missing_title", "Unclosed HTML title element on line 1."),
        ])

    def test_completion_failure_rolls_back_all_four_issue_types(self):
        self.files["repo/index.html"] += '<img src="team.jpg">'
        self.files["repo/team.jpg"] = b"x" * (MAX_IMAGE_SIZE_BYTES + 1)
        self.files["repo/pages/untitled.html"] = "<p>Welcome</p>"
        scan = self.reserve()
        inserted_types = []

        def fail_completion(*args, **kwargs):
            inserted_types.extend(scan.issues.values_list("issue_type", flat=True))
            raise RuntimeError("fixture completion failure")

        with patch.object(HealthScan, "save", side_effect=fail_completion):
            with self.assertLogs("core.services.health_service", level="WARNING"):
                with self.assertRaises(HealthScanError):
                    execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertCountEqual(inserted_types, ["broken_link", "missing_alt", "missing_title", "large_image"])
        self.assertEqual((scan.status, scan.pages_checked, scan.issues_found), ("failed", 0, 0))
        self.assertFalse(scan.issues.exists())

    def test_draft_generation_failure_rolls_back_scan_findings_and_requests(self):
        scan = self.reserve()

        def fail_generation(*args):
            self.assertEqual(len(generate_health_drafts(*args)), 1)
            raise RuntimeError("fixture draft generation failure")

        with patch("core.services.health_service.generate_health_drafts", side_effect=fail_generation):
            with self.assertLogs("core.services.health_service", level="WARNING"):
                with self.assertRaises(HealthScanError):
                    execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertEqual((scan.status, scan.issues_found), ("failed", 0))
        self.assertFalse(scan.issues.exists())
        self.assertFalse(ChangeRequest.objects.exists())

    def test_failed_check_cleans_snapshot_and_logs_safely(self):
        scan = self.reserve()

        def fail(snapshot, page, live_url, **kwargs):
            self.snapshots_seen.append(Path(snapshot).parent)
            raise OSError("private response detail")

        with patch("core.services.health_service.check_html_page", side_effect=fail):
            with self.assertLogs("core.services.health_service", level="WARNING") as logged:
                with self.assertRaisesMessage(HealthScanError, "could not be completed"):
                    execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertEqual((scan.status, scan.pages_checked, scan.issues_found), ("failed", 0, 0))
        self.assertIsNotNone(scan.completed_at)
        self.assertFalse(scan.issues.exists())
        self.assertFalse(self.snapshots_seen[0].exists())
        self.assertNotIn("private response detail", str(logged.output))
        self.assertIn("OSError", str(logged.output))

    def test_inconsistent_finding_prevents_all_issue_writes(self):
        scan = self.reserve()
        findings = [
            {"page_path": "about.htm", "issue_type": "missing_title", "description": "Valid"},
            {"page_path": "about.htm", "issue_type": "missing_image", "description": "Unsupported"},
        ]
        with self.assertLogs("core.services.health_service", level="WARNING"):
            with self.assertRaises(HealthScanError):
                execute_health_scan(self.workspace.pk, scan.pk, map_findings=lambda checks: findings)
        scan.refresh_from_db()
        self.assertEqual(scan.status, "failed")
        self.assertFalse(scan.issues.exists())

    def test_no_html_and_cross_workspace_scan_are_not_completed(self):
        scan = self.reserve()
        with self.assertRaisesMessage(HealthScanError, "No pending"):
            execute_health_scan(self.other.pk, scan.pk)
        self.get.assert_not_called()
        self.files = {"repo/assets/style.css": "body {}"}
        with self.assertLogs("core.services.health_service", level="WARNING"):
            with self.assertRaises(HealthScanError):
                execute_health_scan(self.workspace.pk, scan.pk)
        scan.refresh_from_db()
        self.assertEqual(scan.status, "failed")

    def test_weekly_boundary_for_completed_manual_scan_and_failed_attempt(self):
        now = timezone.now()
        scan = self.reserve()
        scans = HealthScan.objects.filter(pk=scan.pk)
        with patch("django.utils.timezone.now", return_value=now):
            for status in ("completed", "failed"):
                with self.subTest(status=status):
                    scans.update(status=status, completed_at=now - timedelta(days=7) + timedelta(seconds=1))
                    schedule_health_scans()
                    self.assertFalse(HealthScan.objects.filter(status="pending").exists())
                    with self.assertRaisesMessage(HealthScanError, "not due"):
                        self.reserve(trigger_type="scheduled")
            scans.update(completed_at=now - timedelta(days=7))
            schedule_health_scans()
            scheduled = HealthScan.objects.get(status="pending")
            self.assertEqual((scheduled.trigger_type, scheduled.workspace_id, scheduled.site_id),
                             ("scheduled", self.workspace.pk, self.site.pk))
            schedule_health_scans()
            self.assertEqual(HealthScan.objects.filter(status="pending").count(), 1)
            self.assertTrue(claim_health_scan(self.workspace.pk, scheduled.pk))
            schedule_health_scans()
            self.assertFalse(HealthScan.objects.filter(status="pending").exists())
        self.get.assert_not_called()

    def test_initial_schedule_uses_only_active_sites_and_their_own_credentials(self):
        other_site = ClientSite.objects.create(
            workspace=self.other, created_by=self.site.created_by, site_name="Other site",
            site_slug="other-site", github_owner=self.owner, github_repo="fitzone-gym",
            github_branch="main", live_url="https://example.test/gym/",
        )
        ClientSite.objects.filter(pk=self.site.pk).update(is_active=False)
        schedule_health_scans()
        self.assertFalse(HealthScan.objects.exists())

        ClientSite.objects.filter(pk=self.site.pk).update(is_active=True)
        cursor = schedule_health_scans(limit=1)
        self.assertEqual(cursor, self.site.pk)
        self.assertEqual(HealthScan.objects.get().trigger_type, "scheduled")
        GitHubCredential.objects.create(
            workspace=self.other, github_owner=self.owner, connection_status="connected",
            encrypted_token="fixture-encrypted",
        )
        schedule_health_scans(after_site_id=cursor)
        self.assertTrue(HealthScan.objects.filter(workspace=self.other, site=other_site, status="pending").exists())
        self.get.assert_not_called()

    def test_pending_processor_handles_both_triggers_and_skips_inconsistent_scan(self):
        invalid = HealthScan.objects.create(workspace=self.other, site=self.site)
        manual = HealthScan.objects.create(workspace=self.workspace, site=self.site)
        process_health_scan()
        manual.refresh_from_db()
        invalid.refresh_from_db()
        self.assertEqual((manual.status, invalid.status), ("completed", "pending"))
        HealthScan.objects.filter(pk=invalid.pk).update(status="failed")
        HealthScan.objects.filter(pk=manual.pk).update(completed_at=timezone.now() - timedelta(days=7))
        scheduled = self.reserve(trigger_type="scheduled")
        self.files["repo/about.htm"] += '<a href="another-missing.html">Another missing link</a>'
        process_health_scan()
        scheduled.refresh_from_db()
        self.assertEqual((scheduled.trigger_type, scheduled.status, scheduled.issues_found), ("scheduled", "completed", 2))
        self.assertEqual(scheduled.issues.get(description=manual.issues.get().description).draft_request_id,
                         manual.issues.get().draft_request_id)
        self.assertEqual(ChangeRequest.objects.count(), 2)
        self.assertEqual(self.get.call_count, 8)

    def test_recovery_marks_only_running_scans_with_unowned_lock(self):
        owned = HealthScan.objects.create(workspace=self.workspace, site=self.site, status="running")
        abandoned = HealthScan.objects.create(workspace=self.workspace, site=self.site, status="running")
        inconsistent = HealthScan.objects.create(workspace=self.other, site=self.site, status="running")
        db = MagicMock(vendor="postgresql")
        cursor = db.cursor.return_value.__enter__.return_value
        cursor.fetchone.side_effect = [(False,), (True,)]
        with patch.object(health_service, "connection", db):
            health_service.recover_interrupted_health_scans()
        for scan, expected in ((owned, "running"), (abandoned, "failed"), (inconsistent, "running")):
            scan.refresh_from_db()
            self.assertEqual(scan.status, expected)
        self.assertIsNotNone(abandoned.completed_at)
        self.assertFalse(abandoned.issues.exists())
        cursor.execute.assert_any_call("SELECT pg_advisory_unlock(%s)", [-abandoned.pk])
        self.get.assert_not_called()

    def test_worker_cycle_schedules_and_completes_a_new_site(self):
        from core.management.commands import workflow_worker as command

        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = (True,)
        with patch.object(command, "connection", db), patch.object(
            command, "configured_worker_connections", return_value=True,
        ), patch.multiple(command, process_inboxes=Mock(), process_execution=Mock(),
                          process_validation=Mock(), process_notifications=Mock()):
            call_command("workflow_worker", once=True, stdout=StringIO())
        scan = HealthScan.objects.get(site=self.site)
        self.assertEqual((scan.trigger_type, scan.status, scan.pages_checked), ("scheduled", "completed", 2))
        issue = scan.issues.get()
        self.assertEqual((issue.issue_type, issue.draft_request.status), ("broken_link", "draft"))

    def test_scoped_worker_skips_health_jobs(self):
        from core.management.commands import workflow_worker as command

        db = MagicMock()
        db.cursor.return_value.__enter__.return_value.fetchone.return_value = (True,)
        operations = {
            name: Mock() for name in (
                "recover_interrupted_runs", "process_execution", "process_validation",
                "process_notifications", "process_inboxes", "recover_interrupted_health_scans",
                "schedule_health_scans", "process_health_scan",
            )
        }
        with patch.object(command, "connection", db), patch.object(
            command, "configured_worker_connections", return_value=True,
        ), patch.multiple(command, **operations):
            call_command("workflow_worker", once=True, workspace_id=self.workspace.pk, request_id=1, stdout=StringIO())
            for name in ("recover_interrupted_health_scans", "schedule_health_scans", "process_health_scan",
                         "process_notifications", "process_inboxes"):
                operations[name].assert_not_called()


class HealthReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.workspace = Workspace.objects.create(name="Health reports", slug="health-reports")
        cls.other = Workspace.objects.create(name="Other agency", slug="other-agency")
        cls.users = {}
        for role in ("admin", "editor", "reviewer"):
            user = get_user_model().objects.create_user(username=f"health-{role}")
            WorkspaceMember.objects.create(workspace=cls.workspace, user=user, role=role)
            cls.users[role] = user
        cls.site = cls.create_site(cls.workspace, "CarePlus", "careplus-clinic")
        cls.other_site = cls.create_site(cls.other, "Other agency site", "fitzone-gym")
        GitHubCredential.objects.create(
            workspace=cls.workspace, github_owner="Nikhilkumar3065",
            connection_status="connected", encrypted_token="fixture-encrypted",
        )

    @classmethod
    def create_site(cls, workspace, name, repo):
        return ClientSite.objects.create(
            workspace=workspace, created_by=cls.users["admin"], site_name=name, site_slug=repo,
            github_owner="Nikhilkumar3065", github_repo=repo, github_branch="main", live_url="https://example.test/",
            client_email="client@example.test",
        )

    def setUp(self):
        self.report = reverse("site_health_report", args=[self.site.pk])
        self.check = reverse("site_health_check", args=[self.site.pk])
        network = self.enterContext(patch("requests.sessions.Session.request", side_effect=AssertionError("Network attempted")))
        self.addCleanup(network.assert_not_called)
        self.enterContext(patch("core.services.validation_context.decrypt_credential", return_value="fixture-token"))

    def test_report_roles_and_workspace_scope(self):
        self.assertEqual(self.client.get(self.report).status_code, 302)
        for role, user in self.users.items():
            with self.subTest(role=role):
                self.client.force_login(user)
                response = self.client.get(reverse("client_sites"))
                self.assertContains(response, self.report)
                self.assertNotContains(response, self.other_site.site_name)
                response = self.client.get(self.report)
                self.assertContains(response, "Not Yet Scanned")
                if role == "reviewer":
                    self.assertNotContains(response, "Check Now")
                else:
                    self.assertContains(response, "Check Now")
                self.assertEqual(self.client.get(reverse("site_health_report", args=[self.other_site.pk])).status_code, 404)
        WorkspaceMember.objects.filter(user=self.users["reviewer"]).update(is_active=False)
        self.assertEqual(self.client.get(self.report).status_code, 403)

    def test_report_states_and_history(self):
        self.client.force_login(self.users["reviewer"])
        scan = HealthScan.objects.create(workspace=self.workspace, site=self.site)
        for status, label in (("pending", "Scan queued"), ("running", "Scan running"),
                              ("completed", "Scan completed"), ("failed", "Scan failed")):
            with self.subTest(status=status):
                HealthScan.objects.filter(pk=scan.pk).update(status=status, completed_at=timezone.now())
                response = self.client.get(self.report)
                self.assertContains(response, label)
                self.assertContains(response, reverse("site_health_history", args=[self.site.pk, scan.pk]))
                if status != "completed":
                    self.assertNotContains(response, "No issues were detected")

    def test_historical_findings_are_escaped_and_scoped_to_site_and_workspace(self):
        self.client.force_login(self.users["reviewer"])
        previous = HealthScan.objects.create(
            workspace=self.workspace, site=self.site, status="completed", completed_at=timezone.now(), issues_found=1,
        )
        HealthScan.objects.create(workspace=self.workspace, site=self.site, status="failed")
        foreign = HealthScan.objects.create(workspace=self.other, site=self.other_site)
        foreign_same_site = HealthScan.objects.create(workspace=self.other, site=self.site, status="failed")
        HealthIssue.objects.create(
            workspace=self.workspace, site=self.site, health_scan=previous, page_path="<img onerror=x>",
            description="<script>alert(1)</script>", suggested_fix="<em>Optimize</em>", issue_type="large_image",
        )
        for workspace, site in ((self.other, self.site), (self.workspace, self.other_site)):
            HealthIssue.objects.create(
                workspace=workspace, site=site, health_scan=previous,
                page_path="secret.html", description="Foreign finding", issue_type="missing_alt",
            )
        path = reverse("site_health_history", args=[self.site.pk, previous.pk])
        response = self.client.get(path)
        for value in ("Scan failed", "Oversized Image", "2 MiB", "&lt;img onerror=x&gt;",
                      "&lt;script&gt;alert(1)&lt;/script&gt;", "&lt;em&gt;Optimize&lt;/em&gt;"):
            self.assertContains(response, value)
        self.assertNotContains(response, "<script>alert(1)</script>")
        self.assertNotContains(response, "Foreign finding")
        for scan in (foreign, foreign_same_site):
            self.assertEqual(self.client.get(reverse("site_health_history", args=[self.site.pk, scan.pk])).status_code, 404)

    def test_admin_and_editor_reserve_manual_scans_and_duplicates_are_rejected(self):
        for role, status in (("admin", "pending"), ("editor", "running")):
            with self.subTest(role=role):
                self.client.force_login(self.users[role])
                response = self.client.post(self.check, follow=True)
                self.assertContains(response, "Scan queued")
                scan = HealthScan.objects.get(status="pending")
                self.assertContains(response, f'data-workflow-version="{scan.pk}:pending"')
                self.assertEqual((scan.workspace_id, scan.site_id, scan.trigger_type),
                                 (self.workspace.pk, self.site.pk, "manual"))
                HealthScan.objects.filter(pk=scan.pk).update(status=status)
                response = self.client.post(self.check, follow=True)
                self.assertContains(response, "A health scan is already pending or running")
                self.assertEqual(HealthScan.objects.filter(status__in=["pending", "running"]).count(), 1)
                HealthScan.objects.filter(pk=scan.pk).update(status="completed", completed_at=timezone.now())

    def test_manual_endpoint_requires_post_csrf_membership_and_active_site(self):
        self.assertEqual(self.client.post(self.check).status_code, 302)
        self.client.force_login(self.users["reviewer"])
        self.assertEqual(self.client.post(self.check).status_code, 403)
        self.client.force_login(self.users["admin"])
        self.assertEqual(self.client.get(self.check).status_code, 405)
        self.assertEqual(self.client.post(reverse("site_health_check", args=[self.other_site.pk])).status_code, 404)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.users["admin"])
        self.assertEqual(csrf_client.post(self.check).status_code, 403)
        csrf_client.get(self.report)
        token = csrf_client.cookies["csrftoken"].value
        ClientSite.objects.filter(pk=self.site.pk).update(is_active=False)
        self.assertEqual(csrf_client.post(self.check, HTTP_X_CSRFTOKEN=token).status_code, 404)
        self.assertFalse(HealthScan.objects.exists())
        ClientSite.objects.filter(pk=self.site.pk).update(is_active=True)
        self.assertRedirects(csrf_client.post(self.check, HTTP_X_CSRFTOKEN=token), self.report)

    def make_finding(self, *, status="completed", description="Image 'team.jpg' is missing an alt attribute."):
        scan = HealthScan.objects.create(
            workspace=self.workspace, site=self.site, status=status, completed_at=timezone.now(),
            pages_checked=1, issues_found=1,
        )
        return HealthIssue.objects.create(
            workspace=self.workspace, site=self.site, health_scan=scan, status="open",
            issue_type="missing_alt", page_path="index.html", description=description,
            suggested_fix="Provide a description appropriate to the image.",
        )

    def backfill(self, issue, **kwargs):
        return generate_health_drafts(self.workspace.pk, self.site.pk, issue.health_scan_id, **kwargs)

    def draft_for(self, issue):
        draft, = self.backfill(issue)
        return draft

    def action_url(self, draft, action):
        return reverse("health_draft_action", args=[draft.pk, action])

    def test_backfill_is_idempotent_and_checks_scope_and_scan_state(self):
        issue = self.make_finding()
        draft, = self.backfill(issue, actor_id=self.users["editor"].pk)
        self.assertEqual(draft.created_by_id, self.users["editor"].pk)
        self.assertEqual(draft.requester_email, "client@example.test")
        self.assertEqual(self.backfill(issue), [])
        for status in ("pending", "running", "failed"):
            other = self.make_finding(status=status)
            self.assertEqual(self.backfill(other), [])
            other.refresh_from_db()
            self.assertIsNone(other.draft_request_id)
        with self.assertRaises(HealthDraftError):
            generate_health_drafts(self.other.pk, self.site.pk, issue.health_scan_id)
        with self.assertRaises(HealthDraftError):
            self.backfill(issue, actor_id=self.users["reviewer"].pk)
        corrupt = self.make_finding()
        HealthIssue.objects.filter(pk=corrupt.pk).update(site=self.other_site)
        with self.assertRaises(HealthDraftError):
            self.backfill(corrupt)
        self.assertEqual(ChangeRequest.objects.count(), 1)

    def test_request_and_report_show_management_actions_only_to_editors(self):
        issue = self.make_finding()
        draft = self.draft_for(issue)
        detail = reverse("request_detail", args=[draft.pk])
        for role, user in self.users.items():
            self.client.force_login(user)
            listing = self.client.get(reverse("request_list"))
            self.assertContains(listing, "Health Scan Draft")
            for path in (self.report, detail):
                response = self.client.get(path)
                self.assertContains(response, detail if path == self.report else "Health scan #")
                if role == "editor":
                    self.assertContains(response, "Approve Draft")
                    self.assertContains(response, "Confirm deletion")
                else:
                    self.assertNotContains(response, "Approve Draft")
                    self.assertNotContains(response, "Delete Draft")

    def test_editor_approval_moves_all_linked_findings_to_approved_without_planning(self):
        issue = self.make_finding()
        draft = self.draft_for(issue)
        duplicate = self.make_finding()
        self.assertEqual(self.backfill(duplicate), [])
        self.client.force_login(self.users["editor"])
        url = self.action_url(draft, "approve")
        with patch("core.services.workflow_service.generate_change_plan") as generate, patch("core.request_views.start_ai_run") as run:
            self.client.post(reverse("plan_action", args=[draft.pk]), {"action": "generate"})
            self.assertRedirects(self.client.post(url), reverse("request_detail", args=[draft.pk]))
            response = self.client.post(url, follow=True)
            self.assertContains(response, "no longer an untouched health draft")
            generate.assert_not_called()
            run.assert_not_called()
        draft.refresh_from_db()
        self.assertEqual(draft.status, "plan_pending")
        self.assertCountEqual(draft.health_issues.values_list("status", flat=True), ["approved", "approved"])
        self.assertFalse(draft.plans.exists())
        self.assertFalse(draft.ai_runs.exists())
        log = LogEntry.objects.get(object_id=str(draft.pk), user=self.users["editor"])
        self.assertIn("Approved health draft for planning", log.change_message)
        later = self.make_finding()
        self.assertEqual(self.backfill(later), [])
        later.refresh_from_db()
        self.assertEqual((later.draft_request_id, later.status), (draft.pk, "approved"))

    def test_delete_preserves_findings_and_allows_a_later_scan_to_raise_the_issue(self):
        older = self.make_finding()
        issue = self.make_finding()
        draft = self.draft_for(issue)
        duplicate = self.make_finding()
        self.assertEqual(self.backfill(duplicate), [])
        self.client.force_login(self.users["editor"])
        url = self.action_url(draft, "delete")
        response = self.client.post(url, follow=True)
        self.assertContains(response, "Confirm deletion before deleting")
        self.assertRedirects(self.client.post(url, {"confirm_delete": "1"}), self.report)
        self.assertEqual(self.client.post(url, {"confirm_delete": "1"}).status_code, 404)
        self.assertFalse(ChangeRequest.objects.filter(pk=draft.pk).exists())
        self.assertIn("Deleted health draft", LogEntry.objects.get(object_id=str(draft.pk)).change_message)
        for finding in (issue, duplicate):
            finding.refresh_from_db()
            self.assertEqual((finding.status, finding.draft_request_id), ("dismissed", None))
            self.assertEqual(finding.health_scan.status, "completed")
            self.assertEqual(self.backfill(finding), [])
        self.assertEqual(self.backfill(older), [])
        later = self.make_finding()
        self.assertEqual(self.draft_for(later).status, "draft")

    def test_draft_actions_require_editor_post_csrf_and_workspace(self):
        draft = self.draft_for(self.make_finding())
        foreign = ChangeRequest.objects.create(workspace=self.other, site=self.other_site, source="health_scan")
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.users["editor"])
        for action in ("approve", "delete"):
            url = self.action_url(draft, action)
            for role in ("admin", "reviewer"):
                self.client.force_login(self.users[role])
                self.assertEqual(self.client.post(url, {"confirm_delete": "1"}).status_code, 403)
            self.client.force_login(self.users["editor"])
            self.assertEqual(self.client.get(url).status_code, 405)
            self.assertEqual(csrf_client.post(url, {"confirm_delete": "1"}).status_code, 403)
            self.assertEqual(self.client.post(self.action_url(foreign, action)).status_code, 404)
        response = csrf_client.get(reverse("request_detail", args=[draft.pk]))
        self.assertContains(response, 'name="csrfmiddlewaretoken"')
        token = csrf_client.cookies["csrftoken"].value
        self.assertEqual(csrf_client.post(self.action_url(draft, "approve"), HTTP_X_CSRFTOKEN=token).status_code, 302)
        draft.refresh_from_db()
        self.assertEqual(draft.status, "plan_pending")

    def test_actions_reject_other_sources_non_drafts_and_any_implementation_history(self):
        self.client.force_login(self.users["editor"])
        eligible = self.draft_for(self.make_finding())
        has_plan = self.draft_for(self.make_finding(description="Another missing alt"))
        plan = ChangePlan.objects.create(workspace=self.workspace, change_request=has_plan)
        has_run = self.draft_for(self.make_finding(description="Third missing alt"))
        AIRun.objects.create(workspace=self.workspace, change_request=has_run, change_plan=plan)
        for source in ("form", "email"):
            other = ChangeRequest.objects.create(workspace=self.workspace, site=self.site, source=source)
            for action in ("approve", "delete"):
                response = self.client.post(self.action_url(other, action), {"confirm_delete": "1"}, follow=True)
                self.assertContains(response, "no longer an untouched health draft")
        for change, status in ((eligible, "plan_pending"), (has_plan, "draft"), (has_run, "draft")):
            ChangeRequest.objects.filter(pk=change.pk).update(status=status)
            response = self.client.post(self.action_url(change, "delete"), {"confirm_delete": "1"}, follow=True)
            self.assertContains(response, "no longer an untouched health draft")
            self.assertTrue(ChangeRequest.objects.filter(pk=change.pk).exists())

    def test_draft_decisions_roll_back_if_audit_fails(self):
        issue = self.make_finding()
        draft = self.draft_for(issue)
        for action in ("approve", "delete"):
            with patch.object(LogEntry.objects, "log_actions", side_effect=RuntimeError("audit failed")):
                with self.assertRaisesMessage(RuntimeError, "audit failed"):
                    decide_health_draft(
                        self.workspace.pk, self.site.pk, draft.pk, editor_id=self.users["editor"].pk, action=action,
                    )
            draft.refresh_from_db()
            issue.refresh_from_db()
            self.assertEqual((draft.status, issue.status, issue.draft_request_id), ("draft", "draft_created", draft.pk))

    def test_decision_rejects_inconsistent_link_without_modifying_either_record(self):
        finding = self.make_finding()
        draft = self.draft_for(finding)
        other = self.make_finding()
        HealthIssue.objects.filter(pk=other.pk).update(
            workspace=self.other, draft_request=draft, status="draft_created",
        )
        for action in ("approve", "delete"):
            with self.assertRaisesMessage(HealthDraftError, "inconsistent"):
                decide_health_draft(
                    self.workspace.pk, self.site.pk, draft.pk, editor_id=self.users["editor"].pk, action=action,
                )
        self.assertTrue(ChangeRequest.objects.filter(pk=draft.pk, status="draft").exists())
