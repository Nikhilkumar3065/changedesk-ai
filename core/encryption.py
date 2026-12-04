import os

from cryptography.fernet import Fernet, InvalidToken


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