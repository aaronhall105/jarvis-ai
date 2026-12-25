import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app.identity_policy import Permission
from app.personal_replay_store import PersonalReplayStore
from app.personal_request_auth import (
    PersonalRequestVerifier,
    RequestAuthenticationError,
    sign_request,
)


class PersonalReplayStoreTests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.path = Path(directory.name) / "replay.db"
        self.store = PersonalReplayStore(self.path)

    def test_first_request_accepted(self):
        self.assertTrue(
            self.store.claim("nonce", 1030, 1000)
        )

    def test_duplicate_rejected(self):
        self.assertTrue(
            self.store.claim("nonce", 1030, 1000)
        )
        self.assertFalse(
            self.store.claim("nonce", 1030, 1000)
        )

    def test_restart_preserves_protection(self):
        self.store.claim("nonce", 1030, 1000)

        restarted = PersonalReplayStore(self.path)

        self.assertFalse(
            restarted.claim("nonce", 1030, 1001)
        )

    def test_expired_request_rejected(self):
        self.assertFalse(
            self.store.claim("nonce", 999, 1000)
        )

    def test_expired_entries_removed(self):
        self.store.claim("nonce", 1030, 1000)

        self.assertTrue(
            self.store.claim("nonce", 1090, 1060)
        )

    def test_concurrent_claims(self):
        stores = [
            PersonalReplayStore(self.path)
            for _ in range(8)
        ]

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(
                lambda store: store.claim(
                    "concurrent", 1030, 1000
                ),
                stores,
            ))

        self.assertEqual(sum(results), 1)

    def test_verifier_restart_rejects_replay(self):
        secret = secrets.token_bytes(32)

        def verifier():
            return PersonalRequestVerifier(
                secret,
                {"account-a": "aaron"},
                {
                    "account-a": {
                        Permission.MEMORY_READ
                    }
                },
                replay_store=PersonalReplayStore(
                    self.path
                ),
            )

        request = sign_request(
            secret,
            "account-a",
            "memory.search",
            {"query": "drink"},
        )

        verifier().verify(
            request, "memory.search"
        )

        with self.assertRaises(
            RequestAuthenticationError
        ):
            verifier().verify(
                request, "memory.search"
            )


if __name__ == "__main__":
    unittest.main()
