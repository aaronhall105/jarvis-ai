"""Validate a dedicated TLS connection without sending any user input."""

import asyncio
import json
from uuid import uuid4

from aiohttp import ClientError
from homeassistant import config_entries
from homeassistant.helpers import selector
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import voluptuous as vol

from .assist_transport import assist_connection, assist_tls
from .const import (
    CONF_ASSIST_TOKEN,
    CONF_ASSIST_URL,
    CONF_SPOKEN_PROGRESS,
    CONF_TIMEOUT,
    CONF_URL,
    DOMAIN,
)


async def _probe(session, url, token):
    if not token:
        return False
    endpoint, headers = assist_connection(url, token, "")
    request_id = uuid4().hex
    async with (
        asyncio.timeout(8),
        session.post(
            endpoint,
            headers=headers,
            ssl=await asyncio.to_thread(assist_tls),
            allow_redirects=False,
            json={"request_id": request_id, "text": "Hello Jarvis"},
        ) as response,
    ):
        if response.status != 200:
            return False
        for _ in range(24):
            line = await response.content.readline()
            if not line or len(line) > 32768:
                return False
            msg = json.loads(line)
            if not isinstance(msg, dict) or msg.get("type") == "error":
                return False
            if msg.get("type") == "final":
                result = msg.get("result")
                return (
                    isinstance(result, dict)
                    and result.get("success") is True
                    and result.get("turn_id") == request_id
                    and result.get("response") == "Hello! I'm here and working."
                )
    return False


class JarvisPilotFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Create only a separate pilot entry. Keep the existing pipeline intact."""

    VERSION = 1

    async def async_step_user(self, user_input=None):
        if self._async_current_entries():
            return self.async_abort(reason="already_configured")
        errors = {}
        if user_input is not None:
            url = user_input[CONF_ASSIST_URL].rstrip("/")
            secret = user_input[CONF_ASSIST_TOKEN]
            try:
                ok = await _probe(async_get_clientsession(self.hass), url, secret)
            except (ClientError, OSError, ValueError):
                ok = False
            if ok:
                await self.async_set_unique_id(DOMAIN)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title="Jarvis Assist Pilot",
                    data={CONF_URL: url, CONF_TIMEOUT: 10},
                    options={
                        CONF_ASSIST_TOKEN: secret,
                        CONF_ASSIST_URL: url,
                        CONF_SPOKEN_PROGRESS: False,
                    },
                )
            errors["base"] = "cannot_connect"
        return self.async_show_form(
            step_id="user",
            errors=errors,
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ASSIST_URL): str,
                    vol.Required(CONF_ASSIST_TOKEN): selector.TextSelector(
                        selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
                    ),
                }
            ),
        )
