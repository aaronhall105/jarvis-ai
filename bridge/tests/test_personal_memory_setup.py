import json
import secrets
import tempfile
import unittest
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.memory_engine import MemoryEngine
from app.personal_memory_setup import configure_personal_memory
from app.personal_request_auth import sign_request


class PersonalMemorySetupTests(unittest.TestCase):

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.root = Path(directory.name)
        self.engine = MemoryEngine(
            str(self.root / "memory.db")
        )

        self.app = FastAPI()
        self.secret = secrets.token_hex(32)
        self.account = "a" * 32

        self.accounts = {
            self.account: {
                "owner": "aaron",
                "permissions": [
                    "memory.read",
                    "memory.write",
                ],
            }
        }

    def settings(self, **overrides):
        values = {
            "jarvis_personal_memory_enabled": True,
            "jarvis_personal_memory_secret": self.secret,
            "jarvis_personal_memory_accounts":
                json.dumps(self.accounts),
        }

        values.update(overrides)

        return Settings(
            _env_file=None,
            **values,
        )

    def configure(self, settings):
        return configure_personal_memory(
            self.app,
            settings,
            self.engine,
            self.root,
        )

    def test_disabled_by_default(self):
        settings = Settings(_env_file=None)

        self.assertFalse(
            settings.jarvis_personal_memory_enabled
        )

        self.assertFalse(
            self.configure(settings)
        )

        with TestClient(self.app) as client:
            response = client.post(
                "/api/personal/v1/memory/search",
                json={},
            )

        self.assertEqual(response.status_code, 404)

    def test_valid_configuration(self):
        self.assertTrue(
            self.configure(self.settings())
        )

        self.assertTrue(
            (
                self.root /
                "jarvis_personal_replay.db"
            ).exists()
        )

        request = sign_request(
            bytes.fromhex(self.secret),
            self.account,
            "memory.search",
            {"query": "drink"},
        )

        with TestClient(self.app) as client:
            response = client.post(
                "/api/personal/v1/memory/search",
                json=request,
            )

        self.assertEqual(response.status_code, 200)

    def test_invalid_secret(self):
        with self.assertRaises(ValueError):
            self.configure(
                self.settings(
                    jarvis_personal_memory_secret="invalid"
                )
            )

    def test_empty_accounts(self):
        with self.assertRaises(ValueError):
            self.configure(
                self.settings(
                    jarvis_personal_memory_accounts="{}"
                )
            )

    def test_invalid_account_id(self):
        accounts = {
            "Aaron": self.accounts[self.account]
        }

        with self.assertRaises(ValueError):
            self.configure(
                self.settings(
                    jarvis_personal_memory_accounts=
                        json.dumps(accounts)
                )
            )

    def test_admin_permission_rejected(self):
        self.accounts[self.account][
            "permissions"
        ] = ["admin"]

        with self.assertRaises(ValueError):
            self.configure(self.settings())

    def test_duplicate_owner_rejected(self):
        self.accounts["b" * 32] = {
            "owner": "aaron",
            "permissions": ["memory.read"],
        }

        with self.assertRaises(ValueError):
            self.configure(self.settings())

    def test_secret_redacted(self):
        settings = self.settings()

        self.assertNotIn(
            self.secret,
            repr(settings.jarvis_personal_memory_secret),
        )


if __name__ == "__main__":
    unittest.main()
