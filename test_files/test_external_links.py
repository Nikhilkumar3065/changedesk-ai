import ipaddress
import socket
import ssl
import time
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core.models import AIRun, ChangePlan, ChangeRequest, ClientSite, Workspace, WorkspaceMember
from core.services.external_links import ExternalLinkChecker, _request
from core.services.repair_service import evaluate_repair_eligibility
from core.services.validation_service import run_html_checks
from core.services.validation_status import determine_validation_status

PUBLIC_IP = ipaddress.ip_address("93.184.216.34")
PUBLIC_IPV6 = ipaddress.ip_address("2606:4700:4700::1111")
URL = "https://public.example.com/resource"


class ExternalLinkTests(SimpleTestCase):
    def setUp(self):
        self.resolve = self.enterContext(patch("core.services.external_links._resolve", return_value=[PUBLIC_IP]))
        self.request = self.enterContext(patch("core.services.external_links._request", return_value=(200, None)))

    @override_settings(ALLOWED_HOSTS=["localhost", "127.0.0.1"], PREVIEW_ORIGIN="http://localhost:8001")
    def test_two_label_domain_reaches_verified_transport(self):
        self.assertEqual(ExternalLinkChecker().check("https://example.com/")[0], "passed")
        self.resolve.assert_called_once()
        self.assertEqual(self.resolve.call_args.args[:2], ("example.com", 443))
        self.request.assert_called_once()

    def test_certificate_failure_is_unverified(self):
        self.request.side_effect = ssl.SSLCertVerificationError("certificate verify failed")
        self.assertEqual(
            ExternalLinkChecker().check(URL),
            ("unverified", "External TLS certificate could not be verified"),
        )
        self.request.assert_called_once()

    def test_success_and_fragment_deduplication(self):
        checker = ExternalLinkChecker()
        self.assertEqual(checker.check(URL + "#one")[0], "passed")
        self.assertEqual(checker.check(URL + "#two")[0], "passed")
        self.request.assert_called_once()
        self.resolve.assert_called_once()

    def test_head_falls_back_and_only_get_confirms_broken_link(self):
        for head, get, result in ((405, 200, "passed"), (404, 200, "passed"), (410, 410, "broken"),
                                  (404, 404, "broken"), (501, 429, "unverified")):
            with self.subTest(head=head, get=get):
                self.request.reset_mock()
                self.request.side_effect = [(head, None), (get, None)]
                self.assertEqual(ExternalLinkChecker().check(URL)[0], result)
                self.assertEqual([call.args[4] for call in self.request.call_args_list], ["HEAD", "GET"])

    def test_access_denial_rate_limit_and_network_errors_are_unverified(self):
        for responses in ([(403, None), (403, None)], [(429, None)], [(503, None)], [TimeoutError()],
                          [ConnectionResetError()]):
            with self.subTest(responses=responses):
                self.request.side_effect = responses
                self.assertEqual(ExternalLinkChecker().check(URL)[0], "unverified")
        self.request.reset_mock()
        self.resolve.side_effect = socket.gaierror()
        self.assertEqual(ExternalLinkChecker().check(URL)[0], "unverified")
        self.request.assert_not_called()

    def test_redirects_validate_every_candidate_and_stop_at_the_limit(self):
        self.request.side_effect = [(302, "https://second.example.com/final"), (200, None)]
        self.assertEqual(ExternalLinkChecker().check(URL)[0], "passed")
        self.assertEqual([call.args[0] for call in self.resolve.call_args_list], ["public.example.com", "second.example.com"])
        for location, limit, expected in (
            (URL, 3, "unverified"), ("/second", 0, "unverified"),
            ("http://169.254.169.254/", 3, "blocked"), ("http://[::1]/", 3, "blocked"),
            ("https://user:password@second.example.com/", 3, "blocked"),
        ):
            self.request.reset_mock()
            self.request.side_effect = [(301, location)]
            # Literal redirects still use the real address policy.
            self.resolve.side_effect = lambda host, *_: [
                ipaddress.ip_address(host) if ":" in host or host[0].isdigit() else PUBLIC_IP,
            ]
            with self.subTest(location=location):
                self.assertEqual(ExternalLinkChecker(max_redirects=limit).check(URL)[0], expected)
                self.request.assert_called_once()

    @override_settings(ALLOWED_HOSTS=[".app.example.com"], PREVIEW_ORIGIN="https://preview.example.com")
    def test_unsafe_names_and_resolved_ipv4_and_ipv6_addresses_are_blocked(self):
        for url in (
            "http://localhost/", "https://user:password@public.example.com/", "ftp://public.example.com/",
            "https://app.example.com/", "https://api.app.example.com/", "https://preview.example.com/",
            "http://metadata.google.internal/", "http://public.example.com:8080/",
        ):
            with self.subTest(url=url):
                self.assertEqual(ExternalLinkChecker().check(url)[0], "blocked")
        self.resolve.assert_not_called()
        for address in ("127.0.0.1", "10.1.2.3", "100.64.0.1", "169.254.169.254", "192.0.2.1", "224.0.0.1",
                        "::1", "fc00::1", "fe80::1", "ff02::1", "::ffff:127.0.0.1", "2002:7f00:1::"):
            with self.subTest(address=address):
                self.resolve.return_value = [ipaddress.ip_address(address)]
                self.assertEqual(ExternalLinkChecker().check(URL)[0], "blocked")
        self.request.assert_not_called()
        self.resolve.return_value = [PUBLIC_IPV6]
        self.assertEqual(ExternalLinkChecker().check(URL)[0], "passed")
        self.assertEqual(self.request.call_args.args[3], PUBLIC_IPV6)

    def test_mixed_dns_answers_and_private_redirect_dns_are_rejected(self):
        private = ipaddress.ip_address("10.0.0.1")
        self.resolve.return_value = [PUBLIC_IP, private]
        self.assertEqual(ExternalLinkChecker().check(URL)[0], "blocked")
        self.request.assert_not_called()
        self.resolve.side_effect = [[PUBLIC_IP], [private]]
        self.request.side_effect = [(302, "https://second.example.com/")]
        self.assertEqual(ExternalLinkChecker().check(URL)[0], "blocked")
        self.request.assert_called_once()

    def test_network_and_request_budgets_bound_probes(self):
        self.assertEqual(ExternalLinkChecker(timeout=0).check(URL)[0], "unverified")
        self.resolve.assert_not_called()
        self.request.side_effect = [(405, None)]
        self.assertEqual(ExternalLinkChecker(max_requests=1).check(URL)[0], "unverified")
        self.request.assert_called_once()


class PinnedTransportTests(SimpleTestCase):
    def test_tls_socket_pins_address_preserves_hostname_and_sends_no_credentials(self):
        raw, tls, connection, response = (MagicMock() for _ in range(4))
        raw.__enter__.return_value = raw
        tls.__enter__.return_value = tls
        response.__enter__.return_value = response
        response.status, response.getheader.return_value = 206, None
        connection.getresponse.return_value = response
        with patch("core.services.external_links.socket.socket", return_value=raw), patch(
            "core.services.external_links.socket.getaddrinfo", side_effect=AssertionError("Unexpected second DNS lookup"),
        ), patch("core.services.external_links._TLS.wrap_socket", return_value=tls) as wrap, patch(
            "core.services.external_links.http.client.HTTPConnection", return_value=connection,
        ), patch.dict("os.environ", {"HTTPS_PROXY": "http://127.0.0.1:8080"}):
            self.assertEqual(_request(URL, "public.example.com", 443, PUBLIC_IP, "GET", time.monotonic() + 3), (206, None))
        raw.connect.assert_called_once_with((str(PUBLIC_IP), 443))
        wrap.assert_called_once_with(raw, server_hostname="public.example.com", do_handshake_on_connect=False)
        tls.do_handshake.assert_called_once()
        self.assertEqual(connection.request.call_args.args, ("GET", "/resource"))
        self.assertEqual(connection.request.call_args.kwargs["headers"], {
            "Host": "public.example.com", "Range": "bytes=0-0", "Connection": "close",
            "User-Agent": "ChangeDesk-LinkCheck/1.0",
        })
        response.read.assert_not_called()


class ExternalValidationWorkflowTests(TestCase):
    def test_ai_validation_stores_broken_and_unverified_external_links_and_skips_repair(self):
        workspace = Workspace.objects.create(name="External links", slug="external-links")
        site = ClientSite.objects.create(
            workspace=workspace, created_by=get_user_model().objects.create_user(username="external-links"),
            live_url="https://agency.example.com/site/",
        )
        change = ChangeRequest.objects.create(workspace=workspace, site=site, status="checking")
        plan = ChangePlan.objects.create(workspace=workspace, change_request=change)
        run = AIRun.objects.create(workspace=workspace, change_request=change, change_plan=plan, status="checking")
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "index.html").write_text(
                '<title>Home</title><a href="about.html#ok">Internal</a>'
                '<a href="https://public.example.com/broken?token=query-marker">Broken</a>',
            )
            (root / "about.html").write_text(
                '<title>About</title><p id="ok"><a href="https://public.example.com/doubt">Unverified</a></p>',
            )
            snapshots = {"after_directory": root, "context": {
                "site_id": site.pk, "head_commit_sha": run.head_commit_sha, "target_pages": ["index.html"],
                "changed_files": ["about.html"],
            }}
            with patch("core.services.validation_service.create_website_snapshots", return_value=nullcontext(snapshots)), patch(
                "core.services.external_links._resolve", return_value=[PUBLIC_IP],
            ), patch("core.services.external_links._request", side_effect=[(429, None), (404, None), (404, None)]):
                checks = run_html_checks(workspace.pk, run.pk)
        self.assertEqual(len(checks), 8)
        by_page = {check.page_path: check for check in checks if check.check_type == "broken_link"}
        self.assertEqual(by_page["index.html"].status, "failed")
        broken = by_page["index.html"].details["broken_links"][0]
        self.assertTrue(broken["external"])
        self.assertEqual(broken["href"], "https://public.example.com/broken")
        self.assertEqual(by_page["about.html"].status, "warning")
        WorkspaceMember.objects.create(workspace=workspace, user=site.created_by, role="editor")
        self.client.force_login(site.created_by)
        report = self.client.get(reverse("validation_detail", args=[run.pk]))
        self.assertContains(report, "External destination returned HTTP 404")
        self.assertContains(report, "External availability unverified (HTTP 429)")
        self.assertNotContains(report, "query-marker")
        self.assertEqual(determine_validation_status([check.status for check in checks])["run_status"], "needs_human")
        mixed = SimpleNamespace(status="failed", check_type="broken_link", details={"unverified_links": [{}]})
        for candidate in (checks, [by_page["index.html"]], [mixed]):
            self.assertEqual(
                evaluate_repair_eligibility(candidate, {"index.html", "about.html"}, False, 1, {})["reason"],
                "validation_requires_inspection",
            )
