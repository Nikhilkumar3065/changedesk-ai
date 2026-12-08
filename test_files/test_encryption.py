import os

from unittest.mock import patch

from cryptography.fernet import Fernet

from django.test import SimpleTestCase

from core.encryption import (
    encrypt_credential,
    decrypt_credential,
    CredentialEncryptionError,
)


class CredentialEncryptionTests(SimpleTestCase):

    def setUp(self):

        self.test_key = Fernet.generate_key().decode("ascii")

        self.env_patch = patch.dict(
            os.environ,
            {
                "CREDENTIAL_ENCRYPTION_KEY": self.test_key
            }
        )

        self.env_patch.start()

        self.addCleanup(self.env_patch.stop)

        self.sample_credential = "changedesk-test-credential"

    # Test 1: Credential encryption
    def test_encrypt_credential(self):

        encrypted = encrypt_credential(
            self.sample_credential
        )

        self.assertIsInstance(encrypted, str)

        self.assertNotEqual(
            encrypted,
            self.sample_credential
        )

        self.assertNotIn(
            self.sample_credential,
            encrypted
        )

    # Test 2: Credential decryption
    def test_decrypt_credential(self):

        encrypted = encrypt_credential(
            self.sample_credential
        )

        decrypted = decrypt_credential(encrypted)

        self.assertEqual(
            decrypted,
            self.sample_credential
        )

    # Test 3: Randomized encryption
    def test_randomized_encryption(self):

        encrypted_one = encrypt_credential(
            self.sample_credential
        )

        encrypted_two = encrypt_credential(
            self.sample_credential
        )

        self.assertNotEqual(
            encrypted_one,
            encrypted_two
        )

        self.assertEqual(
            decrypt_credential(encrypted_one),
            decrypt_credential(encrypted_two)
        )

    # Test 4: Invalid encrypted data
    def test_invalid_encrypted_data(self):

        with self.assertRaises(CredentialEncryptionError):

            decrypt_credential(
                "invalid-encrypted-data"
            )

    # Test 5: Wrong encryption key
    def test_wrong_encryption_key(self):

        encrypted = encrypt_credential(
            self.sample_credential
        )

        wrong_key = Fernet.generate_key().decode("ascii")

        with patch.dict(
            os.environ,
            {"CREDENTIAL_ENCRYPTION_KEY": wrong_key}
        ):

            with self.assertRaises(CredentialEncryptionError):

                decrypt_credential(encrypted)

    # Test 6: Missing encryption key
    def test_missing_encryption_key(self):

        with patch.dict(
            os.environ,
            {"CREDENTIAL_ENCRYPTION_KEY": ""}
        ):

            with self.assertRaises(CredentialEncryptionError):

                encrypt_credential(
                    self.sample_credential
                )

    # Test 7: Invalid encryption key
    def test_invalid_encryption_key(self):

        with patch.dict(
            os.environ,
            {"CREDENTIAL_ENCRYPTION_KEY": "invalid-key"}
        ):

            with self.assertRaises(CredentialEncryptionError):

                encrypt_credential(
                    self.sample_credential
                )

    # Test 8: Empty credential
    def test_empty_credential(self):

        for credential in ["", "   "]:

            with self.subTest(credential=credential):

                with self.assertRaises(
                    CredentialEncryptionError
                ):

                    encrypt_credential(credential)

    # Test 9: Invalid credential type
    def test_invalid_credential_type(self):

        for credential in [None, 12345, [], {}]:

            with self.subTest(credential=credential):

                with self.assertRaises(
                    CredentialEncryptionError
                ):

                    encrypt_credential(credential)

    # Test 10: Empty encrypted credential
    def test_empty_encrypted_credential(self):

        with self.assertRaises(CredentialEncryptionError):

            decrypt_credential("")

    # Test 11: Tampered encrypted credential
    def test_tampered_encrypted_credential(self):

        import base64

        encrypted = encrypt_credential(
            self.sample_credential
        )

        raw_data = bytearray(
            base64.urlsafe_b64decode(encrypted)
        )

        raw_data[-1] ^= 1

        tampered = base64.urlsafe_b64encode(
            raw_data
        ).decode("ascii")

        with self.assertRaises(CredentialEncryptionError):

            decrypt_credential(tampered)
