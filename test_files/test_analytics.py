from datetime import timedelta
from decimal import Decimal

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from core.models import (
    AIRun, ChangePlan, ChangeRequest, ClientSite, Deployment, Review, ToolCallLog, Workspace, WorkspaceMember,
)
from core.services.analytics_service import first_verified_deployments, workspace_analytics
from core.services.deployment_service import LIVE_AUDIT


class AnalyticsTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.workspace = Workspace.objects.create(name="Agency A", slug="agency-a")
        cls.other = Workspace.objects.create(name="Agency B", slug="agency-b")
        cls.users = {}
        for role in ("admin", "editor", "reviewer"):
            user = get_user_model().objects.create_user(username=f"analytics-{role}")
            WorkspaceMember.objects.create(workspace=cls.workspace, user=user, role=role)
            cls.users[role] = user
        for attr, name, workspace, active in (
            ("site", "Clinic", cls.workspace, True),
            ("inactive", "Gym", cls.workspace, False),
            ("zero", "Restaurant", cls.workspace, True),
            ("foreign", "Private Agency Site", cls.other, True),
        ):
            setattr(cls, attr, ClientSite.objects.create(
                workspace=workspace, site_name=name, site_slug=attr, github_repo=attr, github_owner="fixture",
                github_branch="main", live_url=f"https://example.test/{attr}/", is_active=active,
                created_by=cls.users["admin"],
            ))

    def setUp(self):
        self.now = timezone.now()
        self.path = reverse("analytics")

    def change(self, site, *, workspace=None, **kwargs):
        change = ChangeRequest.objects.create(workspace=workspace or self.workspace, site=site, **kwargs)
        ChangeRequest.objects.filter(pk=change.pk).update(created_at=self.now)
        return change

    def run_for(self, change, **kwargs):
        workspace = kwargs.pop("workspace", change.workspace)
        plan = kwargs.pop("change_plan", None)
        if plan is None:
            plan, _ = ChangePlan.objects.get_or_create(workspace=change.workspace, change_request=change, version_number=1)
        if "attempt_number" not in kwargs:
            kwargs["attempt_number"] = change.ai_runs.count() + 1
        return AIRun.objects.create(workspace=workspace, change_request=change, change_plan=plan, **kwargs)

    def deployment(self, change, hours, *, kind="deployment", status="live", audit=True, **evidence):
        run = self.run_for(change)
        deployed_at = self.now + timedelta(hours=hours)
        deployment = Deployment.objects.create(
            workspace=change.workspace, site=change.site, change_request=change, ai_run=run,
            approved_by=self.users["reviewer"], deployment_type=kind, status=status,
            deployed_at=deployed_at, deployed_commit_sha="a" * 40, live_url=change.site.live_url,
        )
        if audit:
            arguments = {
                "deployment_id": deployment.pk, "verified_at": deployed_at.isoformat(),
                "expected_merged_sha": deployment.deployed_commit_sha,
                "observed_publication_sha": deployment.deployed_commit_sha,
                "outcome": "live", "live_content": "exact_match", "publication_method": "workflow",
                "publication_status": "success",
                **evidence,
            }
            ToolCallLog.objects.create(
                workspace=change.workspace, ai_run=run, tool_name=LIVE_AUDIT, status="success", arguments=arguments,
            )
        return deployment

    def by_site(self, report):
        return {site["name"]: site for site in report["websites"]}

    def test_status_distribution_uses_all_choices_and_keeps_zero_and_inactive_sites(self):
        for status, _ in ChangeRequest.STATUS_CHOICES:
            self.change(self.site, status=status, title=status)
        draft = self.change(self.inactive, status="draft", source="health_scan")
        self.change(None, status="plan_pending")
        self.change(self.foreign, workspace=self.other, title="Other agency")
        deleted = self.change(self.site, title="Deleted")
        deleted.delete()

        report = workspace_analytics(self.workspace)
        overall = report["overall"]
        self.assertEqual(overall["total"], len(ChangeRequest.STATUS_CHOICES) + 2)
        self.assertEqual(sum(overall["statuses"].values()), overall["total"])
        self.assertEqual(len(report["status_distribution"]), len(ChangeRequest.STATUS_CHOICES))
        self.assertEqual(overall["statuses"]["draft"], 2)
        self.assertEqual(overall["statuses"]["plan_pending"], 2)
        self.assertEqual(overall["statuses"]["live"], 1)
        self.assertEqual(overall["statuses"]["rolled_back"], 1)
        self.assertEqual(overall["human_attention"], 4)
        self.assertEqual(overall["draft_and_pending"], 4)
        sites = self.by_site(report)
        self.assertEqual(sites["Unassigned"]["total"], 1)
        self.assertEqual(sites["Gym"]["statuses"]["draft"], 1)
        self.assertFalse(sites["Gym"]["is_active"])
        self.assertEqual(sites["Restaurant"]["total"], 0)
        self.assertEqual(sum(site["total"] for site in sites.values()), overall["total"])
        self.assertIn(draft.pk, {row["pk"] for row in report["costs"]})

    def test_empty_workspace(self):
        empty = Workspace.objects.create(name="Empty", slug="analytics-empty")
        report = workspace_analytics(empty)
        self.assertEqual(report["overall"]["total"], 0)
        self.assertTrue(all(count == 0 for _, count in report["status_distribution"]))
        self.assertIsNone(report["overall"]["average_live_time"])
        self.assertIsNone(report["overall"]["cost"])
        self.assertEqual(report["websites"], [])

    def test_timing_uses_first_verified_normal_publication_and_preserves_rollbacks(self):
        rolled_back = self.change(self.site, status="rolled_back")
        self.deployment(rolled_back, 1, audit=False)
        first = self.deployment(rolled_back, 3)
        self.deployment(rolled_back, 8)
        self.deployment(rolled_back, 10, kind="rollback")
        other = self.change(self.inactive, status="live")
        second = self.deployment(other, 7, publication_method="legacy", publication_status="built")

        unverified = self.change(self.site, status="live")
        self.deployment(unverified, -1)
        self.deployment(unverified, 2, kind="rollback")
        self.deployment(unverified, 3, status="pending")
        self.deployment(unverified, 4, status="failed")
        self.deployment(unverified, 5, observed_publication_sha="b" * 40)
        self.deployment(unverified, 6, verified_at="not a timestamp")
        self.deployment(unverified, 7, verified_at=(self.now + timedelta(hours=8)).isoformat())
        self.deployment(unverified, 8, live_content="unchecked")
        self.deployment(unverified, 9, publication_status="queued")
        foreign_audit = self.deployment(unverified, 10)
        ToolCallLog.objects.filter(ai_run=foreign_audit.ai_run).update(workspace=self.other)
        other_site_deployment = self.deployment(unverified, 11)
        Deployment.objects.filter(pk=other_site_deployment.pk).update(site=self.foreign)

        evidence = {row["pk"]: row["duration"] for row in first_verified_deployments(self.workspace)}
        self.assertEqual(evidence, {first.pk: timedelta(hours=3), second.pk: timedelta(hours=7)})
        report = workspace_analytics(self.workspace)
        self.assertEqual(report["overall"]["live_count"], 2)
        self.assertEqual(report["overall"]["average_live_time"], timedelta(hours=5))
        websites = self.by_site(report)
        self.assertEqual(websites["Clinic"]["average_live_time"], timedelta(hours=3))
        self.assertEqual(websites["Gym"]["average_live_time"], timedelta(hours=7))
        self.assertIsNone(websites["Restaurant"]["average_live_time"])

    def test_send_back_decisions_and_distinct_history_are_independent_of_current_status(self):
        rolled_back = self.change(self.site, status="rolled_back", retry_count=2)
        approved = self.change(self.inactive, status="approved", retry_count=1)
        current = self.change(self.site, status="sent_back")
        for change in (rolled_back, rolled_back, approved):
            Review.objects.create(
                workspace=self.workspace, change_request=change, ai_run=self.run_for(change),
                decision="sent_back", reviewer=self.users["reviewer"],
            )
        Review.objects.create(
            workspace=self.workspace, change_request=current, ai_run=self.run_for(current),
            decision="approved", reviewer=self.users["reviewer"],
        )
        Review.objects.create(
            workspace=self.workspace, change_request=current, ai_run=self.run_for(approved),
            decision="sent_back", reviewer=self.users["reviewer"],
        )
        report = workspace_analytics(self.workspace)
        overall = report["overall"]
        self.assertEqual((overall["sent_back_requests"], overall["send_back_decisions"], overall["retries"]), (2, 3, 3))
        self.assertEqual(overall["statuses"]["sent_back"], 1)
        clinic = self.by_site(report)["Clinic"]
        self.assertEqual((clinic["sent_back_requests"], clinic["send_back_decisions"], clinic["retries"]), (1, 2, 2))

    def test_costs_use_cumulative_run_estimates_and_track_missing_usage(self):
        first = self.change(self.site, status="rolled_back")
        self.run_for(first, estimated_cost=Decimal("0.000007"), status="completed", auto_fix_attempted=True)
        self.run_for(first, estimated_cost=Decimal("0.000012"), status="failed", attempt_number=2)
        self.run_for(first, estimated_cost=None, status="failed", attempt_number=3)
        self.run_for(first, estimated_cost=Decimal("99"), workspace=self.other, attempt_number=4)
        missing = self.change(self.site)
        self.run_for(missing, estimated_cost=Decimal("0"), status="pending")
        null_cost = self.change(self.site)
        self.run_for(null_cost, estimated_cost=None, input_tokens=50, status="failed")
        zero = self.change(self.inactive)
        self.run_for(zero, estimated_cost=Decimal("0"), total_tokens=1)
        no_execution = self.change(None)
        other = self.change(self.inactive)
        self.run_for(other, estimated_cost=Decimal("0.000014"), status="needs_human")

        report = workspace_analytics(self.workspace)
        rows = {row["pk"]: row for row in report["costs"]}
        self.assertEqual((rows[first.pk]["runs"], rows[first.pk]["costed_runs"]), (3, 2))
        self.assertEqual(rows[first.pk]["cost"], Decimal("0.000019"))
        self.assertTrue(rows[first.pk]["partial"])
        self.assertIsNone(rows[missing.pk]["cost"])
        self.assertIsNone(rows[null_cost.pk]["cost"])
        self.assertEqual(rows[zero.pk]["cost"], Decimal("0.000000"))
        self.assertEqual(rows[no_execution.pk]["runs"], 0)
        self.assertEqual(report["overall"]["cost"], Decimal("0.000033"))
        self.assertEqual(report["overall"]["average_cost"], Decimal("0.000011"))
        self.assertEqual(self.by_site(report)["Gym"]["cost"], Decimal("0.000014"))

    def test_role_access_is_read_only_and_inactive_membership_is_rejected(self):
        self.assertRedirects(self.client.get(self.path), f"/login/?next={self.path}")
        for role, user in self.users.items():
            with self.subTest(role=role):
                self.client.force_login(user)
                self.assertContains(self.client.get(self.path), 'aria-current="page"')
                self.assertContains(self.client.get(reverse("home")), self.path)
                self.assertEqual(self.client.post(self.path).status_code, 405)
        WorkspaceMember.objects.filter(user=self.users["reviewer"]).update(is_active=False)
        self.assertEqual(self.client.get(self.path).status_code, 403)

    def test_frontend_escapes_names_and_titles_and_ignores_foreign_scope_parameters(self):
        ClientSite.objects.filter(pk=self.site.pk).update(site_name="<script>site()</script>")
        local = self.change(self.site, title="<script>request()</script>")
        foreign = self.change(self.foreign, workspace=self.other, title="Other agency secret")
        self.run_for(foreign, estimated_cost=Decimal("987.654321"))
        inconsistent = self.change(self.foreign, title="Inconsistent site")
        self.run_for(inconsistent, estimated_cost=Decimal("765.432100"))
        self.client.force_login(self.users["editor"])
        session = self.client.session
        session["active_workspace_id"] = self.other.pk
        session.save()
        response = self.client.get(self.path, {"workspace_id": self.other.pk})
        for value in ("&lt;script&gt;site()&lt;/script&gt;", "&lt;script&gt;request()&lt;/script&gt;",
                      "Unassigned", "No verified deployments", reverse("request_detail", args=[local.pk])):
            self.assertContains(response, value)
        for value in ("<script", "Other agency secret", self.foreign.site_name, "987.654321", "765.432100",
                      reverse("request_detail", args=[inconsistent.pk])):
            self.assertNotContains(response, value)
