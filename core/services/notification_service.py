import re
import ssl
import smtplib

from email.message import EmailMessage as SMTPMessage
from email.utils import make_msgid, formatdate

from django.db import transaction

from core.encryption import decrypt_credential

from core.models import (
    ChangeRequest,
    EmailThread,
    EmailMessage,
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


# ==========================================
# Send a notification in an existing thread
# ==========================================

def send_thread_notification(
    change_request,
    notification_type,
    body
):

    with transaction.atomic():

        locked_request = (
            ChangeRequest.objects.select_for_update().get(
                pk=change_request.pk,
                workspace_id=change_request.workspace_id,
            )
        )

        if (
            notification_type == "clarification"
            and locked_request.status != "clarification_required"
        ):

            return "skipped"

        thread = EmailThread.objects.filter(

            workspace_id=locked_request.workspace_id,

            change_request=locked_request,

            mailbox__workspace_id=locked_request.workspace_id,

            mailbox__is_active=True,

            mailbox__connection_status="connected",

        ).select_related(
            "mailbox"
        ).order_by("id").first()

        if not thread:

            raise NotificationError(
                "No connected email thread found."
            )

        mailbox = thread.mailbox

        # Prevent sending the same notification twice

        if EmailMessage.objects.filter(

            workspace_id=locked_request.workspace_id,

            thread=thread,

            direction="outgoing",

            notification_type=notification_type,

        ).exists():

            return "already_exists"

        parent = EmailMessage.objects.filter(

            workspace_id=locked_request.workspace_id,

            mailbox=mailbox,

            thread=thread,

            direction="incoming",

            sender__iexact=thread.sender_email,

        ).order_by("-created_at").first()

        if not parent:

            raise NotificationError(
                "Original client email not found."
            )

        # Only reply to the original client

        if (
            thread.sender_email.lower()
            != locked_request.requester_email.lower()
        ):

            raise NotificationError(
                "Requester email mismatch."
            )

        subject = " ".join(
            thread.subject.split()
        )

        if not subject.lower().startswith("re:"):

            subject = f"Re: {subject}"

        parent_ids = extract_message_ids(
            parent.message_id
        )

        if not parent_ids:

            raise NotificationError(
                "Invalid original Message-ID."
            )

        in_reply_to = parent_ids[0]

        references = list(dict.fromkeys(

            extract_message_ids(parent.references)

            + extract_message_ids(
                thread.original_message_id
            )

            + [in_reply_to]

        ))

        reference_header = " ".join(references)

        message_id = make_msgid()

        password = decrypt_credential(
            mailbox.encrypted_app_password
        )

        email = SMTPMessage()

        email["From"] = mailbox.email_address

        email["To"] = thread.sender_email

        email["Subject"] = subject

        email["Message-ID"] = message_id

        email["Date"] = formatdate(localtime=True)

        email["In-Reply-To"] = in_reply_to

        email["References"] = reference_header

        email["Auto-Submitted"] = "auto-generated"

        email.set_content(body)

        # Reserve the outgoing message before sending

        outgoing = EmailMessage.objects.create(

            workspace_id=locked_request.workspace_id,

            mailbox=mailbox,

            thread=thread,

            direction="outgoing",

            message_id=message_id,

            in_reply_to=in_reply_to,

            references=reference_header,

            sender=mailbox.email_address,

            recipient=thread.sender_email,

            subject=subject,

            body=body,

            notification_type=notification_type,

            delivery_status="pending",

        )

    # Send outside the database transaction

    try:

        with smtplib.SMTP_SSL(

            "smtp.gmail.com",

            465,

            context=ssl.create_default_context(),

            timeout=30,

        ) as smtp:

            smtp.login(
                mailbox.email_address,
                password
            )

            refused = smtp.send_message(email)

            if refused:

                raise NotificationError(
                    "Recipient refused the email."
                )

    except (smtplib.SMTPException, OSError, NotificationError):

        EmailMessage.objects.filter(

            pk=outgoing.pk,

            workspace_id=locked_request.workspace_id,

        ).update(

            delivery_status="failed"

        )

        raise NotificationError(
            "Email delivery could not be confirmed."
        )

    EmailMessage.objects.filter(

        pk=outgoing.pk,

        workspace_id=locked_request.workspace_id,

    ).update(

        delivery_status="sent"

    )

    EmailThread.objects.filter(

        pk=thread.pk,

        workspace_id=locked_request.workspace_id,

        latest_message_id=parent.message_id,

    ).update(

        latest_message_id=message_id

    )

    return "sent"