import secrets
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.identity_policy import Permission
from app.memory_engine import MemoryEngine
from app.personal_memory_service import PersonalMemoryService
from app.personal_memory_api import create_personal_memory_router
from app.personal_replay_store import PersonalReplayStore
from app.personal_request_auth import (
    PersonalRequestVerifier,
    sign_request,
)


class PersonalMemoryAPITests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        root = Path(directory.name)

        self.secret = secrets.token_bytes(32)

        self.engine = MemoryEngine(
            str(root / "memory.db")
        )

        self.verifier = PersonalRequestVerifier(
            self.secret,
            {
                "account-a": "aaron",
                "account-b": "amber",
                "account-c": "amber",
            },
            {
                "account-a": {
                    Permission.MEMORY_READ,
                    Permission.MEMORY_WRITE,
                },
                "account-b": {
                    Permission.MEMORY_READ,
                    Permission.MEMORY_WRITE,
                },
                "account-c": {
                    Permission.MEMORY_READ,
                },
            },
            replay_store=PersonalReplayStore(
                root / "replay.db"
            ),
        )

        app = FastAPI()

        app.include_router(
            create_personal_memory_router(
                PersonalMemoryService(self.engine),
                self.verifier,
            )
        )

        self.client = TestClient(app)
        self.addCleanup(self.client.close)

        self.prefix = "/api/personal/v1/memory"

    def signed(self, account, operation, payload):
        return sign_request(
            self.secret,
            account,
            operation,
            payload,
        )

    def save(self, account, value):
        return self.client.post(
            self.prefix + "/save",
            json=self.signed(
                account,
                "memory.save",
                {
                    "category": "preference",
                    "subject": "Favourite drink",
                    "content": value,
                },
            ),
        )

    def search(self, account):
        return self.client.post(
            self.prefix + "/search",
            json=self.signed(
                account,
                "memory.search",
                {"query": "drink"},
            ),
        )

    def test_save_and_retrieve(self):
        self.assertEqual(
            self.save("account-a", "Tea").status_code,
            200,
        )

        result = self.search("account-a")

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["count"], 1)

        self.assertEqual(
            result.json()["memories"][0]["content"],
            "Tea",
        )

    def test_cross_user_isolation(self):
        self.assertEqual(
            self.save("account-a", "Tea").status_code,
            200,
        )

        self.assertEqual(
            self.save("account-b", "Coffee").status_code,
            200,
        )

        for account, expected in (
            ("account-a", "Tea"),
            ("account-b", "Coffee"),
        ):
            response = self.search(account)
            self.assertEqual(response.status_code, 200)

            result = response.json()

            self.assertEqual(result["count"], 1)
            self.assertEqual(
                result["memories"][0]["content"],
                expected,
            )

    def test_unsigned_request_denied(self):
        response = self.client.post(
            self.prefix + "/search",
            json={"query": "drink"},
        )

        self.assertEqual(response.status_code, 403)

    def test_unknown_account_denied(self):
        self.assertEqual(
            self.search("unknown").status_code,
            403,
        )

    def test_read_only_write_denied(self):
        self.assertEqual(
            self.save("account-c", "Tea").status_code,
            403,
        )

    def test_owner_override_denied(self):
        response = self.client.post(
            self.prefix + "/search",
            json=self.signed(
                "account-b",
                "memory.search",
                {
                    "query": "drink",
                    "owner_key": "aaron",
                },
            ),
        )

        self.assertEqual(response.status_code, 422)

    def test_replayed_request_denied(self):
        request = self.signed(
            "account-a",
            "memory.search",
            {"query": "drink"},
        )

        for expected in (200, 403):
            response = self.client.post(
                self.prefix + "/search",
                json=request,
            )

            self.assertEqual(
                response.status_code,
                expected,
            )

    def test_tampered_request_denied(self):
        request = self.signed(
            "account-a",
            "memory.search",
            {"query": "drink"},
        )

        request["subject"] = "account-b"

        response = self.client.post(
            self.prefix + "/search",
            json=request,
        )

        self.assertEqual(response.status_code, 403)

    def test_oversized_request_denied(self):
        response = self.client.post(
            self.prefix + "/search",
            content=b"x" * 40000,
        )

        self.assertEqual(response.status_code, 413)

    def test_response_not_cached(self):
        response = self.search("account-a")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
            response.headers["cache-control"],
            "no-store",
        )

    def test_invalid_limit_denied(self):
        response = self.client.post(
            self.prefix + "/search",
            json=self.signed(
                "account-a",
                "memory.search",
                {
                    "query": "drink",
                    "limit": 1000,
                },
            ),
        )

        self.assertEqual(response.status_code, 422)


if __name__ == "__main__":
    unittest.main()
