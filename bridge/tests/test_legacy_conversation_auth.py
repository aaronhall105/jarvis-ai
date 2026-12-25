import ast
import hashlib
import logging
import secrets
import unittest

from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from fastapi import FastAPI, Header, HTTPException
from fastapi.testclient import TestClient

from app.user_context import scope_conversation_id


class LegacyConversationAuthTests(unittest.TestCase):

    def setUp(self):
        self.app = FastAPI()
        self.token = secrets.token_hex(32)

        self.settings = SimpleNamespace(
            jarvis_mobile_voice_token=self.token,
            jarvis_integrations_owner_principal="aaron",
        )

        self.conversations = SimpleNamespace(
            list_conversations=AsyncMock(return_value=[]),
            get_conversation=AsyncMock(return_value=None),
            get_messages=AsyncMock(return_value=[]),
            delete_conversation=AsyncMock(return_value=True),
        )

        self.followups = SimpleNamespace(
            cancel_for_conversation=AsyncMock(return_value=0)
        )

        self.dialogue = SimpleNamespace(
            delete=AsyncMock()
        )

        namespace = {
            "app": self.app,
            "Header": Header,
            "HTTPException": HTTPException,
            "settings": self.settings,
            "secrets": secrets,
            "hashlib": hashlib,
            "logger": logging.getLogger("security-test"),
            "conversations": self.conversations,
            "followups": self.followups,
            "dialogue": self.dialogue,
            "scope_conversation_id": scope_conversation_id,
        }

        source = Path("bridge/app/main.py")
        tree = ast.parse(source.read_text())

        names = {
            "_safe_token_fingerprint",
            "_require_mobile_integration_principal",
            "list_conversations",
            "get_conversation",
            "delete_conversation",
        }

        selected = [
            node for node in tree.body
            if isinstance(
                node,
                (ast.FunctionDef, ast.AsyncFunctionDef),
            )
            and node.name in names
        ]

        self.assertEqual(len(selected), len(names))

        module = ast.Module(
            body=selected,
            type_ignores=[],
        )

        exec(
            compile(module, str(source), "exec"),
            namespace,
        )

        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

        self.headers = {
            "Authorization": "Bearer " + self.token
        }

    def test_unsigned_listing_denied(self):
        response = self.client.get("/api/conversations")
        self.assertEqual(response.status_code, 403)
        self.conversations.list_conversations.assert_not_awaited()

    def test_unsigned_retrieval_denied(self):
        response = self.client.get("/api/conversations/test")
        self.assertEqual(response.status_code, 403)
        self.conversations.get_conversation.assert_not_awaited()

    def test_unsigned_deletion_denied(self):
        response = self.client.delete("/api/conversations/test")
        self.assertEqual(response.status_code, 403)
        self.conversations.delete_conversation.assert_not_awaited()

    def test_invalid_token_denied(self):
        response = self.client.get(
            "/api/conversations",
            headers={"Authorization": "Bearer invalid"},
        )
        self.assertEqual(response.status_code, 403)

    def test_authenticated_listing(self):
        response = self.client.get(
            "/api/conversations",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.conversations.list_conversations.assert_awaited_once_with(
            limit=50,
            conversation_id_prefix="usr:aaron:",
        )

    def test_identity_override_ignored(self):
        response = self.client.get(
            "/api/conversations",
            headers=self.headers,
            params={
                "user_id": "amber",
                "user_name": "Amber",
            },
        )
        self.assertEqual(response.status_code, 200)
        self.conversations.list_conversations.assert_awaited_once_with(
            limit=50,
            conversation_id_prefix="usr:aaron:",
        )

    def test_cross_user_retrieval_isolated(self):
        response = self.client.get(
            "/api/conversations/usr:amber:test",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 404)
        self.conversations.get_conversation.assert_awaited_once_with(
            "usr:aaron:usr:amber:test"
        )

    def test_cross_user_deletion_isolated(self):
        response = self.client.delete(
            "/api/conversations/usr:amber:test",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 404)
        self.conversations.delete_conversation.assert_not_awaited()
        self.followups.cancel_for_conversation.assert_not_awaited()

    def test_unconfigured_owner_denied(self):
        self.settings.jarvis_integrations_owner_principal = ""
        response = self.client.get(
            "/api/conversations",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 503)

    def test_unknown_owner_denied(self):
        self.settings.jarvis_integrations_owner_principal = "guest"
        response = self.client.get(
            "/api/conversations",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 403)

    def test_second_configured_owner(self):
        self.settings.jarvis_integrations_owner_principal = "amber"
        response = self.client.get(
            "/api/conversations",
            headers=self.headers,
        )
        self.assertEqual(response.status_code, 200)
        self.conversations.list_conversations.assert_awaited_once_with(
            limit=50,
            conversation_id_prefix="usr:amber:",
        )


if __name__ == "__main__":
    unittest.main()
