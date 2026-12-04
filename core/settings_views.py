import imaplib
import smtplib
import ssl

import requests

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.debug import (
    sensitive_post_parameters,
    sensitive_variables,
)
from django.views.decorators.http import require_http_methods

from .encryption import (
    CredentialEncryptionError,
    decrypt_credential,
    encrypt_credential,
)

from .models import (
    AIExecutionSettings,
    CredentialConnectionStatus,
    GitHubCredential,
    Mailbox,
    Workspace,
)

from .permissions import permission_required

from .settings_forms import (
    AIExecutionSettingsForm,
    GitHubSettingsForm,
    GmailSettingsForm,
)


# ==========================================
# Get Current Workspace Mailbox
# ==========================================

def current_mailbox(workspace):

    return Mailbox.objects.filter(
        workspace=workspace,
        is_active=True
    ).order_by('pk').first()


# ==========================================
# Save GitHub Configuration
# ==========================================

@sensitive_variables()
def save_github(workspace, form):

    owner = form.cleaned_data['github_owner']

    token = form.cleaned_data['github_token']

    with transaction.atomic():

        Workspace.objects.select_for_update().get(
            pk=workspace.pk
        )

        credential = GitHubCredential.objects.filter(
            workspace=workspace
        ).first()

        if not token and (
            not credential
            or not credential.encrypted_token
            or credential.github_owner.lower() != owner.lower()
        ):

            form.add_error(
                'github_token',
                'Enter a token for this owner.'
            )

            return False

        if credential is None:

            credential = GitHubCredential(
                workspace=workspace
            )

        changed = (
            bool(token)
            or credential.github_owner.lower() != owner.lower()
        )

        credential.github_owner = owner

        credential.is_active = True

        if token:

            credential.encrypted_token = (
                encrypt_credential(token)
            )

        if changed:

            credential.connection_status = (
                CredentialConnectionStatus.NOT_TESTED
            )

            credential.last_tested_at = None

        credential.save()

    return True


# ==========================================
# Save Gmail Configuration
# ==========================================

@sensitive_variables()
def save_gmail(workspace, form):

    email = form.cleaned_data['email_address']

    password = form.cleaned_data['app_password']

    with transaction.atomic():

        Workspace.objects.select_for_update().get(
            pk=workspace.pk
        )

        mailbox = current_mailbox(workspace)

        if not password and (
            not mailbox
            or not mailbox.encrypted_app_password
            or mailbox.email_address.lower() != email
        ):

            form.add_error(
                'app_password',
                'Enter an application password for this inbox.'
            )

            return False

        if Mailbox.objects.filter(
            email_address__iexact=email
        ).exclude(
            pk=mailbox.pk if mailbox else None
        ).exists():

            form.add_error(
                'email_address',
                'This inbox is unavailable. Choose a different inbox.'
            )

            return False

        if mailbox is None:

            mailbox = Mailbox(
                workspace=workspace,
                credential_alias='agency_gmail'
            )

        elif mailbox.email_address.lower() != email:

            # Protect existing client email history.

            if (
                mailbox.email_threads.exists()
                or mailbox.email_messages.exists()
            ):

                form.add_error(
                    'email_address',
                    'An inbox with message history cannot be replaced here.'
                )

                return False

            mailbox.last_uid = 0

            mailbox.uid_validity = 0

            mailbox.last_synced_at = None

        changed = (
            bool(password)
            or mailbox.email_address.lower() != email
        )

        mailbox.email_address = email

        mailbox.smtp_host = 'smtp.gmail.com'

        mailbox.smtp_port = 465

        mailbox.imap_host = 'imap.gmail.com'

        mailbox.imap_port = 993

        mailbox.is_active = True

        if password:

            mailbox.encrypted_app_password = (
                encrypt_credential(password)
            )

        if changed:

            mailbox.connection_status = (
                CredentialConnectionStatus.NOT_TESTED
            )

            mailbox.last_tested_at = None

        mailbox.save()

    return True


# ==========================================
# Test GitHub Connection
# ==========================================

@sensitive_variables()
def test_github_connection(workspace):

    credential = GitHubCredential.objects.filter(
        workspace=workspace,
        is_active=True
    ).first()

    if not credential or not credential.encrypted_token:

        return False, 'Save GitHub credentials first.'

    success = False

    try:

        token = decrypt_credential(
            credential.encrypted_token
        )

        with requests.get(
            'https://api.github.com/user',

            headers={
                'Authorization': f'Bearer {token}',

                'Accept':
                    'application/vnd.github+json',

                'X-GitHub-Api-Version':
                    '2022-11-28',
            },

            timeout=(5, 10),

            allow_redirects=False,

        ) as response:

            success = response.status_code == 200

    except (
        CredentialEncryptionError,
        requests.RequestException
    ):

        pass

    now = timezone.now()

    updated = GitHubCredential.objects.filter(

        pk=credential.pk,

        workspace=workspace,

        is_active=True,

        encrypted_token=credential.encrypted_token,

        github_owner=credential.github_owner,

    ).update(

        connection_status=(
            CredentialConnectionStatus.CONNECTED
            if success
            else CredentialConnectionStatus.FAILED
        ),

        last_tested_at=now,

        updated_at=now,

    )

    if not updated:

        return False, 'GitHub configuration changed. Test again.'

    return success, (
        'GitHub authentication successful.'
        if success
        else 'GitHub authentication failed. Check the saved token and try again.'
    )


# ==========================================
# Test Gmail Connection
# ==========================================

@sensitive_variables()
def test_gmail_connection(workspace):

    mailbox = current_mailbox(workspace)

    if not mailbox or not mailbox.encrypted_app_password:

        return False, 'Save Gmail credentials first.'

    success = False

    try:

        password = decrypt_credential(
            mailbox.encrypted_app_password
        )

        context = ssl.create_default_context()

        # SMTP Authentication

        with smtplib.SMTP_SSL(
            'smtp.gmail.com',
            465,
            context=context,
            timeout=10
        ) as smtp:

            smtp.login(
                mailbox.email_address,
                password
            )

        # IMAP Authentication

        with imaplib.IMAP4_SSL(
            'imap.gmail.com',
            993,
            ssl_context=context,
            timeout=10
        ) as imap:

            imap.login(
                mailbox.email_address,
                password
            )

        success = True

    except (
        CredentialEncryptionError,
        OSError,
        smtplib.SMTPException,
        imaplib.IMAP4.error
    ):

        pass

    now = timezone.now()

    updated = Mailbox.objects.filter(

        pk=mailbox.pk,

        workspace=workspace,

        is_active=True,

        encrypted_app_password=mailbox.encrypted_app_password,

        email_address=mailbox.email_address,

    ).update(

        connection_status=(
            CredentialConnectionStatus.CONNECTED
            if success
            else CredentialConnectionStatus.FAILED
        ),

        last_tested_at=now,

        updated_at=now,

    )

    if not updated:

        return False, 'Gmail configuration changed. Test again.'

    return success, (
        'Gmail SMTP and IMAP authentication successful.'
        if success
        else 'Gmail connection failed. Check the inbox and application password.'
    )


# ==========================================
# Agency Settings Page
# ==========================================

@never_cache
@permission_required('manage_settings')
@require_http_methods(['GET', 'POST'])
@sensitive_post_parameters('github_token', 'app_password')
@sensitive_variables()
def agency_settings(request):

    workspace = request.workspace

    credential = GitHubCredential.objects.filter(
        workspace=workspace
    ).first()

    mailbox = current_mailbox(workspace)

    limits = AIExecutionSettings.objects.filter(
        workspace=workspace
    ).first()

    if limits is None:

        limits = AIExecutionSettings(
            workspace=workspace
        )

    # GitHub Form

    github_form = GitHubSettingsForm(

        initial={
            'github_owner':
                credential.github_owner
                if credential else '',
        }

    )

    # Gmail Form

    gmail_form = GmailSettingsForm(

        initial={
            'email_address':
                mailbox.email_address
                if mailbox else '',
        }

    )

    # AI Execution Limits Form

    limits_form = AIExecutionSettingsForm(
        instance=limits
    )

    if request.method == 'POST':

        action = request.POST.get('action')

        try:

            # Save GitHub Configuration

            if action == 'save_github':

                github_form = GitHubSettingsForm(
                    request.POST
                )

                if (
                    github_form.is_valid()
                    and save_github(workspace, github_form)
                ):

                    messages.success(
                        request,
                        'GitHub configuration saved.'
                    )

                    return redirect('agency_settings')

            # Save Gmail Configuration

            elif action == 'save_gmail':

                gmail_form = GmailSettingsForm(
                    request.POST
                )

                if (
                    gmail_form.is_valid()
                    and save_gmail(workspace, gmail_form)
                ):

                    messages.success(
                        request,
                        'Gmail configuration saved.'
                    )

                    return redirect('agency_settings')

            # Save AI Execution Limits

            elif action == 'save_limits':

                limits_form = AIExecutionSettingsForm(
                    request.POST,
                    instance=limits
                )

                if limits_form.is_valid():

                    with transaction.atomic():

                        Workspace.objects.select_for_update().get(
                            pk=workspace.pk
                        )

                        AIExecutionSettings.objects.update_or_create(

                            workspace=workspace,

                            defaults=limits_form.cleaned_data,

                        )

                    messages.success(
                        request,
                        'AI execution limits saved.'
                    )

                    return redirect('agency_settings')

            # Test GitHub or Gmail Connection

            elif action in (
                'test_github',
                'test_gmail'
            ):

                test = (
                    test_github_connection
                    if action == 'test_github'
                    else test_gmail_connection
                )

                success, message = test(workspace)

                if success:

                    messages.success(
                        request,
                        message
                    )

                else:

                    messages.error(
                        request,
                        message
                    )

                return redirect('agency_settings')

            else:

                messages.error(
                    request,
                    'Invalid Settings action.'
                )

                return redirect('agency_settings')

        except CredentialEncryptionError:

            messages.error(
                request,
                'Credential could not be saved. Check the encryption configuration.'
            )

        except IntegrityError:

            messages.error(
                request,
                'Configuration could not be saved. Check your settings and try again.'
            )

    return render(

        request,

        'core/settings.html',

        {
            'membership': request.membership,

            'workspace': workspace,

            'github_form': github_form,

            'gmail_form': gmail_form,

            'limits_form': limits_form,

            'github_configured': bool(
                credential
                and credential.encrypted_token
            ),

            'gmail_configured': bool(
                mailbox
                and mailbox.encrypted_app_password
            ),

            'github_status': (
                credential.get_connection_status_display()
                if credential
                else 'Not Tested'
            ),

            'gmail_status': (
                mailbox.get_connection_status_display()
                if mailbox
                else 'Not Tested'
            ),

            'github_tested_at': (
                credential.last_tested_at
                if credential
                else None
            ),

            'gmail_tested_at': (
                mailbox.last_tested_at
                if mailbox
                else None
            ),
        }

    )