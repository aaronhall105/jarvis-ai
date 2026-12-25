import copy
import secrets
import unittest
from unittest.mock import patch

from app.identity_policy import Permission

from app.personal_request_auth import (
    PersonalRequestVerifier,
    RequestAuthenticationError,
    sign_request,
)


class PersonalRequestAuthTests(unittest.TestCase):

    def setUp(self):
        self.secret = secrets.token_bytes(32)

        self.verifier = PersonalRequestVerifier(
            self.secret,
            {
                "account-a": "aaron",
                "account-b": "amber",
            },
            {
                "account-a": {
                    Permission.MEMORY_READ,
                    Permission.MEMORY_WRITE,
                },
                "account-b": {
                    Permission.MEMORY_READ,
                },
            },
        )

    def request(
        self,
        subject="account-a",
        operation="memory.search",
    ):
        return sign_request(
            self.secret,
            subject,
            operation,
            {"query": "drink"},
        )

    def test_valid_identity(self):
        principal = self.verifier.verify(
            self.request(),
            "memory.search",
        )

        self.assertEqual(principal.user_key, "aaron")
        self.assertTrue(principal.authenticated)

    def test_second_account(self):
        principal = self.verifier.verify(
            self.request("account-b"),
            "memory.search",
        )

        self.assertEqual(principal.user_key, "amber")

    def test_replay_denied(self):
        request = self.request()

        self.verifier.verify(
            request, "memory.search"
        )

        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                request, "memory.search"
            )

    def test_payload_tampering_denied(self):
        request = copy.deepcopy(self.request())
        request["payload"]["query"] = "private data"

        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                request, "memory.search"
            )

    def test_identity_tampering_denied(self):
        request = self.request()
        request["subject"] = "account-b"

        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                request, "memory.search"
            )

    def test_unknown_account_denied(self):
        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                self.request("unknown"),
                "memory.search",
            )

    def test_read_only_write_denied(self):
        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                self.request(
                    "account-b", "memory.save"
                ),
                "memory.save",
            )

    def test_wrong_secret_denied(self):
        request = sign_request(
            secrets.token_bytes(32),
            "account-a",
            "memory.search",
            {"query": "drink"},
        )

        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                request, "memory.search"
            )

    def test_expired_request_denied(self):
        with patch(
            "app.personal_request_auth.time.time",
            return_value=1000,
        ):
            request = self.request()

        with patch(
            "app.personal_request_auth.time.time",
            return_value=1100,
        ):
            with self.assertRaises(
                RequestAuthenticationError
            ):
                self.verifier.verify(
                    request, "memory.search"
                )

    def test_operation_mismatch_denied(self):
        with self.assertRaises(
            RequestAuthenticationError
        ):
            self.verifier.verify(
                self.request(),
                "memory.save",
            )


if __name__ == "__main__":
    unittest.main()
