import re
import ssl
import smtplib
import time

from datetime import timedelta
from ipaddress import ip_address
from urllib.parse import urlsplit

from email.message import EmailMessage as SMTPMessage
from email.utils import make_msgid, formatdate

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import DomainNameValidator, validate_email
from django.db import models, transaction
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from core.encryption import CredentialEncryptionError, decrypt_credential

from core.models import (
    AIRun,
    ChangeRequest,
    ClientSite,
    Deployment,
    EmailThread,
    EmailMessage,
    Mailbox,
    ToolCallLog,
)


class NotificationError(Exception):
    pass


# ==========================================
# Extract valid email Message-IDs
# ==========================================

def extract_message_ids(value):

    return re.findall(
        r"<[^<>\s]+@[^<>\s]+>",
        value or ""
    )



READY_NOTIFICATION = "ready_notification"
LIVE_NOTIFICATION = "live_notification"

READY_REASONS = {
    "not_review_ready": "The run is no longer ready for review.",
    "missing_thread": "No original client email thread is available.",
    "missing_mailbox": "No mailbox is registered in this workspace.",
    "disconnected_mailbox": "The original agency mailbox is inactive or disconnected.",
    "invalid_recipient": "The original client recipient could not be verified.",
    "invalid_thread": "The original client email or its Message-ID could not be verified.",
    "preview_origin_unavailable": "A client-accessible HTTPS preview origin is required.",
    "preview_failed": "The reviewed commit could not be prepared for client preview.",
    "credential_unavailable": "The mailbox credential could not be used.",
    "smtp_authentication_failed": "Mailbox authentication failed.",
    "smtp_connection_failed": "The mailbox connection failed before sending.",
    "smtp_timeout": "The mailbox connection timed out before sending.",
    "smtp_rejected": "SMTP rejected the email.",
    "smtp_uncertain": "SMTP acceptance could not be confirmed. Do not resend automatically.",
    "pending": "Delivery reserved. Do not resend automatically without confirmation.",
    "sent": "Ready-for-review notification sent.",
}


PREVIEW_FAILURE_DETAILS = {
    "github_authorization": "GitHub authorization or commit verification failed.",
    "github_snapshot": "GitHub verification or snapshot preparation failed.",
    "credential": "The GitHub credential could not be used.",
    "local_io": "Temporary preview file processing failed.",
    "invalid_preview": "The preview input was invalid.",
    "preview_commit": "The generated preview commit did not match the reviewed commit.",
    "preview_origin": "The generated preview URL did not use the configured client origin.",
    "storage_configuration": "Private preview storage configuration was invalid.",
    "storage_http": "Private preview storage rejected the request.",
    "storage_size_limit": "A private preview asset exceeded the storage size limit.",
    "storage_timeout": "The private preview storage request timed out.",
    "storage_transport": "The private preview storage connection failed.",
    "storage_request": "Private preview storage was unavailable.",
}


class ReadyNotificationError(NotificationError):
    def __init__(self, code, *, preview_failure=None, http_status=None):
        self.code = code
        self.preview_failure = preview_failure if preview_failure in PREVIEW_FAILURE_DETAILS else None
        self.http_status = http_status if type(http_status) is int and 100 <= http_status <= 599 else None
        message = READY_REASONS[code]
        if self.preview_failure:
            message += " " + PREVIEW_FAILURE_DETAILS[self.preview_failure]
        if self.http_status:
            message += f" HTTP {self.http_status}."
        super().__init__(message)


LIVE_REASONS = {
    **READY_REASONS,
    "not_verified_live": "The current deployment and its live verification could not be confirmed.",
    "sent": "Approved and live notification sent.",
}


class LiveNotificationError(NotificationError):
    def __init__(self, code):
        self.code = code
        super().__init__(LIVE_REASONS[code])


def get_notification_thread(change_request, *, ready=False):
    if change_request.source != "email":
        if ready:
            raise ReadyNotificationError("missing_thread")
        raise NotificationError("This request did not originate in a client email thread.")
    threads = EmailThread.objects.filter(
        workspace_id=change_request.workspace_id,
        change_request=change_request,
        mailbox__workspace_id=change_request.workspace_id,
    )
    original_threads = list(threads.select_related("mailbox").order_by("id")[:2])
    if ready:
        if not original_threads:
            if change_request.source == "email" and not Mailbox.objects.filter(
                workspace_id=change_request.workspace_id,
            ).exists():
                raise ReadyNotificationError("missing_mailbox")
            raise ReadyNotificationError("missing_thread")
        if len(original_threads) != 1:
            raise ReadyNotificationError("invalid_thread")
        thread = original_threads[0]
        if not thread.mailbox.is_active or thread.mailbox.connection_status != "connected":
            raise ReadyNotificationError("disconnected_mailbox")
    else:
        if len(original_threads) != 1:
            raise NotificationError("A unique original email thread is required.")
        thread = original_threads[0]
        if not thread.mailbox.is_active or thread.mailbox.connection_status != "connected":
            raise NotificationError("No connected email thread found.")
    return thread


def get_thread_reply(change_request, thread, *, ready=False, include_sent_reply=False):
    incoming = EmailMessage.objects.filter(
        workspace_id=change_request.workspace_id,
        mailbox=thread.mailbox,
        thread=thread,
        direction="incoming",
        sender__iexact=thread.sender_email,
    )
    if extract_message_ids(thread.original_message_id) != [thread.original_message_id] or not incoming.filter(
        message_id=thread.original_message_id,
    ).exists():
        if ready:
            raise ReadyNotificationError("invalid_thread")
        raise NotificationError("Original client email not found.")
    if ready:
        try:
            validate_email(thread.sender_email)
        except ValidationError:
            raise ReadyNotificationError("invalid_recipient") from None
        try:
            validate_email(thread.mailbox.email_address)
        except ValidationError:
            raise ReadyNotificationError("disconnected_mailbox") from None

    parent = incoming.order_by("-created_at", "-pk").first()
    if not parent:
        raise NotificationError("Original client email not found.")
    if thread.sender_email.lower() != change_request.requester_email.lower():
        if ready:
            raise ReadyNotificationError("invalid_recipient")
        raise NotificationError("Requester email mismatch.")

    if include_sent_reply:
        latest_reply = EmailMessage.objects.filter(
            workspace_id=thread.workspace_id, mailbox=thread.mailbox, thread=thread,
            direction="outgoing", delivery_status="sent",
            notification_type__in=("received", "clarification", "ready"),
            sender__iexact=thread.mailbox.email_address, recipient__iexact=thread.sender_email,
            message_id=thread.latest_message_id, created_at__gte=parent.created_at,
        ).first()
        if latest_reply:
            parent = latest_reply

    parent_ids = extract_message_ids(parent.message_id)
    if not parent_ids:
        if ready:
            raise ReadyNotificationError("invalid_thread")
        raise NotificationError("Invalid original Message-ID.")
    return parent, parent_ids[0]


def reserve_thread_message(thread, parent, in_reply_to, notification_type, message_id, body):
    subject = " ".join(thread.subject.split())
    if not subject.lower().startswith("re:"):
        subject = f"Re: {subject}"
    references = " ".join(dict.fromkeys(
        extract_message_ids(parent.references)
        + extract_message_ids(thread.original_message_id)
        + [in_reply_to]
    ))
    return EmailMessage.objects.create(
        workspace_id=thread.workspace_id,
        mailbox=thread.mailbox,
        thread=thread,
        direction="outgoing",
        message_id=message_id,
        in_reply_to=in_reply_to,
        references=references,
        sender=thread.mailbox.email_address,
        recipient=thread.sender_email,
        subject=subject,
        body=body,
        notification_type=notification_type,
        delivery_status="pending",
    )


def deliver_thread_message(outgoing, body):
    """Return a safe delivery code; only SMTP acceptance is recorded as sent."""
    mailbox = outgoing.mailbox
    try:
        password = decrypt_credential(mailbox.encrypted_app_password)
    except CredentialEncryptionError:
        return "credential_unavailable"

    email = SMTPMessage()
    email["From"] = outgoing.sender
    email["To"] = outgoing.recipient
    email["Subject"] = outgoing.subject
    email["Message-ID"] = outgoing.message_id
    email["Date"] = formatdate(localtime=True)
    email["In-Reply-To"] = outgoing.in_reply_to
    email["References"] = outgoing.references
    email["Auto-Submitted"] = "auto-generated"
    email.set_content(body)

    outcome = smtp_delivery_attempt(mailbox, password, email)
    if outgoing.notification_type in {"ready", "live"} and outcome in {"smtp_connection_failed", "smtp_timeout"}:
        # This retry is safe because the SMTP submission never started.
        time.sleep(1)
        outcome = smtp_delivery_attempt(mailbox, password, email)
    return outcome


def smtp_delivery_attempt(mailbox, password, email):
    send_started = False
    accepted = False
    try:
        with smtplib.SMTP_SSL(
            "smtp.gmail.com", 465, context=ssl.create_default_context(), timeout=30,
        ) as smtp:
            smtp.login(mailbox.email_address, password)
            send_started = True
            refused = smtp.send_message(email)
            if refused:
                return "smtp_rejected"
            accepted = True
    except (smtplib.SMTPException, OSError) as error:
        if not accepted:
            if isinstance(error, smtplib.SMTPAuthenticationError):
                return "smtp_authentication_failed"
            if isinstance(error, (smtplib.SMTPRecipientsRefused, smtplib.SMTPDataError, smtplib.SMTPSenderRefused)):
                return "smtp_rejected"
            if send_started:
                return "smtp_uncertain"
            return "smtp_timeout" if isinstance(error, TimeoutError) else "smtp_connection_failed"

    return "sent"


def record_thread_delivery(outgoing, outcome, previous_message_id):
    if outcome == "smtp_uncertain":
        return
    outgoing.delivery_status = "sent" if outcome == "sent" else "failed"
    outgoing.save(update_fields=["delivery_status"])
    if outcome == "sent":
        EmailThread.objects.filter(
            pk=outgoing.thread_id,
            workspace_id=outgoing.workspace_id,
            latest_message_id=previous_message_id,
        ).update(latest_message_id=outgoing.message_id)


def send_thread_notification(change_request, notification_type, body):
    if notification_type in {"ready", "live"}:
        raise NotificationError("This notification requires verified workflow evidence.")

    with transaction.atomic():
        locked_request = ChangeRequest.objects.select_for_update().get(
            pk=change_request.pk, workspace_id=change_request.workspace_id,
        )
        if notification_type == "clarification" and locked_request.status != "clarification_required":
            return "skipped"
        if notification_type == "other" and locked_request.status != "cancelled":
            return "skipped"

        thread = get_notification_thread(locked_request)
        previous = EmailMessage.objects.filter(
            workspace_id=locked_request.workspace_id, thread=thread, mailbox=thread.mailbox,
            direction="outgoing", notification_type=notification_type,
        ).order_by("-pk").first()
        if previous and notification_type != "clarification":
            return "already_exists"
        parent, parent_id = get_thread_reply(locked_request, thread)
        if previous and not (
            previous.delivery_status == "sent" and parent.notification_type == "clarification_reply"
            and previous.message_id in extract_message_ids(f"{parent.in_reply_to} {parent.references}")
            and f"[Client clarification reply #{parent.pk}]" in locked_request.description
        ):
            return "already_exists"
        outgoing = reserve_thread_message(thread, parent, parent_id, notification_type, make_msgid(), body)

    outcome = deliver_thread_message(outgoing, body)
    with transaction.atomic():
        record_thread_delivery(outgoing, outcome, thread.latest_message_id)
    if outcome != "sent":
        raise NotificationError("Email delivery could not be confirmed.")
    return "sent"


def send_received_notification(change_request):
    return send_thread_notification(
        change_request, "received",
        "Hi,\n\nWe have received your website change request.\n\n"
        f"Request ID: #{change_request.pk}\n\n"
        "Our team will review your request and prepare the necessary changes.\n\n"
        "We will notify you when the changes are ready for review.\n\n"
        "Thank you,\nChangeDesk AI",
    )


def send_refusal_notification(change_request, reason):
    return send_thread_notification(
        change_request, "other",
        f"Hi,\n\nWe refused website change request #{change_request.pk}. {reason}\n\n"
        "No website changes were made for this request. Please reply with a permitted website maintenance request.\n\n"
        "Thank you,\nChangeDesk AI",
    )


def client_preview_origin():
    origin = settings.PREVIEW_ORIGIN
    try:
        parsed = urlsplit(origin)
        host = (parsed.hostname or "").rstrip(".")
        # Access the port so malformed ports also fail closed.
        parsed.port
        if (
            parsed.scheme != "https" or not host or parsed.username is not None
            or parsed.password is not None or parsed.path or parsed.query or parsed.fragment
            or any(character.isspace() or character in "\\;?#" for character in origin)
        ):
            raise ValueError
        try:
            address = ip_address(host)
        except ValueError:
            DomainNameValidator(accept_idna=False)(host)
            if "." not in host or host.endswith((".localhost", ".local", ".internal", ".lan", ".test", ".invalid")):
                raise ValueError from None
        else:
            if not address.is_global or address.is_multicast:
                raise ValueError
        return origin
    except (ValueError, ValidationError):
        raise ReadyNotificationError("preview_origin_unavailable") from None


def check_ready_evidence(run):
    from core.services.review_service import ApprovalError, current_approval_evidence

    if (
        run.change_request.status != "needs_human_review"
        or run.status != "completed"
        or run.termination_reason != "validation_passed"
    ):
        raise ReadyNotificationError("not_review_ready")
    try:
        return current_approval_evidence(run)
    except ApprovalError:
        raise ReadyNotificationError("not_review_ready") from None


def ready_audit(run, code, *, outgoing=None, expires_at=None, error=None):
    arguments = {"head_commit_sha": run.head_commit_sha}
    if expires_at:
        arguments["preview_expires_at"] = expires_at.isoformat()
    if error and error.preview_failure:
        arguments["preview_failure"] = error.preview_failure
        if error.http_status:
            arguments["preview_http_status"] = error.http_status
    record_notification_audit(run, READY_NOTIFICATION, READY_REASONS, code, arguments, outgoing)


def record_notification_audit(run, tool_name, reasons, code, arguments, outgoing=None):
    arguments = {**arguments, "reason_code": code}
    if outgoing:
        arguments["email_message_id"] = outgoing.pk
    ToolCallLog.objects.create(
        workspace_id=run.workspace_id, ai_run=run, tool_name=tool_name,
        arguments=arguments, result_summary=reasons[code],
        status="success" if code in {"pending", "sent"} else "failed",
    )


def send_ready_notification(workspace_id, run_id):
    from core.services.github_service import GitHubSecurityError, GitHubServiceError
    from core.services.preview_storage import create_preview_bundle
    from core.services.storage_service import StorageError

    # This entry point runs from the notification command after validation commits.
    if not transaction.get_autocommit():
        raise NotificationError("Ready notification processing requires committed validation.")

    runs = AIRun.objects.select_related("change_request__site", "change_plan").filter(
        workspace_id=workspace_id, change_request__workspace_id=workspace_id,
        change_request__site__workspace_id=workspace_id, change_plan__workspace_id=workspace_id,
        change_plan__change_request_id=models.F("change_request_id"),
    )
    run = runs.filter(pk=run_id).first()
    if not run:
        raise ReadyNotificationError("not_review_ready")

    message_id = f"<changedesk.ready.{workspace_id}.{run.pk}.{run.head_commit_sha}@changedesk.invalid>"
    existing = notification_messages(run.change_request, "ready").filter(message_id=message_id)
    try:
        context, evidence = check_ready_evidence(run)
        if existing.exists():
            return "already_exists"
        thread = get_notification_thread(run.change_request, ready=True)
        get_thread_reply(run.change_request, thread, ready=True)
        origin = client_preview_origin()
        try:
            preview = create_preview_bundle(workspace_id, run_id)
        except StorageError as error:
            raise ReadyNotificationError(
                "preview_failed", preview_failure=error.reason, http_status=error.http_status,
            ) from None
        except GitHubSecurityError:
            raise ReadyNotificationError("preview_failed", preview_failure="github_authorization") from None
        except GitHubServiceError:
            raise ReadyNotificationError("preview_failed", preview_failure="github_snapshot") from None
        except CredentialEncryptionError:
            raise ReadyNotificationError("preview_failed", preview_failure="credential") from None
        except OSError:
            raise ReadyNotificationError("preview_failed", preview_failure="local_io") from None
        except ValueError:
            raise ReadyNotificationError("preview_failed", preview_failure="invalid_preview") from None
        if preview["head_commit_sha"] != context["head_commit_sha"]:
            raise ReadyNotificationError("preview_failed", preview_failure="preview_commit")
        if not preview["after_url"].startswith(f"{origin}/p/"):
            raise ReadyNotificationError("preview_failed", preview_failure="preview_origin")
        expires_at = timezone.now() + timedelta(seconds=preview["expires_in"])
        introduction = (
            "Hi,\n\nYour requested website change is ready for review.\n\n"
            f"Request: #{run.change_request_id}\nWebsite: {' '.join(run.change_request.site.site_name.split())}\n"
            f"Changes: {' '.join(run.change_plan.summary.split())}\n"
            "Status: Awaiting human approval\n\n"
            "Preview your updated website:\n"
        )
        closing = (
            "\n\n"
            "The changes have not yet been published to the live website.\n\n"
            "Thank you,\nChangeDesk AI"
        )
        # Recheck the exact review evidence before reserving delivery. The
        # request lock serializes reservations across command invocations.
        with transaction.atomic():
            ChangeRequest.objects.select_for_update().get(
                pk=run.change_request_id, workspace_id=workspace_id,
            )
            locked_run = runs.get(pk=run_id)
            _, current_evidence = check_ready_evidence(locked_run)
            if current_evidence["sha256"] != evidence["sha256"]:
                raise ReadyNotificationError("not_review_ready")
            if existing.exists():
                return "already_exists"
            thread = get_notification_thread(locked_run.change_request, ready=True)
            parent, parent_id = get_thread_reply(locked_run.change_request, thread, ready=True)
            # Retain the email record without persisting the bearer URL.
            outgoing = reserve_thread_message(
                thread, parent, parent_id, "ready", message_id,
                introduction + "[Signed preview link omitted from the record]" + closing,
            )
            ready_audit(run, "pending", outgoing=outgoing, expires_at=expires_at)

    except ReadyNotificationError as error:
        ready_audit(run, error.code, error=error)
        raise

    outcome = deliver_thread_message(
        outgoing, introduction + preview["after_url"] + closing,
    )
    with transaction.atomic():
        record_thread_delivery(outgoing, outcome, thread.latest_message_id)
        ready_audit(run, outcome, outgoing=outgoing, expires_at=expires_at)
    if outcome != "sent":
        raise ReadyNotificationError(outcome)
    return "sent"


def notification_messages(change_request, notification_type):
    return EmailMessage.objects.filter(
        workspace_id=change_request.workspace_id, thread__change_request=change_request,
        thread__workspace_id=change_request.workspace_id, mailbox__workspace_id=change_request.workspace_id,
        direction="outgoing", notification_type=notification_type,
    )


def scoped_notification_deployments(workspace_id):
    return Deployment.objects.select_related(
        "site", "change_request__site", "ai_run__change_plan", "approved_by",
    ).filter(
        workspace_id=workspace_id, site__workspace_id=workspace_id,
        change_request__workspace_id=workspace_id, change_request__site_id=models.F("site_id"),
        ai_run__workspace_id=workspace_id, ai_run__change_request_id=models.F("change_request_id"),
        ai_run__change_plan__workspace_id=workspace_id,
        ai_run__change_plan__change_request_id=models.F("change_request_id"),
    )


def client_live_url(deployment):
    from core.services.deployment_service import MergeError, verified_live_notification_url

    try:
        return verified_live_notification_url(deployment)
    except (MergeError, AttributeError, KeyError, TypeError, ValueError):
        raise LiveNotificationError("not_verified_live") from None


def send_live_notification(workspace_id, deployment_id):
    if not transaction.get_autocommit():
        raise NotificationError("Live notification processing requires committed deployment verification.")

    deployments = scoped_notification_deployments(workspace_id)
    deployment = deployments.filter(pk=deployment_id).first()
    if not deployment:
        raise LiveNotificationError("not_verified_live")
    run = deployment.ai_run
    identity = {"deployment_id": deployment.pk, "deployed_commit_sha": deployment.deployed_commit_sha}
    message_prefix = f"<changedesk.live.{workspace_id}.{deployment.pk}."

    try:
        # Serialize against the merge and verification workflows using their
        # site-first lock order. Email delivery starts only after this commits.
        with transaction.atomic():
            ClientSite.objects.select_for_update().get(pk=deployment.site_id, workspace_id=workspace_id)
            ChangeRequest.objects.select_for_update().get(pk=deployment.change_request_id, workspace_id=workspace_id)
            Deployment.objects.select_for_update().get(pk=deployment.pk, workspace_id=workspace_id)
            current = deployments.filter(pk=deployment_id).first()
            if not current or (
                current.site_id, current.change_request_id, current.ai_run_id, current.deployed_commit_sha,
            ) != (
                deployment.site_id, deployment.change_request_id, run.pk, deployment.deployed_commit_sha,
            ):
                raise LiveNotificationError("not_verified_live")
            live_url = client_live_url(current)
            if notification_messages(current.change_request, "live").filter(
                message_id__startswith=message_prefix,
            ).exists():
                return "already_exists"
            thread = get_notification_thread(current.change_request, ready=True)
            parent, parent_id = get_thread_reply(
                current.change_request, thread, ready=True, include_sent_reply=True,
            )
            body = (
                "Hi,\n\nYour requested website change has been approved and is now live.\n\n"
                f"Request: #{current.change_request_id}\nWebsite: {' '.join(current.site.site_name.split())}\n"
                f"Changes: {' '.join(current.ai_run.change_plan.summary.split())}\n\n"
                f"View your updated live website:\n{live_url}\n\n"
                "The requested changes have been published successfully.\n\n"
                "Thank you,\nChangeDesk AI"
            )
            outgoing = reserve_thread_message(
                thread, parent, parent_id, "live",
                f"{message_prefix}{current.deployed_commit_sha}@changedesk.invalid>", body,
            )
            record_notification_audit(run, LIVE_NOTIFICATION, LIVE_REASONS, "pending", identity, outgoing)
    except (ReadyNotificationError, LiveNotificationError) as error:
        record_notification_audit(run, LIVE_NOTIFICATION, LIVE_REASONS, error.code, identity)
        raise LiveNotificationError(error.code) from None

    outcome = deliver_thread_message(outgoing, body)
    with transaction.atomic():
        record_thread_delivery(outgoing, outcome, thread.latest_message_id)
        record_notification_audit(run, LIVE_NOTIFICATION, LIVE_REASONS, outcome, identity, outgoing)
    if outcome != "sent":
        raise LiveNotificationError(outcome)
    return "sent"


def latest_notification_audit(audits):
    return (
        audits.filter(arguments__email_message_id__isnull=False).order_by("-id").first()
        or audits.order_by("-id").first()
    )


def notification_delivery_display(audit, reasons):
    if not audit:
        return {"label": "Pending processing"}
    code = audit.arguments.get("reason_code")
    return {
        "label": "Sent" if code == "sent" else "Delivery unconfirmed" if code in {"pending", "smtp_uncertain"} else "Failed",
        "sent_at": audit.created_at if code == "sent" else None,
        "reason": reasons.get(code, ""),
    }


def live_notification_status(change_request, run=None):
    deployments = scoped_notification_deployments(change_request.workspace_id).filter(
        change_request=change_request, deployment_type="deployment",
    )
    if run is not None:
        deployments = deployments.filter(ai_run=run)
    deployment = deployments.order_by("-pk").first()
    if not deployment or deployment.status != "live":
        return None

    audit = latest_notification_audit(ToolCallLog.objects.filter(
        workspace_id=deployment.workspace_id, ai_run_id=deployment.ai_run_id,
        tool_name=LIVE_NOTIFICATION, arguments__deployment_id=deployment.pk,
        arguments__deployed_commit_sha=deployment.deployed_commit_sha,
    ))
    try:
        url = client_live_url(deployment)
    except LiveNotificationError:
        url = None
    if not audit and (not url or change_request.source != "email"):
        return None
    return {**notification_delivery_display(audit, LIVE_REASONS), "url": url}


def ready_notification_status(change_request, run=None):
    if run is None:
        run = change_request.ai_runs.filter(
            workspace_id=change_request.workspace_id,
        ).order_by("-attempt_number", "-id").first()
    if not run:
        return None

    audits = ToolCallLog.objects.filter(
        workspace_id=change_request.workspace_id, ai_run=run, tool_name=READY_NOTIFICATION,
        arguments__head_commit_sha=run.head_commit_sha,
    )
    audit = latest_notification_audit(audits)
    if audit is None:
        if change_request.source == "email" and change_request.status == "needs_human_review" and run.status == "completed":
            return {"label": "Pending processing", "preview": "Not generated"}
        return None

    expires_at = parse_datetime(audit.arguments["preview_expires_at"]) if "preview_expires_at" in audit.arguments else None
    return {
        **notification_delivery_display(audit, READY_REASONS),
        "preview": (
            "Available until expiry" if expires_at and expires_at > timezone.now()
            else "Expired" if expires_at else "Not generated"
        ),
        "expires_at": expires_at,
    }
