"""Entry point for the separately selectable, read-only Jarvis pilot."""

from homeassistant.const import Platform

from .assist_transport import assist_connection
from .const import CONF_ASSIST_TOKEN, CONF_ASSIST_URL, CONF_TOKEN, CONF_URL


async def async_setup_entry(hass, entry):
    """Never enable a fallback route, the dashboard, or a mobile credential."""
    token = entry.options.get(CONF_ASSIST_TOKEN)
    url = entry.options.get(CONF_ASSIST_URL)
    if not isinstance(token, str) or not token or not isinstance(url, str):
        return False
    if url != entry.data.get(CONF_URL) or any(
        conf.get(CONF_TOKEN) for conf in (entry.data, entry.options)
    ):
        return False
    try:
        assist_connection(url, token, "")
    except ValueError:
        return False
    await hass.config_entries.async_forward_entry_setups(entry, [Platform.CONVERSATION])
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, [Platform.CONVERSATION])
