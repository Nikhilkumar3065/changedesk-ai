from django.db import transaction

from core.models import (
    ChangeRequest,
    EmailThread,
    EmailMessage,
)

from core.services.notification_service import (
    send_thread_notification,
    extract_message_ids,
)


# ==========================================
# Generate clarification question
# ==========================================

def generate_clarification_question(change_request):

    if not change_request.site_id:

        return (
            "Could you confirm which website and page "
            "you want updated, and what exact change "
            "is required?"
        )

    if not change_request.target_page:

        return (
            "Could you confirm the page and the exact "
            "change required on your website?"
        )

    return (
        "Could you provide more details about "
        "the exact change you would like us to make?"
    )


# ==========================================
# Send clarification email
# ==========================================

def send_clarification(change_request):
    from core.services.request_security import refused_request_reason

    if refused_request_reason(change_request):
        return "skipped"

    if change_request.status != "clarification_required":

        return "skipped"

    question = generate_clarification_question(
        change_request
    )

    body = (
        "Hi,\n\n"

        "Thank you for your website change request.\n\n"

        f"{question}\n\n"

        "Please reply to this email with the details.\n\n"

        "Thank you,\n"

        "ChangeDesk AI"
    )

    return send_thread_notification(

        change_request=change_request,

        notification_type="clarification",

        body=body,

    )


# ==========================================
# Process clarification response
# ==========================================

@transaction.atomic
def process_clarification_reply(change_request):
    from core.services.request_security import refusal_reason, refused_request_reason

    change_request = (
        ChangeRequest.objects.select_for_update().get(

            pk=change_request.pk,

            workspace_id=change_request.workspace_id,

        )
    )

    if change_request.status != "clarification_required" or refused_request_reason(change_request):

        return False

    thread = EmailThread.objects.filter(

        workspace_id=change_request.workspace_id,

        change_request=change_request,

        mailbox__workspace_id=change_request.workspace_id,

    ).order_by("id").first()

    if not thread:

        return False

    clarification = EmailMessage.objects.filter(

        workspace_id=change_request.workspace_id,

        mailbox=thread.mailbox,

        thread=thread,

        direction="outgoing",

        notification_type="clarification",

        delivery_status="sent",

    ).order_by("-created_at").first()

    if not clarification:

        return False

    replies = EmailMessage.objects.filter(

        workspace_id=change_request.workspace_id,

        mailbox=thread.mailbox,

        thread=thread,

        direction="incoming",

        notification_type="clarification_reply",

        sender__iexact=thread.sender_email,

        created_at__gte=clarification.created_at,

    ).order_by("created_at")

    new_replies = []

    for reply in replies:

        referenced_ids = extract_message_ids(

            reply.in_reply_to

            + " "

            + reply.references

        )

        # Verify that the client replied to our clarification

        if clarification.message_id not in referenced_ids:

            continue

        if not reply.body.strip():

            continue

        if refusal_reason(reply.subject, reply.body, workspace_id=change_request.workspace_id):
            return False

        marker = f"[Client clarification reply #{reply.pk}]"

        # Prevent processing the same reply again

        if marker in change_request.description:

            continue

        new_replies.append(

            f"{marker}\n{reply.body.strip()}"

        )

    if not new_replies:

        return False

    # Preserve the original request and append clarification

    change_request.description += (

        "\n\n"

        + "\n\n".join(new_replies)

    )

    # Return the original request for identification

    change_request.status = "plan_pending"

    change_request.save(

        update_fields=[

            "description",

            "status",

            "updated_at",

        ]

    )

    return True
