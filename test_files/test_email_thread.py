if __name__ == "__main__":
    import os
    import ssl
    import time
    import smtplib
    import imaplib
    import email

    from uuid import uuid4
    from email.message import EmailMessage
    from email.utils import make_msgid, formatdate
    from dotenv import load_dotenv

    load_dotenv(override=True)


    # Email configuration

    EMAIL_HOST = os.getenv("EMAIL_HOST", "smtp.gmail.com")
    EMAIL_PORT = int(os.getenv("EMAIL_PORT", "465"))

    IMAP_HOST = os.getenv("IMAP_HOST", "imap.gmail.com")
    IMAP_PORT = int(os.getenv("IMAP_PORT", "993"))

    EMAIL_USER = os.getenv("EMAIL_HOST_USER")
    EMAIL_PASSWORD = os.getenv("EMAIL_HOST_PASSWORD")

    if not EMAIL_USER or not EMAIL_PASSWORD:
        raise ValueError("Email credentials are missing.")

    EMAIL_PASSWORD = EMAIL_PASSWORD.replace(" ", "")

    context = ssl.create_default_context()

    SUBJECT = f"ChangeDesk Thread Test {uuid4().hex[:8]}"


    # Send an email

    def send_email(subject, body, message_id,
                   in_reply_to=None, references=None):

        message = EmailMessage()

        message["From"] = EMAIL_USER
        message["To"] = EMAIL_USER
        message["Subject"] = subject
        message["Message-ID"] = message_id
        message["Date"] = formatdate(localtime=True)

        if in_reply_to:
            message["In-Reply-To"] = in_reply_to

        if references:
            message["References"] = references

        message.set_content(body)

        with smtplib.SMTP_SSL(
            EMAIL_HOST,
            EMAIL_PORT,
            context=context,
            timeout=20
        ) as server:

            server.login(
                EMAIL_USER,
                EMAIL_PASSWORD
            )

            server.send_message(message)


    # Test same-thread communication

    print("Testing same-thread email replies...")
    print("Subject:", SUBJECT)

    try:

        # Step 1: Original client request

        original_id = make_msgid()

        send_email(
            subject=SUBJECT,
            body=(
                "Hello ChangeDesk AI,\n\n"
                "Please update the phone number on "
                "the CarePlus Clinic contact page.\n\n"
                "Thank you."
            ),
            message_id=original_id
        )

        print("\nPASS: Original client request sent.")


        # Step 2: Request received notification

        received_id = make_msgid()

        send_email(
            subject=f"Re: {SUBJECT}",
            body=(
                "Hello,\n\n"
                "We have received your website change request.\n"
                "Our team will prepare a change plan.\n\n"
                "Regards,\nChangeDesk AI"
            ),
            message_id=received_id,
            in_reply_to=original_id,
            references=original_id
        )

        print("PASS: Received notification sent.")


        # Step 3: Ready for review notification

        ready_id = make_msgid()

        send_email(
            subject=f"Re: {SUBJECT}",
            body=(
                "Hello,\n\n"
                "Your sample website change is ready for review.\n"
                "This is a demonstration notification only.\n\n"
                "Regards,\nChangeDesk AI"
            ),
            message_id=ready_id,
            in_reply_to=received_id,
            references=f"{original_id} {received_id}"
        )

        print("PASS: Ready notification sent.")


        # Step 4: Live notification

        live_id = make_msgid()

        send_email(
            subject=f"Re: {SUBJECT}",
            body=(
                "Hello,\n\n"
                "This is a test of the live notification.\n"
                "No actual website changes have been deployed.\n\n"
                "Regards,\nChangeDesk AI"
            ),
            message_id=live_id,
            in_reply_to=ready_id,
            references=(
                f"{original_id} "
                f"{received_id} "
                f"{ready_id}"
            )
        )

        print("PASS: Live notification sent.")


        # Step 5: Verify emails through IMAP

        expected_ids = {
            original_id,
            received_id,
            ready_id,
            live_id
        }

        found_messages = {}

        print("\nVerifying email thread headers...")

        with imaplib.IMAP4_SSL(
            IMAP_HOST,
            IMAP_PORT,
            ssl_context=context,
            timeout=20
        ) as mailbox:

            mailbox.login(
                EMAIL_USER,
                EMAIL_PASSWORD
            )

            status, _ = mailbox.select(
                "INBOX",
                readonly=True
            )

            if status != "OK":
                raise RuntimeError("Unable to open inbox.")

            # Retry briefly if email delivery is delayed

            for attempt in range(3):

                status, messages = mailbox.uid(
                    "search",
                    None,
                    "SUBJECT",
                    f'"{SUBJECT}"'
                )

                if status != "OK":
                    raise RuntimeError("Email search failed.")

                for message_id in messages[0].split():

                    status, data = mailbox.uid(
                        "fetch",
                        message_id,
                        "(BODY.PEEK[HEADER])"
                    )

                    if status != "OK":
                        continue

                    for item in data:

                        if isinstance(item, tuple):

                            parsed = email.message_from_bytes(
                                item[1]
                            )

                            current_id = parsed.get(
                                "Message-ID", ""
                            ).strip()

                            if current_id in expected_ids:

                                found_messages[current_id] = parsed

                if expected_ids.issubset(found_messages):
                    break

                if attempt < 2:
                    time.sleep(3)

        expected_replies = {
            received_id: original_id,
            ready_id: received_id,
            live_id: ready_id
        }

        for child_id, parent_id in expected_replies.items():

            message = found_messages.get(child_id)

            if message is None:
                raise RuntimeError("Expected reply not found.")

            actual_parent = message.get(
                "In-Reply-To", ""
            ).strip()

            if actual_parent != parent_id:
                raise RuntimeError("Reply header mismatch.")

            references = message.get("References", "").split()

            if original_id not in references:
                raise RuntimeError("Original reference missing.")

            print("PASS: Reply headers verified.")

        if original_id not in found_messages:
            raise RuntimeError("Original email not found.")

        print("\n" + "=" * 50)

        print("Emails found:", len(found_messages))

        print("PASS: All email thread headers verified.")

        print("Check Gmail conversation view manually.")

        print("=" * 50)

    except Exception as error:

        print("\nFAILED:", error)