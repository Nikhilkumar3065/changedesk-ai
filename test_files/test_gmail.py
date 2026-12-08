if __name__ == "__main__":
    import os
    import ssl
    import smtplib
    import imaplib
    import email
    from uuid import uuid4
    from email.message import EmailMessage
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

    test_subject = f"ChangeDesk AI Test {uuid4().hex[:8]}"

    smtp_passed = False
    imap_passed = False
    message_found = False


    # ========================================
    # Test 1: SMTP - Send email
    # ========================================

    print("Testing Gmail SMTP connectivity...")
    print("-" * 50)

    try:

        message = EmailMessage()

        message["Subject"] = test_subject
        message["From"] = EMAIL_USER
        message["To"] = EMAIL_USER

        message.set_content(
            "Hello,\n\n"
            "This is a test email from ChangeDesk AI.\n\n"
            "We are verifying email integration for "
            "website change requests.\n\n"
            "Regards,\n"
            "ChangeDesk AI"
        )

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

            print("PASS: SMTP authentication successful.")

            server.send_message(message)

            print("PASS: Test email sent successfully.")

            smtp_passed = True

    except Exception as error:

        print("SMTP FAILED:", error)


    # ========================================
    # Test 2: IMAP - Read email
    # ========================================

    print("\nTesting Gmail IMAP connectivity...")
    print("-" * 50)

    try:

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

            print("PASS: IMAP authentication successful.")

            status, data = mailbox.select(
                "INBOX",
                readonly=True
            )

            if status != "OK":

                raise RuntimeError("Unable to open inbox.")

            print("PASS: Inbox accessed successfully.")

            imap_passed = True

            # Search for our test email only

            status, messages = mailbox.uid(
                "search",
                None,
                "SUBJECT",
                f'"{test_subject}"'
            )

            if status != "OK":

                raise RuntimeError("Email search failed.")

            message_ids = messages[0].split()

            if message_ids:

                latest_id = message_ids[-1]

                status, message_data = mailbox.uid(
                    "fetch",
                    latest_id,
                    "(BODY.PEEK[])"
                )

                if status != "OK":

                    raise RuntimeError("Email fetch failed.")

                for item in message_data:

                    if isinstance(item, tuple):

                        received_email = email.message_from_bytes(
                            item[1]
                        )

                        print("\nReceived Test Email:")

                        print("Subject:", received_email["Subject"])

                        print(
                            "Message-ID:",
                            received_email["Message-ID"]
                        )

                        print("\nPASS: Test email received.")

                        message_found = True

                        break

            else:

                print(
                    "Test email is not visible in the inbox yet."
                )

    except Exception as error:

        print("IMAP FAILED:", error)


    # ========================================
    # Final summary
    # ========================================

    print("\n" + "=" * 50)
    print("EMAIL INTEGRATION TEST SUMMARY")
    print("=" * 50)

    print(
        "SMTP:",
        "PASSED" if smtp_passed else "FAILED"
    )

    print(
        "IMAP:",
        "PASSED" if imap_passed else "FAILED"
    )

    print(
        "Email retrieval:",
        "PASSED" if message_found else "NOT VERIFIED"
    )

    if smtp_passed and imap_passed and message_found:

        print("\nPASS: Gmail integration successful.")

    else:

        print("\nSome tests require further verification.")

    print("=" * 50)