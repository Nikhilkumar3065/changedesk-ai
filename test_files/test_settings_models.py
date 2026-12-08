from decimal import Decimal

from django.test import TestCase
from django.db import IntegrityError, transaction

from core.models import (
    Workspace,
    GitHubCredential,
    AIExecutionSettings,
    Mailbox,
    ChangeRequest,
    ChangePlan,
    AIRun,
)


class AgencySettingsModelTests(TestCase):

    def setUp(self):

        self.agency_a = Workspace.objects.create(
            name="Test Agency A",
            slug="test-agency-a"
        )

        self.agency_b = Workspace.objects.create(
            name="Test Agency B",
            slug="test-agency-b"
        )

    # Test 1: Default AI execution limits
    def test_default_execution_limits(self):

        settings = AIExecutionSettings.objects.create(
            workspace=self.agency_a
        )

        self.assertEqual(settings.max_tool_calls, 25)
        self.assertEqual(settings.max_ai_rounds, 15)
        self.assertEqual(settings.max_execution_seconds, 180)
        self.assertEqual(settings.max_output_tokens, 8192)
        self.assertEqual(
            settings.max_estimated_cost,
            Decimal("0.25")
        )
        self.assertEqual(settings.max_auto_fix_attempts, 1)
        self.assertEqual(
            settings.max_concurrent_runs_per_site,
            1
        )

    # Test 2: Independent agency settings
    def test_independent_agency_settings(self):

        settings_a = AIExecutionSettings.objects.create(
            workspace=self.agency_a
        )

        settings_b = AIExecutionSettings.objects.create(
            workspace=self.agency_b
        )

        settings_a.max_tool_calls = 40
        settings_a.save()

        settings_b.refresh_from_db()

        self.assertEqual(settings_a.max_tool_calls, 40)
        self.assertEqual(settings_b.max_tool_calls, 25)

    # Test 3: Prevent duplicate AI settings
    def test_duplicate_execution_settings(self):

        AIExecutionSettings.objects.create(
            workspace=self.agency_a
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                AIExecutionSettings.objects.create(
                    workspace=self.agency_a
                )

    # Test 4: Prevent duplicate GitHub configurations
    def test_duplicate_github_credentials(self):

        GitHubCredential.objects.create(
            workspace=self.agency_a,
            github_owner="test-owner",
            encrypted_token="test-placeholder"
        )

        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                GitHubCredential.objects.create(
                    workspace=self.agency_a,
                    github_owner="another-owner",
                    encrypted_token="test-placeholder"
                )

    # Test 5: Reject invalid execution limits
    def test_invalid_execution_limits(self):

        invalid_limits = [
            {"max_tool_calls": 0},
            {"max_ai_rounds": 0},
            {"max_execution_seconds": 0},
            {"max_output_tokens": 0},
            {"max_estimated_cost": Decimal("0.00")},
            {"max_auto_fix_attempts": 2},
            {"max_auto_fix_attempts": -1},
            {"max_concurrent_runs_per_site": 0},
        ]

        for limits in invalid_limits:

            with self.subTest(limits=limits):

                with self.assertRaises(IntegrityError):
                    with transaction.atomic():
                        AIExecutionSettings.objects.create(
                            workspace=self.agency_a,
                            **limits
                        )

    # Test 6: Verify new mailbox fields
    def test_mailbox_default_fields(self):

        mailbox = Mailbox.objects.create(
            workspace=self.agency_a,
            email_address="agency-a@example.com",
            credential_alias="test_mailbox"
        )

        self.assertEqual(
            mailbox.encrypted_app_password,
            ""
        )

        self.assertEqual(
            mailbox.connection_status,
            "not_tested"
        )

        self.assertIsNone(mailbox.last_tested_at)
        self.assertIsNotNone(mailbox.updated_at)

    # Test 7: Preserve historical execution limits
    def test_ai_run_limit_snapshot(self):

        settings = AIExecutionSettings.objects.create(
            workspace=self.agency_a
        )

        change_request = ChangeRequest.objects.create(
            workspace=self.agency_a,
            title="Update contact number",
            description="Update website contact number"
        )

        change_plan = ChangePlan.objects.create(
            workspace=self.agency_a,
            change_request=change_request,
            summary="Update contact information"
        )

        ai_run = AIRun.objects.create(
            workspace=self.agency_a,
            change_request=change_request,
            change_plan=change_plan,
            model_name="gemini-3.5-flash-lite",
            execution_limits={
                "max_tool_calls": settings.max_tool_calls
            }
        )

        settings.max_tool_calls = 40
        settings.save()

        ai_run.refresh_from_db()

        self.assertEqual(
            ai_run.execution_limits["max_tool_calls"],
            25
        )

        self.assertEqual(settings.max_tool_calls, 40)
        self.assertEqual(ai_run.ai_round_count, 0)
        self.assertEqual(ai_run.termination_reason, "")
