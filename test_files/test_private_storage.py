import os
import subprocess
import sys
import textwrap
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import MagicMock, patch
from urllib.parse import urlsplit

import requests
from django.core import signing
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from core.encryption import get_fernet
from core.models import Review, Screenshot, WorkspaceMember
from core.services.preview_storage import PREVIEW_SIGNING_SALT, create_preview_bundle
from core.services.github_service import GitHubServiceError
from core.services.review_service import ApprovalError, approve_run, current_approval_evidence, sign_review
from core.services.screenshot_service import PNG_SIGNATURE, open_screenshot, run_screenshot_capture
from core.services.storage_service import StorageError, download_object, upload_object
from test_files.test_ready_notification import NotificationFixture


REMOTE_SETTINGS = {
    "CHANGEDESK_STORAGE_BACKEND": "supabase",
    "SUPABASE_URL": "https://storage.example.test",
    "SUPABASE_SECRET_KEY": "test-only-secret",
    "SUPABASE_SCREENSHOTS_BUCKET": "changedesk-screenshots",
    "SUPABASE_PREVIEWS_BUCKET": "changedesk-previews",
}
PNG = PNG_SIGNATURE + b"original evidence"


def storage_response(status=200, body=b""):
    response = MagicMock()
    response.__enter__.return_value = response
    response.status_code = status
    response.iter_content.return_value = iter([body])
    return response


@override_settings(**REMOTE_SETTINGS)
class StorageRESTTests(SimpleTestCase):
    @patch("core.services.storage_service.requests.request")
    def test_private_upload_and_download(self, request):
        with TemporaryDirectory() as directory:
            source = Path(directory) / "evidence.png"
            source.write_bytes(PNG)

            def receive(method, url, **kwargs):
                self.assertEqual(kwargs["headers"]["apikey"], REMOTE_SETTINGS["SUPABASE_SECRET_KEY"])
                self.assertNotIn("Authorization", kwargs["headers"])
                self.assertFalse(kwargs["allow_redirects"])
                self.assertNotIn(REMOTE_SETTINGS["SUPABASE_SECRET_KEY"], url)
                if method == "POST":
                    self.assertEqual(kwargs["data"].read(), PNG)
                    self.assertEqual(kwargs["headers"]["x-upsert"], "false")
                    self.assertEqual(kwargs["headers"]["Content-Type"], "image/png")
                    return storage_response()
                return storage_response(body=PNG)

            request.side_effect = receive
            key = "workspace-1/run-2/after image.png"
            upload_object("screenshots", key, source, "image/png")
            with download_object("screenshots", key, 1024) as image:
                self.assertEqual(image.read(), PNG)

        self.assertEqual([call.args for call in request.call_args_list], [
            ("POST", "https://storage.example.test/storage/v1/object/changedesk-screenshots/workspace-1/run-2/after%20image.png"),
            ("GET", "https://storage.example.test/storage/v1/object/authenticated/changedesk-screenshots/workspace-1/run-2/after%20image.png"),
        ])

    @patch("core.services.storage_service.requests.request")
    def test_errors_and_redirects_fail_closed(self, request):
        for status in (302, 401, 403, 404, 503):
            with self.subTest(status=status):
                request.return_value = storage_response(status, b"sensitive upstream body")
                with self.assertRaisesRegex(StorageError, "^Private storage request failed\.$"):
                    download_object("previews", "asset.html", 1024)
        request.side_effect = requests.Timeout("sensitive upstream detail")
        with self.assertRaisesRegex(StorageError, "^Private storage request failed\.$"):
            download_object("previews", "asset.html", 1024)
        request.side_effect = None
        request.return_value = storage_response(body=b"oversized")
        with self.assertRaisesRegex(StorageError, "size limit"):
            download_object("previews", "asset.html", 1)


@override_settings(**REMOTE_SETTINGS, PREVIEW_ORIGIN="https://preview.example.test")
class PrivateArtifactTests(NotificationFixture, TestCase):
    def setUp(self):
        super().setUp()
        self.remote = self.enterContext(patch("core.services.storage_service.requests.request"))
        self.screenshots = Screenshot.objects.filter(ai_run=self.ai_run)

    def use_remote_screenshots(self):
        for shot in self.screenshots:
            storage_path = "supabase:" + shot.storage_path.removeprefix("screenshots/")
            self.screenshots.filter(pk=shot.pk).update(storage_path=storage_path)

    def test_preview_handles_an_invalid_credential_key_without_leaking_it(self):
        self.client.force_login(self.reviewer)
        malformed_key = "fixture-value-that-is-not-a-fernet-key"
        with patch.dict(os.environ, {
            "CREDENTIAL_ENCRYPTION_KEY": malformed_key,
            "CHANGEDESK_CREDENTIAL_DIAGNOSTICS": "1",
        }), patch("core.preview_views.create_preview_bundle", side_effect=lambda **kwargs: get_fernet()):
            with self.assertLogs("core.encryption", level="WARNING") as logs:
                response = self.client.post(reverse("generate_preview", args=[self.ai_run.pk]))

        self.assertContains(response, "Unable to generate website preview.")
        self.assertNotContains(response, malformed_key)
        self.assertIn("fernet_initialized=False", logs.output[0])
        self.assertNotIn(malformed_key, logs.output[0])
        self.remote.assert_not_called()

    def test_capture_persists_both_versions_in_the_screenshot_bucket(self):
        self.ai_run.status = "checking"
        self.ai_run.save(update_fields=["status"])
        self.change_request.status = "checking"
        self.change_request.save(update_fields=["status"])
        self.screenshots.update(viewport_width=1)
        context = {
            "base_commit_sha": self.ai_run.base_commit_sha,
            "head_commit_sha": self.ai_run.head_commit_sha,
            "target_pages": [self.page],
            "changed_files": [self.page],
        }
        captured = {}

        def capture(**kwargs):
            kwargs["output_path"].write_bytes(PNG)

        def upload(method, url, **kwargs):
            self.assertEqual(method, "POST")
            self.assertEqual(kwargs["headers"]["Content-Type"], "image/png")
            key = urlsplit(url).path.removeprefix("/storage/v1/object/changedesk-screenshots/")
            captured[key] = kwargs["data"].read()
            return storage_response()

        self.remote.side_effect = upload
        with patch("core.services.screenshot_service.create_website_snapshots") as snapshots, patch(
            "core.services.screenshot_service.build_validation_context", return_value=context,
        ), patch("core.services.screenshot_service.sync_playwright"), patch(
            "core.services.screenshot_service.capture_snapshot_page", side_effect=capture,
        ):
            snapshots.return_value.__enter__.return_value = {
                "context": context, "before_directory": self.root, "after_directory": self.root,
            }
            shots = run_screenshot_capture(self.workspace.pk, self.ai_run.pk)

        self.assertEqual([shot.screenshot_type for shot in shots], ["before", "after"])
        self.assertEqual(self.screenshots.count(), 4)
        for shot in shots:
            key = shot.storage_path.removeprefix("supabase:")
            self.assertTrue(shot.storage_path.startswith("supabase:"))
            self.assertTrue(key.startswith(f"workspace-{self.workspace.pk}/run-{self.ai_run.pk}/{shot.commit_sha}/"))
            self.assertEqual(captured[key], PNG)
            self.assertFalse((self.root / "screenshots" / key).exists())

    def test_legacy_screenshot_stays_local_when_supabase_enabled(self):
        _, evidence = current_approval_evidence(self.ai_run)
        self.assertEqual(len(evidence["screenshots"]), 2)
        self.remote.assert_not_called()

    def test_legacy_remote_copy_preserves_approval_hash_without_a_local_file(self):
        _, local_evidence = current_approval_evidence(self.ai_run)
        expected_keys = {
            shot.storage_path.removeprefix("screenshots/") for shot in self.screenshots
        }
        downloaded = set()

        def read_copy(method, url, **kwargs):
            self.assertEqual(method, "GET")
            prefix = "/storage/v1/object/authenticated/changedesk-screenshots/"
            self.assertTrue(urlsplit(url).path.startswith(prefix))
            downloaded.add(urlsplit(url).path.removeprefix(prefix))
            return storage_response(body=PNG_SIGNATURE + b"fixture")

        self.remote.side_effect = read_copy
        without_files = self.root / "read-only-app-bundle"
        with override_settings(BASE_DIR=without_files):
            _, hosted_evidence = current_approval_evidence(self.ai_run)
        self.assertEqual(downloaded, expected_keys)
        self.assertEqual(hosted_evidence, local_evidence)
        self.assertTrue(all(shot.storage_path.startswith("screenshots/") for shot in self.screenshots))
        self.assertFalse(without_files.exists())

    def test_missing_legacy_remote_copy_fails_closed(self):
        self.remote.return_value = storage_response(404)
        with override_settings(BASE_DIR=self.root / "no-legacy-files"):
            with self.assertRaisesRegex(GitHubServiceError, "Screenshot evidence is unavailable"):
                open_screenshot(self.screenshots.first())
        self.remote.assert_called_once()

    def test_screenshot_download_requires_workspace_access(self):
        self.use_remote_screenshots()
        shot = self.screenshots.first()
        url = reverse("serve_screenshot", args=[shot.pk])
        self.assertEqual(self.client.get(url).status_code, 302)

        WorkspaceMember.objects.create(workspace=self.other_workspace, user=self.reviewer, role="reviewer")
        self.client.force_login(self.reviewer)
        session = self.client.session
        session["active_workspace_id"] = self.other_workspace.pk
        session.save()
        self.assertEqual(self.client.get(url).status_code, 404)
        self.remote.assert_not_called()

        session["active_workspace_id"] = self.workspace.pk
        session.save()
        self.remote.return_value = storage_response(body=PNG)
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), PNG)
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])

        self.remote.reset_mock()
        foreign_path = shot.storage_path.replace(f"workspace-{self.workspace.pk}/", "workspace-9999/")
        self.screenshots.filter(pk=shot.pk).update(storage_path=foreign_path)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.remote.assert_not_called()

    def test_missing_corrupt_or_changed_remote_evidence_blocks_approval(self):
        self.use_remote_screenshots()
        self.remote.side_effect = lambda *args, **kwargs: storage_response(body=PNG)
        _, evidence = current_approval_evidence(self.ai_run)
        token = sign_review(evidence, self.ai_run, self.reviewer.pk)
        for status, body, error in (
            (503, b"", "evidence is unavailable"),
            (404, b"", "evidence is unavailable"),
            (200, b"Invalid image", "evidence is unavailable"),
            (200, PNG + b"changed", "Review evidence changed"),
        ):
            with self.subTest(status=status, error=error):
                self.remote.side_effect = lambda *args, **kwargs: storage_response(status, body)
                with self.assertRaisesRegex(ApprovalError, error):
                    approve_run(run=self.ai_run, reviewer=self.reviewer, token=token, comment="")
                self.assertFalse(Review.objects.filter(ai_run=self.ai_run).exists())

    @override_settings(ROOT_URLCONF="config.preview_urls", ALLOWED_HOSTS=["preview.example.test"])
    def test_preview_upload_download_authorization_and_expiration(self):
        files = {}

        def object_store(method, url, **kwargs):
            prefix = "/storage/v1/object/"
            key = urlsplit(url).path.removeprefix(prefix).removeprefix("authenticated/")
            if method == "POST":
                files[key] = kwargs["data"].read()
                return storage_response()
            if key in files:
                return storage_response(body=files[key])
            return storage_response(404)

        self.remote.side_effect = object_store
        bundle = create_preview_bundle(self.workspace.pk, self.ai_run.pk)
        url = urlsplit(bundle["after_url"]).path
        token = url.split("/")[2]
        payload = signing.loads(token, salt=PREVIEW_SIGNING_SALT)
        prefix = (
            f"changedesk-previews/workspace-{self.workspace.pk}/run-{self.ai_run.pk}/"
            f"{payload['bundle_id']}"
        )
        self.assertCountEqual(files, [f"{prefix}/{version}/{self.page}" for version in ("before", "after")])
        client = Client(HTTP_HOST="preview.example.test")
        response = client.get(url, secure=True)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(b"".join(response.streaming_content), files[f"{prefix}/after/{self.page}"])
        self.assertIn("sandbox", response["Content-Security-Policy"])
        self.assertIn("no-store", response["Cache-Control"])
        self.assertIn("private", response["Cache-Control"])

        self.remote.reset_mock()
        self.assertEqual(client.get(url.replace(token, token + "x"), secure=True).status_code, 404)
        with patch("django.core.signing.time.time", return_value=0):
            expired = signing.dumps(payload, salt=PREVIEW_SIGNING_SALT)
        self.assertEqual(client.get(url.replace(token, expired), secure=True).status_code, 404)
        self.remote.assert_not_called()

    def test_partial_preview_upload_is_discarded(self):
        self.remote.side_effect = [
            storage_response(), storage_response(503), storage_response(),
        ]
        with self.assertRaises(StorageError):
            create_preview_bundle(self.workspace.pk, self.ai_run.pk)
        before, after, discard = [call.args for call in self.remote.call_args_list]
        self.assertIn(f"/before/{self.page}", before[1])
        self.assertIn(f"/after/{self.page}", after[1])
        self.assertEqual(discard, ("DELETE", before[1]))


class IsolatedPreviewDeploymentTests(SimpleTestCase):
    def test_vercel_wsgi_preview_starts_without_database_or_integration_credentials(self):
        runtime = textwrap.dedent("""
            import os
            from contextlib import closing
            from unittest.mock import patch
            from django.conf import settings
            from django.core import signing
            from config.wsgi import application
            from django.test import Client
            from core.services.preview_storage import PREVIEW_SIGNING_SALT
            from test_files.test_private_storage import storage_response

            assert settings.SETTINGS_MODULE == "config.preview_settings"
            assert settings.DATABASES["default"]["ENGINE"] == "django.db.backends.dummy"
            assert settings.ALLOWED_HOSTS == ["preview.example.test"]
            browser = Client(HTTP_HOST="preview.example.test", HTTP_X_FORWARDED_PROTO="https")
            claims = {
                "bundle_id": "a" * 32, "storage_backend": "supabase",
                "workspace_id": 1, "run_id": 2,
            }
            token = os.environ["PREVIEW_TEST_TOKEN"]
            with patch("django.core.signing.time.time", return_value=100):
                expired = signing.dumps(claims, salt=PREVIEW_SIGNING_SALT)

            with patch("core.services.storage_service.requests.request") as remote:
                for route in ("/", "/login/", "/admin/", "/settings/", "/requests/", "/static/example.css"):
                    assert browser.get(route).status_code == 404, route
                assert browser.get(f"/p/{expired}/after/index.html").status_code == 404
                assert browser.get(f"/p/{token}x/after/index.html").status_code == 404
                assert browser.get(f"/p/{token}/after/index.html", HTTP_HOST="app.example.test").status_code == 400
                redirect = Client(HTTP_HOST="preview.example.test").get(f"/p/{token}/after/index.html")
                assert redirect.status_code == 301
                assert redirect["Location"].startswith("https://preview.example.test/")
                remote.assert_not_called()

                remote.return_value = storage_response(body=b"<h1>Isolated</h1>")
                with closing(browser.get(f"/p/{token}/after/index.html")) as response:
                    assert response.status_code == 200
                    assert b"".join(response.streaming_content) == b"<h1>Isolated</h1>"
                    assert "sandbox allow-scripts" in response["Content-Security-Policy"]
                    assert "no-store" in response["Cache-Control"]
                method, url = remote.call_args.args
                assert method == "GET"
                assert url.endswith("/workspace-1/run-2/" + "a" * 32 + "/after/index.html")
                remote.assert_called_once()
        """)
        allowed_system_variables = (
            "PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "LD_LIBRARY_PATH",
        )
        env = {key: os.environ[key] for key in allowed_system_variables if key in os.environ}
        env.update({key: value for key, value in REMOTE_SETTINGS.items() if key != "SUPABASE_SCREENSHOTS_BUCKET"})
        shared_key = "isolated-preview-test-signing-key"
        token = signing.dumps(
            {"bundle_id": "a" * 32, "storage_backend": "supabase", "workspace_id": 1, "run_id": 2},
            key=shared_key, salt=PREVIEW_SIGNING_SALT,
        )
        env.update(
            PREVIEW_TEST_TOKEN=token,
            DJANGO_SETTINGS_MODULE="config.preview_settings",
            DJANGO_SECRET_KEY=shared_key,
            PREVIEW_ORIGIN="https://preview.example.test",
            PYTHON_DOTENV_DISABLED="1",
            VERCEL="1",
            VERCEL_ENV="production",
        )
        result = subprocess.run(
            [sys.executable, "-c", runtime],
            cwd=Path(__file__).resolve().parent.parent, env=env,
            capture_output=True, text=True, timeout=30,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
