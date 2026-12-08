from uuid import uuid4

from django.shortcuts import render, redirect
from django.contrib.auth import login
from django.db import IntegrityError, transaction
from django.utils.text import slugify
from django.views.decorators.http import require_GET

from .forms import SignupForm

from .models import (
    Workspace,
    WorkspaceMember,
    ClientSite,
    ChangeRequest,
)

from .permissions import has_permission, permission_required
from .services.analytics_service import workspace_analytics


# ==========================================
# User Signup
# ==========================================

def signup(request):

    if request.user.is_authenticated:

        return redirect('home')

    if request.method == 'POST':

        form = SignupForm(request.POST)

        if form.is_valid():

            try:
                with transaction.atomic():

                    user = form.save(commit=False)

                    user.email = form.cleaned_data[
                        'email'
                    ]

                    user.save()

                    workspace_name = form.cleaned_data[
                        'workspace_name'
                    ]

                    slug = (
                        slugify(workspace_name)[:140]
                        or 'agency'
                    )

                    workspace = Workspace.objects.create(
                        name=workspace_name,
                        slug=f"{slug}-{uuid4().hex}"
                    )

                    WorkspaceMember.objects.create(
                        workspace=workspace,
                        user=user,
                        role='admin'
                    )

            except IntegrityError:
                form.add_error(None, "The agency could not be created. Check your details and try again.")
            else:
                login(request, user)

                request.session['active_workspace_id'] = (
                    workspace.id
                )

                return redirect('home')

    else:

        form = SignupForm()

    return render(
        request,
        'core/signup.html',
        {
            'form': form
        }
    )


# ==========================================
# Protected Dashboard
# ==========================================

@permission_required('view_dashboard')
def home(request):

    membership = request.membership

    workspace = request.workspace

    sites = ClientSite.objects.filter(
        workspace=workspace,
        is_active=True
    )

    change_requests = ChangeRequest.objects.filter(
        workspace=workspace
    )

    context = {

        'membership': membership,

        'workspace': workspace,

        'total_sites': sites.count(),

        'total_requests': change_requests.count(),

        'pending_reviews': change_requests.filter(
            status='needs_human_review'
        ).count(),

        'live_changes': change_requests.filter(
            status='live'
        ).count(),

    }

    return render(
        request,
        'core/home.html',
        context
    )


def _display_duration(duration):
    if duration is None:
        return None
    hours, remainder = divmod(round(duration.total_seconds()), 3600)
    minutes, seconds = divmod(remainder, 60)
    days, hours = divmod(hours, 24)
    if days:
        return f"{days}d {hours}h {minutes}m"
    if hours:
        return f"{hours}h {minutes}m {seconds}s"
    return f"{minutes}m {seconds}s"


@permission_required('view_reports')
@require_GET
def analytics(request):
    report = workspace_analytics(request.workspace)
    for summary in (report["overall"], *report["websites"]):
        summary["live_duration"] = _display_duration(summary["average_live_time"])
    return render(request, 'core/analytics.html', {
        **report,
        'membership': request.membership,
        'workspace': request.workspace,
        'can_view_requests': has_permission(request.membership, 'view_requests'),
    })
