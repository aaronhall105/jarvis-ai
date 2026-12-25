"""Native Jarvis Intelligence integration."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from .llm_api import JarvisIntelligenceAPI

DOMAIN = "jarvis_intelligence"


async def async_setup(
    hass: HomeAssistant,
    config: dict,
) -> bool:
    """Register native Jarvis intelligence tools."""

    api = JarvisIntelligenceAPI(
        hass=hass,
        id=DOMAIN,
        name="Jarvis Intelligence",
        requires_admin=False,
    )

    unregister = llm.async_register_api(hass, api)

    hass.data[DOMAIN] = {
        "unregister": unregister,
    }

    return True
