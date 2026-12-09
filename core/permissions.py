from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.shortcuts import get_object_or_404

from .models import ChangeRequest, WorkspaceMember


# ==========================================
# Role Permissions
# ==========================================

ROLE_PERMISSIONS = {

    'admin': {
        'view_dashboard',
        'view_sites',
        'manage_sites',
        'manage_members',
        'invite_members',
        'manage_mailbox',
        'view_requests',
        'view_reports',
        'run_health_scan',
         'manage_settings',
    },

    'editor': {
        'view_dashboard',
        'view_sites',
        'view_requests',
        'create_request',
        'approve_plan',
        'run_ai',
        'manage_health_drafts',
        'view_reports',
        'run_health_scan',
    },

    'reviewer': {
        'view_dashboard',
        'view_sites',
        'view_requests',
        'review_changes',
        'approve_deployment',
        'send_back_changes',
        'rollback_changes',
        'view_reports',
    },

}


# ==========================================
# Get Active Workspace Membership
# ==========================================

def get_active_membership(request):

    if not request.user.is_authenticated:
        return None

    memberships = WorkspaceMember.objects.filter(
        user=request.user,
        is_active=True
    ).select_related('workspace')

    workspace_id = request.session.get(
        'active_workspace_id'
    )

    if workspace_id is not None:

        membership = memberships.filter(
            workspace_id=workspace_id
        ).first()

        if membership:

            return membership

        # Remove invalid or unauthorized workspace

        request.session.pop(
            'active_workspace_id',
            None
        )

    membership = memberships.order_by('id').first()

    if membership:

        request.session['active_workspace_id'] = (
            membership.workspace_id
        )

    return membership


# ==========================================
# Get Current Workspace
# ==========================================

def get_current_workspace(request):

    membership = get_active_membership(request)

    if membership is None:

        raise PermissionDenied(
            "No active workspace membership."
        )

    return membership.workspace


# ==========================================
# Check User Permission
# ==========================================

def has_permission(membership, permission):

    if membership is None:

        return False

    if not membership.is_active:

        return False

    permissions = ROLE_PERMISSIONS.get(
        membership.role,
        set()
    )

    return permission in permissions


def report_navigation(request):
    membership = getattr(request, 'membership', None)
    return {
        'can_view_reports': has_permission(membership, 'view_reports'),
        'can_view_requests': has_permission(membership, 'view_requests'),
    }


def scoped_change_requests(workspace):
    return ChangeRequest.objects.filter(
        Q(site__workspace=workspace) | (Q(site__isnull=True) & ~Q(source="health_scan")),
        workspace=workspace,
    )


# ==========================================
# Permission Required Decorator
# ==========================================

def permission_required(permission):

    def decorator(view_function):

        @login_required
        @wraps(view_function)
        def wrapped_view(request, *args, **kwargs):

            membership = get_active_membership(
                request
            )

            if membership is None:

                raise PermissionDenied(
                    "No active workspace assigned."
                )

            if not has_permission(
                membership,
                permission
            ):

                raise PermissionDenied(
                    "You do not have permission "
                    "to perform this action."
                )

            request.membership = membership

            request.workspace = membership.workspace

            return view_function(
                request,
                *args,
                **kwargs
            )

        return wrapped_view

    return decorator


# ==========================================
# Workspace Scoped QuerySet
# ==========================================

def workspace_queryset(request, model):

    workspace = get_current_workspace(request)

    return model.objects.filter(
        workspace=workspace
    )


# ==========================================
# Secure Workspace Object Retrieval
# ==========================================

def get_workspace_object(request, model, **filters):

    queryset = workspace_queryset(
        request,
        model
    )

    return get_object_or_404(
        queryset,
        **filters
    )
