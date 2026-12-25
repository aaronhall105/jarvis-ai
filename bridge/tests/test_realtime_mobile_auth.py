import unittest

from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from test_realtime_voice import AuthClient, module


class RealtimeMobileAuthTests(
    unittest.IsolatedAsyncioTestCase
):

    def make_proxy(self, enabled=False):
        config = module.RealtimeVoiceConfig(
            enabled=enabled,
            api_key="synthetic-api-key",
            mobile_token="synthetic-mobile-token",
            voice_pe_token="unused-test-token",
            model="gpt-realtime",
            voice="marin",
            user_id="aaron",
            user_name="Aaron",
            user_is_admin=True,
            transcription_prompt="Jarvis",
        )

        return module.RealtimeVoiceProxy(config)

    async def authenticate(
        self,
        owner,
        token="synthetic-mobile-token",
        **claims,
    ):
        proxy = self.make_proxy()

        client = AuthClient({
            "type": "auth",
            "client_kind": "mobile",
            "token": token,
            **claims,
        })

        brain = AsyncMock()

        with patch(
            "app.config.get_settings",
            return_value=SimpleNamespace(
                jarvis_integrations_owner_principal=owner
            ),
        ):
            await proxy.handle(client, brain)

        brain.assert_not_awaited()

        return client

    async def test_invalid_token_rejected(self):
        client = await self.authenticate(
            "aaron",
            token="invalid",
        )

        self.assertEqual(client.close_code, 4403)

    async def test_missing_token_rejected(self):
        client = await self.authenticate(
            "aaron",
            token="",
        )

        self.assertEqual(client.close_code, 4403)

    async def test_missing_owner_rejected(self):
        client = await self.authenticate("")

        self.assertEqual(client.close_code, 4403)

    async def test_unknown_owner_rejected(self):
        client = await self.authenticate("guest")

        self.assertEqual(client.close_code, 4403)

    async def test_valid_owner_admitted(self):
        client = await self.authenticate("aaron")

        # Authentication succeeded and reached
        # the deliberately disabled provider check.
        self.assertEqual(client.close_code, 4410)

    async def test_second_owner_admitted(self):
        client = await self.authenticate("amber")

        self.assertEqual(client.close_code, 4410)

    async def test_client_cannot_supply_missing_owner(self):
        client = await self.authenticate(
            "",
            user_id="aaron",
            user_name="Aaron",
            user_is_admin=True,
        )

        self.assertEqual(client.close_code, 4403)

    async def test_client_cannot_override_unknown_owner(self):
        client = await self.authenticate(
            "guest",
            user_id="amber",
            user_name="Amber",
            user_is_admin=True,
        )

        self.assertEqual(client.close_code, 4403)


    async def verify_session_identity(self, owner, claimed_owner):
        proxy = self.make_proxy(enabled=True)

        observed = {}

        async def observe(metadata):
            observed.update(metadata)

        proxy.interaction_session_started = observe

        client = AuthClient({
            "type": "auth",
            "client_kind": "mobile",
            "token": "synthetic-mobile-token",
            "user_id": claimed_owner,
            "user_name": claimed_owner.capitalize(),
            "user_is_admin": True,
        })

        brain = AsyncMock()

        with patch(
            "app.config.get_settings",
            return_value=SimpleNamespace(
                jarvis_integrations_owner_principal=owner
            ),
        ), patch.object(
            module,
            "_load_websocket_connect",
            side_effect=RuntimeError("Synthetic provider blocked"),
        ):
            await proxy.handle(client, brain)

        self.assertEqual(observed["user_id"], owner)
        self.assertEqual(
            observed["user_name"],
            owner.capitalize(),
        )
        self.assertFalse(observed["user_is_admin"])

        self.assertTrue(
            any(
                message.get("type") == "auth.ok"
                for message in client.messages
            )
        )

        brain.assert_not_awaited()

    async def test_aaron_identity_cannot_be_overridden(self):
        await self.verify_session_identity("aaron", "amber")

    async def test_amber_identity_cannot_be_overridden(self):
        await self.verify_session_identity("amber", "aaron")


if __name__ == "__main__":
    unittest.main()
