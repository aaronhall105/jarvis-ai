"""Native Jarvis Intelligence integration."""

import logging

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm

from .context_registry import ContextRetrievalRegistry
from .llm_api import JarvisIntelligenceAPI
from .memory_config import (
    load_memory_client,
    load_memory_write_enabled,
)


DOMAIN = "jarvis_intelligence"
_LOGGER = logging.getLogger(__name__)


async def async_setup(
    hass: HomeAssistant,
    config: dict,
) -> bool:

    memory_client = None

    try:
        memory_client = await hass.async_add_executor_job(
            load_memory_client,
            hass.config.config_dir,
        )

    except Exception:
        _LOGGER.error("Jarvis personal memory configuration invalid; personal memory disabled.")

    write_enabled = memory_client is not None and await hass.async_add_executor_job(
        load_memory_write_enabled,
        hass.config.config_dir,
    )

    hass.data[DOMAIN] = {
        "memory_client": memory_client,
        "context_registry": ContextRetrievalRegistry(),
        "memory_write_enabled": write_enabled,
    }

    _LOGGER.info(
        "Jarvis permanent memory writing enabled=%s",
        write_enabled,
    )

    api = JarvisIntelligenceAPI(
        hass=hass,
        id=DOMAIN,
        name="Jarvis Intelligence",
        requires_admin=False,
    )

    unregister = llm.async_register_api(hass, api)

    hass.data[DOMAIN]["unregister"] = unregister

    _LOGGER.info(
        "Jarvis Intelligence loaded; personal memory configured=%s",
        memory_client is not None,
    )

    return True
