from types import SimpleNamespace

from django.test import SimpleTestCase

from core.permissions import has_permission


class PermissionMatrixTests(SimpleTestCase):
    def test_role_permissions_and_invalid_memberships(self):
        cases = (
            ('admin', 'manage_sites', True),
            ('admin', 'invite_members', True),
            ('admin', 'manage_members', True),
            ('admin', 'approve_plan', False),
            ('admin', 'approve_deployment', False),
            ('editor', 'create_request', True),
            ('editor', 'approve_plan', True),
            ('editor', 'run_ai', True),
            ('editor', 'manage_sites', False),
            ('editor', 'approve_deployment', False),
            ('reviewer', 'review_changes', True),
            ('reviewer', 'approve_deployment', True),
            ('reviewer', 'send_back_changes', True),
            ('reviewer', 'rollback_changes', True),
            ('reviewer', 'run_ai', False),
            ('reviewer', 'invite_members', False),
            ('unknown', 'view_dashboard', False),
        )
        for role, permission, expected in cases:
            with self.subTest(role=role, permission=permission):
                member = SimpleNamespace(role=role, is_active=True)
                self.assertIs(has_permission(member, permission), expected)

        self.assertFalse(has_permission(SimpleNamespace(role="admin", is_active=False), "manage_sites"))
        self.assertFalse(has_permission(None, "view_dashboard"))
