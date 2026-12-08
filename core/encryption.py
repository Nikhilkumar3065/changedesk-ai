import base64
import binascii
import logging
import os

from cryptography.fernet import Fernet, InvalidToken
from django.views.decorators.debug import sensitive_variables


logger = logging.getLogger(__name__)


# ==========================================
# Custom Encryption Exception
# ==========================================

class CredentialEncryptionError(Exception):
    """
    Raised when credential encryption or decryption fails.
    """
    pass


# ==========================================
# Load Encryption Key
# ==========================================

@sensitive_variables("encryption_key")
def get_fernet():

    encryption_key = os.getenv(
        "CREDENTIAL_ENCRYPTION_KEY"
    )

    if not encryption_key:
        raise CredentialEncryptionError(
            "Credential encryption key is not configured."
        )

    try:

        return Fernet(
            encryption_key.encode("ascii")
        )

    except (ValueError, TypeError, UnicodeError):

        raise CredentialEncryptionError(
            "Credential encryption key is invalid."
        ) from None


@sensitive_variables("key", "padded")
def log_credential_key_diagnostics():
    """Report key format metadata after a preview credential failure, when enabled."""
    if os.getenv("CHANGEDESK_CREDENTIAL_DIAGNOSTICS") != "1":
        return

    key = os.getenv("CREDENTIAL_ENCRYPTION_KEY", "")
    decoded_length = None
    if key:
        try:
            padded = key + "=" * (-len(key) % 4)
            decoded_length = len(base64.b64decode(padded, altchars=b"-_", validate=True))
        except (binascii.Error, ValueError):
            pass

    try:
        get_fernet()
    except CredentialEncryptionError:
        fernet_initialized = False
    else:
        fernet_initialized = True

    logger.warning(
        "Preview credential key diagnostic: present=%s length=%s ascii=%s whitespace=%s "
        "quoted=%s decoded_length=%s fernet_initialized=%s",
        bool(key), len(key), key.isascii(), any(character.isspace() for character in key),
        len(key) >= 2 and key[0] == key[-1] and key[0] in ("'", '"'),
        decoded_length, fernet_initialized,
    )


# ==========================================
# Encrypt Credential
# ==========================================

def encrypt_credential(credential):

    if not isinstance(credential, str):
        raise CredentialEncryptionError(
            "Credential must be a string."
        )

    if not credential.strip():
        raise CredentialEncryptionError(
            "Credential cannot be empty."
        )

    fernet = get_fernet()

    try:

        encrypted_credential = fernet.encrypt(
            credential.encode("utf-8")
        )

        return encrypted_credential.decode("ascii")

    except (ValueError, TypeError, UnicodeError):

        raise CredentialEncryptionError(
            "Unable to encrypt credential."
        ) from None


# ==========================================
# Decrypt Credential
# ==========================================

def decrypt_credential(encrypted_credential):

    if not isinstance(encrypted_credential, str):
        raise CredentialEncryptionError(
            "Encrypted credential must be a string."
        )

    if not encrypted_credential.strip():
        raise CredentialEncryptionError(
            "Encrypted credential cannot be empty."
        )

    fernet = get_fernet()

    try:

        decrypted_credential = fernet.decrypt(
            encrypted_credential.encode("ascii")
        )

        return decrypted_credential.decode("utf-8")

    except (
        InvalidToken,
        ValueError,
        TypeError,
        UnicodeError
    ):

        raise CredentialEncryptionError(
            "Unable to decrypt credential."
        ) from None