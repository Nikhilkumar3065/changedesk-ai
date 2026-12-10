import hashlib
import imaplib
import re
import ssl
import time

from email import policy
from email.parser import BytesParser
from email.utils import parseaddr
from html.parser import HTMLParser

from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from core.services.request_security import refusal_reason

from core.encryption import decrypt_credential

from core.models import (
    Mailbox,
    ChangeRequest,
    EmailThread,
    EmailMessage,
)


class EmailSyncError(Exception):
    pass


# ==========================================
# Convert HTML email to plain text
# ==========================================

class HTMLTextExtractor(HTMLParser):

    def __init__(self):

        super().__init__(convert_charrefs=True)

        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):

        if tag in ("script", "style", "head"):
            self.hidden += 1

        if tag in ("br", "p", "div", "li"):
            self.parts.append("\n")

    def handle_endtag(self, tag):

        if tag in ("script", "style", "head"):
            self.hidden = max(0, self.hidden - 1)

        if tag in ("p", "div", "li"):
            self.parts.append("\n")

    def handle_data(self, data):

        if not self.hidden:
            self.parts.append(data)

    def get_text(self):

        return "".join(self.parts).strip()


# ==========================================
# Extract email body
# ==========================================

def extract_body(message):

    part = message.get_body(
        preferencelist=("plain", "html")
    )

    if part is None:
        return ""

    try:

        content = part.get_content()

    except (LookupError, UnicodeError):

        payload = part.get_payload(decode=True) or b""

        content = payload.decode(
            "utf-8",
            errors="replace"
        )

    if not isinstance(content, str):
        return ""

    if part.get_content_type() == "text/html":

        parser = HTMLTextExtractor()

        parser.feed(content)

        content = parser.get_text()

    return content.replace("\x00", "").strip()[:40000]


# ==========================================
# Parse incoming email
# ==========================================

def parse_email(raw_email):

    message = BytesParser(
        policy=policy.default
    ).parsebytes(raw_email)

    sender = parseaddr(
        str(message.get("From", ""))
    )[1].strip().lower()

    try:

        validate_email(sender)

    except ValidationError:

        return None

    subject = str(
        message.get("Subject", "")
    ).replace("\x00", "").strip()

    message_id = str(
        message.get("Message-ID", "")
    ).strip()

    # Generate a stable ID for malformed emails

    if not re.fullmatch(
        r"<[^<>\s]+@[^<>\s]+>",
        message_id
    ):

        digest = hashlib.sha256(
            raw_email
        ).hexdigest()

        message_id = (
            f"<{digest}@changedesk.local>"
        )

    return {

        "sender": sender,

        "subject": subject or "Untitled Request",

        "message_id": message_id,

        "in_reply_to": str(
            message.get("In-Reply-To", "")
        ).strip(),

        "references": str(
            message.get("References", "")
        ).strip(),

        "body": extract_body(message),

        "auto_submitted": str(
            message.get("Auto-Submitted", "no")
        ).lower().strip(),

        "precedence": str(
            message.get("Precedence", "")
        ).lower().strip(),

        "is_mailing_list": bool(
            message.get("List-Id")
        ),
    }


# ==========================================
# Prevent unsafe cursor updates
# ==========================================

def lock_mailbox(original_mailbox):

    mailbox = Mailbox.objects.select_for_update().get(
        pk=original_mailbox.pk,
        workspace_id=original_mailbox.workspace_id,
        is_active=True,
    )

    if (
        mailbox.email_address
        != original_mailbox.email_address

        or mailbox.encrypted_app_password
        != original_mailbox.encrypted_app_password
        or mailbox.connection_status != original_mailbox.connection_status
    ):

        raise EmailSyncError(
            "Mailbox configuration changed. Retry sync."
        )

    return mailbox


# ==========================================
# Save email and change request
# ==========================================

def is_website_change_email(data):
    text = f"{data['subject']} {data['body'][:16000]}"
    return bool(
        re.search(r"\b(?:update|change|replace|remove|add|fix|edit|correct|modify)\b", text, re.I)
        and re.search(r"\b(?:website|web site|webpage|web page|landing page|homepage|heading)\b|\.html?\b", text, re.I)
    )


@transaction.atomic
def save_incoming_email(
    original_mailbox,
    uid,
    uid_validity,
    data,
    *,
    website_only=False,
    workflow=False,
):

    mailbox = lock_mailbox(original_mailbox)

    workspace = mailbox.workspace

    if mailbox.uid_validity not in (
        0,
        uid_validity
    ):

        raise EmailSyncError(
            "Mailbox UIDVALIDITY changed."
        )

    if uid <= mailbox.last_uid:

        return "duplicate"

    result = "skipped"

    # Ignore invalid, automatic and self-sent emails

    if (
        data is not None

        and data["sender"]
        != mailbox.email_address.lower()

        and data["auto_submitted"] == "no"

        and data["precedence"]
        not in ("bulk", "junk", "list")

        and not data["is_mailing_list"]
    ):

        message_exists = EmailMessage.objects.filter(

            workspace=workspace,

            mailbox=mailbox,

            message_id=data["message_id"]

        ).exists()

        if message_exists:

            result = "duplicate"

        else:
            refusal = refusal_reason(data["subject"], data["body"], workspace_id=workspace.pk)

            # Identify replies to an existing email thread

            parent_ids = re.findall(

                r"<[^<>]+>",

                data["in_reply_to"]
                + " "
                + data["references"]

            )

            parent_message = EmailMessage.objects.filter(
                Q(thread__change_request__isnull=True)
                | Q(thread__change_request__workspace=workspace),

                workspace=workspace,

                mailbox=mailbox,

                message_id__in=parent_ids,

                thread__workspace=workspace,

                thread__mailbox=mailbox,

                thread__sender_email__iexact=data["sender"]

            ).select_related(
                "thread"
            ).order_by(
                "-created_at"
            ).first()

            if parent_message:

                thread = parent_message.thread

                notification_type = (
                    "clarification_reply"
                    if thread.change_request
                    and thread.change_request.status
                    == "clarification_required"
                    else "other"
                )

                if notification_type == "clarification_reply" and refusal:
                    ChangeRequest.objects.filter(
                        workspace=workspace, pk=thread.change_request_id, status="clarification_required",
                    ).update(status="cancelled", updated_at=timezone.now())

                result = "reply"

            elif website_only and (
                parent_ids or (not refusal and not is_website_change_email(data))
            ):
                result = "skipped"
            else:

                # Create a new change request

                change_request = ChangeRequest.objects.create(

                    workspace=workspace,

                    site=None,

                    created_by=None,

                    source="email",

                    title=data["subject"][:255],

                    description=(
                        data["body"]
                        or data["subject"]
                    ),

                    requester_email=data["sender"],

                    target_page="",

                    status="cancelled" if refusal else "plan_pending",

                )

                # Create email thread

                thread = EmailThread.objects.create(

                    workspace=workspace,

                    mailbox=mailbox,

                    change_request=change_request,

                    subject=data["subject"],

                    sender_email=data["sender"],

                    original_message_id=data["message_id"],

                    latest_message_id=data["message_id"],

                )

                notification_type = "request"

                result = "created"

            if result in {"created", "reply"}:
                # Store incoming message

                EmailMessage.objects.create(

                    workspace=workspace,

                    mailbox=mailbox,

                    thread=thread,

                    direction="incoming",

                    message_id=data["message_id"],

                    in_reply_to=data["in_reply_to"],

                    references=data["references"],

                    sender=data["sender"],

                    recipient=mailbox.email_address,

                    subject=data["subject"],

                    body=data["body"],

                    notification_type=notification_type,

                    delivery_status="received",

                    imap_uid=uid,
                    workflow_state="pending" if workflow and notification_type in {"request", "clarification_reply"} else "",

                )

                thread.latest_message_id = (
                    data["message_id"]
                )

                thread.save(
                    update_fields=["latest_message_id"]
                )

    # Advance the cursor only after processing

    mailbox.last_uid = uid

    mailbox.uid_validity = uid_validity

    mailbox.last_synced_at = timezone.now()

    mailbox.save(
        update_fields=[
            "last_uid",
            "uid_validity",
            "last_synced_at",
        ]
    )

    return result


# ==========================================
# Read mailbox UIDVALIDITY
# ==========================================

def get_uid_validity(connection):

    _, values = connection.response(
        "UIDVALIDITY"
    )

    if not values or not values[0]:

        raise EmailSyncError(
            "Could not read mailbox UIDVALIDITY."
        )

    return int(values[0])


# ==========================================
# Search emails by UID
# ==========================================

def search_uids(connection, criteria):

    status, data = connection.uid(
        "SEARCH",
        None,
        criteria
    )

    if status != "OK":

        raise EmailSyncError(
            "IMAP search failed."
        )

    return sorted(
        int(uid)
        for uid in data[0].split()
    )


# ==========================================
# Synchronize agency inbox
# ==========================================

def sync_mailbox(
    mailbox,
    initialize=False,
    batch_size=50,
    *,
    max_seconds=None,
    website_only=False,
    workflow=False,
):

    password = decrypt_credential(
        mailbox.encrypted_app_password
    )

    summary = {

        "created": 0,

        "reply": 0,

        "duplicate": 0,

        "skipped": 0,

    }

    deadline = time.monotonic() + max_seconds if max_seconds else None
    connection = None

    try:

        connection = imaplib.IMAP4_SSL(

            "imap.gmail.com",

            993,

            ssl_context=ssl.create_default_context(),

            timeout=10 if deadline else 30,

        )

        connection.login(
            mailbox.email_address,
            password
        )

        status, _ = connection.select(
            "INBOX",
            readonly=True
        )

        if status != "OK":

            raise EmailSyncError(
                "Could not open inbox."
            )

        uid_validity = get_uid_validity(
            connection
        )

        # Establish a starting point without
        # importing existing historical emails

        if initialize:

            existing_uids = search_uids(
                connection,
                "ALL"
            )

            with transaction.atomic():

                locked = lock_mailbox(mailbox)

                if (
                    locked.uid_validity
                    or locked.last_uid
                    or locked.email_messages.exists()
                ):

                    raise EmailSyncError(
                        "Mailbox already initialized."
                    )

                locked.last_uid = max(
                    existing_uids,
                    default=0
                )

                locked.uid_validity = uid_validity

                locked.last_synced_at = timezone.now()

                locked.save(
                    update_fields=[
                        "last_uid",
                        "uid_validity",
                        "last_synced_at",
                    ]
                )

            summary["initialized"] = True

            return summary

        # Stop if Gmail has reset its UID sequence

        if mailbox.uid_validity not in (
            0,
            uid_validity
        ):

            raise EmailSyncError(
                "UIDVALIDITY changed. Recovery required."
            )

        # Retrieve only new emails

        uids = search_uids(

            connection,

            f"UID {mailbox.last_uid + 1}:*"

        )

        new_uids = [

            uid for uid in uids

            if uid > mailbox.last_uid

        ][:batch_size]

        for uid in new_uids:

            if deadline and time.monotonic() >= deadline:
                break

            status, items = connection.uid(

                "FETCH",

                str(uid),

                "(BODY.PEEK[])"

            )

            if status != "OK":

                raise EmailSyncError(
                    f"Could not retrieve email UID {uid}."
                )

            raw_email = next(

                (
                    item[1]
                    for item in items
                    if isinstance(item, tuple)
                    and isinstance(item[1], bytes)
                ),

                None

            )

            if raw_email is None:

                raise EmailSyncError(
                    f"Email UID {uid} has no content."
                )

            parsed_email = parse_email(raw_email)

            result = save_incoming_email(

                mailbox,

                uid,

                uid_validity,

                parsed_email,
                website_only=website_only,
                workflow=workflow,

            )

            summary[result] += 1

        with transaction.atomic():

            locked = lock_mailbox(mailbox)

            locked.last_synced_at = timezone.now()

            locked.save(
                update_fields=["last_synced_at"]
            )

        return summary

    finally:

        if connection is not None:

            try:

                connection.logout()

            except (imaplib.IMAP4.error, OSError):

                pass
