import ast
import asyncio
import hashlib
import json
import logging
import secrets
import time
import unittest

from pathlib import Path
from types import SimpleNamespace
from collections.abc import AsyncIterator
from unittest.mock import AsyncMock

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field
from app.version import CORE_APPLICATION_VERSION, JARVIS_RELEASE


class TextCommandRequest(BaseModel):
    text: str
    user_id: str | None = None
    user_name: str | None = None
    user_is_admin: bool = False
    voice_mode: bool = False


class AIEngineError(Exception):
    pass


class LegacyAIAuthTests(unittest.TestCase):

    def setUp(self):
        self.app = FastAPI()
        self.mobile_token = secrets.token_hex(32)
        self.admin_token = secrets.token_hex(32)

        self.settings = SimpleNamespace(
            jarvis_mobile_voice_token=self.mobile_token,
            jarvis_integrations_owner_principal="aaron",
            jarvis_privileged_admin_token=self.admin_token,
        )

        self.execute = AsyncMock(
            return_value={
                "success": True,
                "response": "Synthetic response",
                "timings": {},
            }
        )

        namespace = {
            "app": self.app,
            "CORE_APPLICATION_VERSION": CORE_APPLICATION_VERSION,
            "JARVIS_RELEASE": JARVIS_RELEASE,
            "Header": Header,
            "HTTPException": HTTPException,
            "StreamingResponse": StreamingResponse,
            "TextCommandRequest": TextCommandRequest,
            "AIEngineError": AIEngineError,
            "AsyncIterator": AsyncIterator,
            "settings": self.settings,
            "secrets": secrets,
            "hashlib": hashlib,
            "asyncio": asyncio,
            "time": time,
            "json": json,
            "logger": logging.getLogger("security-test"),
            "_execute_ai_request": self.execute,
        }

        source = Path("bridge/app/main.py")
        tree = ast.parse(source.read_text())

        names = {
            "_safe_token_fingerprint",
            "_require_mobile_integration_principal",
            "_privileged_admin_token_valid",
            "_authenticate_legacy_ai_request",
            "assistant_ai",
            "assistant_ai_stream",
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

        exec(
            compile(
                ast.Module(
                    body=selected,
                    type_ignores=[],
                ),
                str(source),
                "exec",
            ),
            namespace,
        )

        self.client = TestClient(self.app)
        self.addCleanup(self.client.close)

        self.headers = {
            "Authorization":
                "Bearer " + self.mobile_token
        }

        self.payload = {
            "text": "Synthetic test",
            "user_id": "amber",
            "user_name": "Amber",
            "user_is_admin": True,
        }

    def post(self, headers=None, stream=False):
        path = "/api/assistant/ai"
        if stream:
            path += "/stream"

        return self.client.post(
            path,
            headers=headers or {},
            json=self.payload,
        )

    def assert_actor(self, owner, admin=False):
        self.execute.assert_awaited_once()

        call = self.execute.await_args
        request = call.args[0]

        self.assertEqual(request.user_id, owner)
        self.assertEqual(
            request.user_name,
            owner.capitalize(),
        )
        self.assertEqual(
            request.user_is_admin,
            admin,
        )
        self.assertEqual(
            call.kwargs["privilege_verified"],
            admin,
        )

    def test_unsigned_request_denied(self):
        self.assertEqual(self.post().status_code, 403)
        self.execute.assert_not_awaited()

    def test_unsigned_stream_denied(self):
        self.assertEqual(
            self.post(stream=True).status_code,
            403,
        )
        self.execute.assert_not_awaited()

    def test_invalid_token_denied(self):
        response = self.post({
            "Authorization": "Bearer invalid"
        })
        self.assertEqual(response.status_code, 403)
        self.execute.assert_not_awaited()

    def test_authenticated_identity(self):
        response = self.post(self.headers)
        self.assertEqual(response.status_code, 200)
        self.assert_actor("aaron")

    def test_forged_admin_denied(self):
        response = self.post(self.headers)
        self.assertEqual(response.status_code, 200)
        self.assert_actor("aaron", False)

    def test_valid_admin_credentials(self):
        response = self.post({
            **self.headers,
            "X-Jarvis-Admin-Token": self.admin_token,
        })
        self.assertEqual(response.status_code, 200)
        self.assert_actor("aaron", True)

    def test_admin_token_alone_denied(self):
        response = self.post({
            "X-Jarvis-Admin-Token": self.admin_token
        })
        self.assertEqual(response.status_code, 403)
        self.execute.assert_not_awaited()

    def test_invalid_admin_token(self):
        response = self.post({
            **self.headers,
            "X-Jarvis-Admin-Token": "invalid",
        })
        self.assertEqual(response.status_code, 200)
        self.assert_actor("aaron", False)

    def test_amber_cannot_become_admin(self):
        self.settings.jarvis_integrations_owner_principal = "amber"

        response = self.post({
            **self.headers,
            "X-Jarvis-Admin-Token": self.admin_token,
        })

        self.assertEqual(response.status_code, 200)
        self.assert_actor("amber", False)

    def test_unknown_principal_denied(self):
        self.settings.jarvis_integrations_owner_principal = "guest"

        response = self.post(self.headers)

        self.assertEqual(response.status_code, 403)
        self.execute.assert_not_awaited()

    def test_unconfigured_principal_denied(self):
        self.settings.jarvis_integrations_owner_principal = ""

        response = self.post(self.headers)

        self.assertEqual(response.status_code, 503)
        self.execute.assert_not_awaited()

    def test_authenticated_stream(self):
        response = self.post(
            self.headers,
            stream=True,
        )

        self.assertEqual(response.status_code, 200)

        events = [
            json.loads(line)
            for line in response.text.splitlines()
            if line.strip()
        ]

        self.assertTrue(
            any(event["type"] == "final" for event in events)
        )

        self.assert_actor("aaron", False)


if __name__ == "__main__":
    unittest.main()
