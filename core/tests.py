from datetime import timedelta
from urllib.parse import urlparse

from django.contrib.auth.models import User
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import (
    Workspace,
    WorkspaceMember,
    ClientSite,
    Invitation,
)

from .team_views import hash_token


class WorkspaceSecurityTests(TestCase):

    def setUp(self):

        # Create two independent test agencies

        self.workspace_a = Workspace.objects.create(
            name='Test Agency A',
            slug='test-agency-a'
        )

        self.workspace_b = Workspace.objects.create(
            name='Test Agency B',
            slug='test-agency-b'
        )

        # Create test users

        self.admin_a = User.objects.create_user(
            username='test_admin_a',
            email='admin-a@example.com'
        )

        self.admin_b = User.objects.create_user(
            username='test_admin_b',
            email='admin-b@example.com'
        )

        self.editor_a = User.objects.create_user(
            username='test_editor_a',
            email='editor-a@example.com'
        )

        self.reviewer_a = User.objects.create_user(
            username='test_reviewer_a',
            email='reviewer-a@example.com'
        )

        self.outside_user = User.objects.create_user(
            username='outside_user'
        )

        # Assign workspace memberships

        WorkspaceMember.objects.create(
            workspace=self.workspace_a,
            user=self.admin_a,
            role='admin'
        )

        WorkspaceMember.objects.create(
            workspace=self.workspace_b,
            user=self.admin_b,
            role='admin'
        )

        WorkspaceMember.objects.create(
            workspace=self.workspace_a,
            user=self.editor_a,
            role='editor'
        )

        WorkspaceMember.objects.create(
            workspace=self.workspace_a,
            user=self.reviewer_a,
            role='reviewer'
        )

        # Configure repository permissions for test IDs

        configuration = override_settings(

            DEMO_GITHUB_OWNER='testowner',

            DEMO_SITE_REPOSITORIES={
                self.workspace_a.id: [
                    'careplus-clinic',
                    'fitzone-gym',
                ],
                self.workspace_b.id: [
                    'spice-garden-restaurant',
                ],
            }

        )

        configuration.enable()

        self.addCleanup(configuration.disable)

        # Create agency A website

        self.site_a = ClientSite.objects.create(
            workspace=self.workspace_a,
            client_name='CarePlus Clinic',
            client_email='careplus@example.com',
            site_name='CarePlus Clinic',
            site_slug='careplus-test',
            github_owner='testowner',
            github_repo='careplus-clinic',
            github_branch='main',
            live_url=(
                'https://testowner.github.io/careplus-clinic/'
            ),
            created_by=self.admin_a
        )

        # Create agency B website

        self.site_b = ClientSite.objects.create(
            workspace=self.workspace_b,
            client_name='Spice Garden Restaurant',
            client_email='spicegarden@example.com',
            site_name='Spice Garden Restaurant',
            site_slug='spicegarden-test',
            github_owner='testowner',
            github_repo='spice-garden-restaurant',
            github_branch='main',
            live_url=(
                'https://testowner.github.io/'
                'spice-garden-restaurant/'
            ),
            created_by=self.admin_b
        )


    # ==========================================
    # Test 1: Unauthenticated dashboard access
    # ==========================================

    def test_unauthenticated_dashboard(self):

        response = self.client.get(
            reverse('home')
        )

        self.assertEqual(response.status_code, 302)

        self.assertIn('/login/', response.url)


    # ==========================================
    # Test 2: User without workspace
    # ==========================================

    def test_user_without_workspace(self):

        self.client.force_login(self.outside_user)

        response = self.client.get(
            reverse('home')
        )

        self.assertEqual(response.status_code, 403)


    # ==========================================
    # Test 3: Agency A website isolation
    # ==========================================

    def test_agency_a_site_isolation(self):

        self.client.force_login(self.admin_a)

        response = self.client.get(
            reverse('client_sites')
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            'CarePlus Clinic'
        )

        self.assertNotContains(
            response,
            'Spice Garden Restaurant'
        )


    # ==========================================
    # Test 4: Agency B website isolation
    # ==========================================

    def test_agency_b_site_isolation(self):

        self.client.force_login(self.admin_b)

        response = self.client.get(
            reverse('client_sites')
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            'Spice Garden Restaurant'
        )

        self.assertNotContains(
            response,
            'CarePlus Clinic'
        )


    # ==========================================
    # Test 5: Cross-workspace editing
    # ==========================================

    def test_cross_workspace_edit_get(self):

        self.client.force_login(self.admin_a)

        response = self.client.get(
            reverse(
                'edit_site',
                args=[self.site_b.id]
            )
        )

        self.assertEqual(response.status_code, 404)


    # ==========================================
    # Test 6: Cross-workspace modification
    # ==========================================

    def test_cross_workspace_edit_post(self):

        self.client.force_login(self.admin_a)

        response = self.client.post(
            reverse(
                'edit_site',
                args=[self.site_b.id]
            ),
            {
                'client_name': 'Unauthorized Change',
                'site_name': 'Unauthorized Change',
            }
        )

        self.assertEqual(response.status_code, 404)

        self.site_b.refresh_from_db()

        self.assertEqual(
            self.site_b.site_name,
            'Spice Garden Restaurant'
        )


    # ==========================================
    # Test 7: Unauthorized repository
    # ==========================================

    def test_unauthorized_repository(self):

        self.client.force_login(self.admin_a)

        before_count = ClientSite.objects.count()

        response = self.client.post(
            reverse('add_site'),
            {
                'client_name': 'Unauthorized Client',
                'client_email': 'client@example.com',
                'site_name': 'Unauthorized Website',
                'github_repo': 'spice-garden-restaurant',
                'github_branch': 'main',
                'live_url': (
                    'https://testowner.github.io/'
                    'spice-garden-restaurant/'
                ),
            }
        )

        self.assertEqual(response.status_code, 200)

        self.assertTrue(
            response.context['form'].errors
        )

        self.assertEqual(
            ClientSite.objects.count(),
            before_count
        )


    # ==========================================
    # Test 8: Editor can view websites
    # ==========================================

    def test_editor_can_view_sites(self):

        self.client.force_login(self.editor_a)

        response = self.client.get(
            reverse('client_sites')
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            'CarePlus Clinic'
        )

        self.assertNotContains(
            response,
            'Spice Garden Restaurant'
        )


    # ==========================================
    # Test 9: Reviewer can view websites
    # ==========================================

    def test_reviewer_can_view_sites(self):

        self.client.force_login(self.reviewer_a)

        response = self.client.get(
            reverse('client_sites')
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            'CarePlus Clinic'
        )

        self.assertNotContains(
            response,
            'Spice Garden Restaurant'
        )


    # ==========================================
    # Test 10: Editor cannot add or edit sites
    # ==========================================

    def test_editor_cannot_manage_sites(self):

        self.client.force_login(self.editor_a)

        urls = [
            reverse('add_site'),
            reverse('edit_site', args=[self.site_a.id]),
        ]

        for url in urls:

            response = self.client.get(url)

            self.assertEqual(response.status_code, 403)

            response = self.client.post(url, {})

            self.assertEqual(response.status_code, 403)


    # ==========================================
    # Test 11: Reviewer cannot manage sites
    # ==========================================

    def test_reviewer_cannot_manage_sites(self):

        self.client.force_login(self.reviewer_a)

        urls = [
            reverse('add_site'),
            reverse('edit_site', args=[self.site_a.id]),
        ]

        for url in urls:

            response = self.client.get(url)

            self.assertEqual(response.status_code, 403)

            response = self.client.post(url, {})

            self.assertEqual(response.status_code, 403)


    # ==========================================
    # Test 12: Unauthorized team access
    # ==========================================

    def test_unauthorized_team_access(self):

        for user in [self.editor_a, self.reviewer_a]:

            self.client.force_login(user)

            response = self.client.get(
                reverse('team_members')
            )

            self.assertEqual(response.status_code, 403)

            response = self.client.post(
                reverse('team_members'),
                {
                    'email': 'new@example.com',
                    'role': 'admin',
                }
            )

            self.assertEqual(response.status_code, 403)

            self.client.logout()

        self.assertEqual(
            Invitation.objects.count(),
            0
        )


    # ==========================================
    # Test 13: Workspace session manipulation
    # ==========================================

    def test_workspace_session_manipulation(self):

        self.client.force_login(self.admin_a)

        session = self.client.session

        session['active_workspace_id'] = (
            self.workspace_b.id
        )

        session.save()

        response = self.client.get(
            reverse('client_sites')
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            'CarePlus Clinic'
        )

        self.assertNotContains(
            response,
            'Spice Garden Restaurant'
        )

        self.assertEqual(
            self.client.session['active_workspace_id'],
            self.workspace_a.id
        )


    # ==========================================
    # Test 14: Inactive membership
    # ==========================================

    def test_inactive_membership(self):

        WorkspaceMember.objects.filter(
            user=self.editor_a
        ).update(
            is_active=False
        )

        self.client.force_login(self.editor_a)

        response = self.client.get(
            reverse('home')
        )

        self.assertEqual(response.status_code, 403)


    # ==========================================
    # Test 15: Invitation creation
    # ==========================================

    def test_invitation_creation(self):

        self.client.force_login(self.admin_a)

        response = self.client.post(
            reverse('team_members'),
            {
                'email': 'new-editor@example.com',
                'role': 'editor',
            }
        )

        self.assertEqual(response.status_code, 200)

        invitation = Invitation.objects.get(
            email='new-editor@example.com'
        )

        self.assertEqual(invitation.role, 'editor')

        self.assertEqual(
            invitation.workspace_id,
            self.workspace_a.id
        )

        self.assertEqual(
            invitation.status,
            'pending'
        )

        invitation_link = (
            response.context['invitation_link']
        )

        raw_token = urlparse(
            invitation_link
        ).path.strip('/').split('/')[-1]

        self.assertEqual(
            invitation.token_hash,
            hash_token(raw_token)
        )

        self.assertNotEqual(
            invitation.token_hash,
            raw_token
        )


    # ==========================================
    # Test 16: Correct invitation role and reuse
    # ==========================================

    def test_invitation_acceptance(self):

        token = 'sample-test-invitation-token'

        Invitation.objects.create(
            workspace=self.workspace_a,
            email='new-reviewer@example.com',
            role='reviewer',
            token_hash=hash_token(token),
            invited_by=self.admin_a,
            expires_at=(
                timezone.now() + timedelta(hours=48)
            )
        )

        invited_user = User.objects.create_user(
            username='new_reviewer',
            email='new-reviewer@example.com'
        )

        invited_client = Client()

        invited_client.force_login(invited_user)

        invitation_url = reverse(
            'accept_invitation',
            args=[token]
        )

        response = invited_client.post(
            invitation_url
        )

        self.assertRedirects(
            response,
            reverse('home')
        )

        membership = WorkspaceMember.objects.get(
            user=invited_user
        )

        self.assertEqual(
            membership.role,
            'reviewer'
        )

        self.assertEqual(
            membership.workspace_id,
            self.workspace_a.id
        )

        self.assertEqual(
            Workspace.objects.count(),
            2
        )

        invitation = Invitation.objects.get(
            token_hash=hash_token(token)
        )

        self.assertEqual(
            invitation.status,
            'accepted'
        )

        # Accepted invitation must not work again

        response = invited_client.post(
            invitation_url
        )

        self.assertEqual(response.status_code, 400)


    # ==========================================
    # Test 17: Expired invitation
    # ==========================================

    def test_expired_invitation(self):

        token = 'expired-invitation-token'

        Invitation.objects.create(
            workspace=self.workspace_a,
            email='expired@example.com',
            role='editor',
            token_hash=hash_token(token),
            invited_by=self.admin_a,
            expires_at=(
                timezone.now() - timedelta(hours=1)
            )
        )

        response = self.client.get(
            reverse(
                'accept_invitation',
                args=[token]
            )
        )

        self.assertEqual(response.status_code, 400)


    # ==========================================
    # Test 18: Invitation email mismatch
    # ==========================================

    def test_invitation_email_mismatch(self):

        token = 'email-mismatch-token'

        invitation = Invitation.objects.create(
            workspace=self.workspace_a,
            email='another-user@example.com',
            role='reviewer',
            token_hash=hash_token(token),
            invited_by=self.admin_a,
            expires_at=(
                timezone.now() + timedelta(hours=48)
            )
        )

        self.client.force_login(self.admin_b)

        response = self.client.post(
            reverse(
                'accept_invitation',
                args=[token]
            )
        )

        self.assertEqual(response.status_code, 200)

        invitation.refresh_from_db()

        self.assertEqual(
            invitation.status,
            'pending'
        )

        self.assertFalse(
            WorkspaceMember.objects.filter(
                workspace=self.workspace_a,
                user=self.admin_b
            ).exists()
        )