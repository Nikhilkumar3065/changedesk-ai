from uuid import uuid4

from django.shortcuts import render, redirect
from django.contrib.auth import login
from django.db import transaction
from django.utils.text import slugify

from .forms import SignupForm

from .models import (
    Workspace,
    WorkspaceMember,
    ClientSite,
    ChangeRequest,
)

from .permissions import permission_required


# ==========================================
# User Signup
# ==========================================

def signup(request):

    if request.user.is_authenticated:

        return redirect('home')

    if request.method == 'POST':

        form = SignupForm(request.POST)

        if form.is_valid():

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