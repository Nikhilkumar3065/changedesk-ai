import hashlib
import secrets

from datetime import timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.models import User
from django.core.mail import send_mail
from django.db import transaction, IntegrityError
from django.shortcuts import render, redirect
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods

from .forms import (
    InvitationForm,
    InvitationSignupForm,
)

from .models import (
    Workspace,
    WorkspaceMember,
    Invitation,
)

from .permissions import permission_required


# ==========================================
# Generate Invitation Token Hash
# ==========================================

def hash_token(token):

    return hashlib.sha256(
        token.encode('utf-8')
    ).hexdigest()


# ==========================================
# Team Management and Invitations
# ==========================================

@permission_required('invite_members')
@never_cache
@require_http_methods(['GET', 'POST'])
def team_members(request):

    workspace = request.workspace

    invitation_link = None

    if request.method == 'POST':

        form = InvitationForm(request.POST)

        if form.is_valid():

            email = form.cleaned_data['email']

            role = form.cleaned_data['role']

            send_invite_email = form.cleaned_data[
                'send_email'
            ]

            invitation = None

            with transaction.atomic():

                Workspace.objects.select_for_update().get(
                    pk=workspace.pk
                )

                existing_member = (
                    WorkspaceMember.objects.filter(
                        workspace=workspace,
                        user__email__iexact=email
                    ).exists()
                )

                if existing_member:

                    form.add_error(
                        'email',
                        'This user already belongs to your agency.'
                    )

                else:

                    # Cancel older pending invitations

                    Invitation.objects.filter(
                        workspace=workspace,
                        email__iexact=email,
                        status='pending'
                    ).update(
                        status='cancelled'
                    )

                    # Generate secure random token

                    raw_token = secrets.token_urlsafe(32)

                    invitation = Invitation.objects.create(
                        workspace=workspace,
                        email=email,
                        role=role,
                        token_hash=hash_token(raw_token),
                        invited_by=request.user,
                        status='pending',
                        expires_at=(
                            timezone.now()
                            + timedelta(hours=48)
                        )
                    )

            if invitation:

                invitation_link = request.build_absolute_uri(
                    reverse(
                        'accept_invitation',
                        kwargs={
                            'token': raw_token
                        }
                    )
                )

                messages.success(
                    request,
                    'Invitation created successfully.'
                )

                # Optional email delivery

                if send_invite_email:

                    try:

                        sent = send_mail(
                            subject=(
                                f"Join {workspace.name} "
                                f"on ChangeDesk AI"
                            ),
                            message=(
                                f"Hello,\n\n"
                                f"You have been invited to join "
                                f"{workspace.name} as a "
                                f"{invitation.get_role_display()}.\n\n"
                                f"Accept your invitation:\n"
                                f"{invitation_link}\n\n"
                                f"This link expires in 48 hours.\n\n"
                                f"Regards,\n"
                                f"ChangeDesk AI"
                            ),
                            from_email=settings.DEFAULT_FROM_EMAIL,
                            recipient_list=[email],
                            fail_silently=False
                        )

                        if sent:

                            messages.success(
                                request,
                                'Invitation email sent successfully.'
                            )

                        else:

                            messages.warning(
                                request,
                                'Email was not sent. Copy the invitation link.'
                            )

                    except Exception:

                        messages.warning(
                            request,
                            'Email delivery failed. '
                            'You can still copy the invitation link.'
                        )

                form = InvitationForm()

    else:

        form = InvitationForm()

    # Expire old invitations

    Invitation.objects.filter(
        workspace=workspace,
        status='pending',
        expires_at__lte=timezone.now()
    ).update(
        status='expired'
    )

    members = WorkspaceMember.objects.filter(
        workspace=workspace
    ).select_related(
        'user'
    ).order_by('joined_at')

    invitations = Invitation.objects.filter(
        workspace=workspace
    ).order_by('-created_at')

    response = render(
        request,
        'core/team_members.html',
        {
            'workspace': workspace,
            'membership': request.membership,
            'form': form,
            'members': members,
            'invitations': invitations,
            'invitation_link': invitation_link,
        }
    )

    response['Referrer-Policy'] = 'same-origin'

    return response


# ==========================================
# Accept Invitation
# ==========================================

@never_cache
@require_http_methods(['GET', 'POST'])
def accept_invitation(request, token):

    token_hash = hash_token(token)

    invitation = Invitation.objects.filter(
        token_hash=token_hash,
        status='pending',
        expires_at__gt=timezone.now()
    ).select_related('workspace').first()

    if invitation is None:

        response = render(
            request,
            'core/accept_invitation.html',
            {
                'invalid_invitation': True
            },
            status=400
        )

        response['Referrer-Policy'] = 'same-origin'

        return response

    form = InvitationSignupForm(
        request.POST if request.method == 'POST' else None
    )

    existing_account = User.objects.filter(
        email__iexact=invitation.email
    ).exists()

    error = None

    if request.method == 'POST':

        try:

            with transaction.atomic():

                locked_invitation = (
                    Invitation.objects.select_for_update()
                    .select_related('workspace')
                    .get(pk=invitation.pk)
                )

                if (
                    locked_invitation.status != 'pending'
                    or locked_invitation.expires_at
                    <= timezone.now()
                ):

                    error = 'This invitation is no longer valid.'

                else:

                    user = None

                    if request.user.is_authenticated:

                        if (
                            request.user.email.strip().lower()
                            != locked_invitation.email.lower()
                        ):

                            error = (
                                'Please sign in using the email '
                                'address associated with this invitation.'
                            )

                        else:

                            user = request.user

                    elif User.objects.filter(
                        email__iexact=locked_invitation.email
                    ).exists():

                        error = (
                            'An account already exists for this email. '
                            'Please sign in and reopen the invitation.'
                        )

                    elif form.is_valid():

                        user = form.save(commit=False)

                        user.email = locked_invitation.email

                        user.save()

                    if user is not None:

                        membership, created = (
                            WorkspaceMember.objects.get_or_create(
                                workspace=locked_invitation.workspace,
                                user=user,
                                defaults={
                                    'role': locked_invitation.role,
                                    'is_active': True
                                }
                            )
                        )

                        if not membership.is_active:

                            error = (
                                'Your membership is inactive. '
                                'Contact your agency administrator.'
                            )

                        else:

                            locked_invitation.status = 'accepted'

                            locked_invitation.accepted_at = (
                                timezone.now()
                            )

                            locked_invitation.save(
                                update_fields=[
                                    'status',
                                    'accepted_at'
                                ]
                            )

            if user is not None and error is None:

                if not request.user.is_authenticated:

                    login(request, user)

                request.session['active_workspace_id'] = (
                    locked_invitation.workspace_id
                )

                return redirect('home')

        except IntegrityError:

            error = (
                'Unable to accept invitation. '
                'Please check your username and try again.'
            )

    response = render(
        request,
        'core/accept_invitation.html',
        {
            'invitation': invitation,
            'form': form,
            'existing_account': existing_account,
            'error': error,
        }
    )

    response['Referrer-Policy'] = 'same-origin'

    return response