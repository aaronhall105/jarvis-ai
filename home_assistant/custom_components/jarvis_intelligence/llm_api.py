"""Native Home Assistant LLM tools for Jarvis."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import llm


DOMAIN = "jarvis_intelligence"


class IdentityStatusTool(llm.Tool):
    """Inspect the current Home Assistant account context."""

    name = "jarvis_native_identity"
    title = "Jarvis Native Identity"

    description = (
        "Check whether the current conversation has a "
        "resolved Home Assistant account context. "
        "This does not verify the physical speaker or "
        "grant access to personal information."
    )

    integration = DOMAIN

    annotations = llm.ToolAnnotations(
        read_only=True,
        destructive=False,
        idempotent=True,
        open_world=False,
    )

    async def async_call(
        self,
        hass: HomeAssistant,
        tool_input: llm.ToolInput,
        llm_context: llm.LLMContext,
    ) -> llm.ToolResult:

        context = llm_context.context

        user_id = (
            context.user_id
            if context is not None
            else None
        )

        user = (
            await hass.auth.async_get_user(user_id)
            if user_id
            else None
        )

        account_active = bool(
            user is not None
            and getattr(user, "is_active", False)
        )

        return llm.ToolResult(
            data={
                "integration": "jarvis_intelligence",
                "version": "0.1.0",
                "context_available": context is not None,
                "user_id_present": bool(user_id),
                "account_resolved": user is not None,
                "account_active": account_active,
                "system_generated_account": bool(
                    getattr(user, "system_generated", False)
                ),
                "device_context_present": bool(
                    llm_context.device_id
                ),
                "platform": llm_context.platform,
                "speaker_verified": False,
                "personal_access_authorised": False,
                "access_level": "household",
                "message": (
                    "Account context is diagnostic only. "
                    "Personal access requires additional "
                    "trusted identity enforcement."
                ),
            }
        )


class JarvisIntelligenceAPI(llm.API):
    """Expose native Jarvis tools to conversation agents."""

    async def async_get_api_instance(
        self,
        llm_context: llm.LLMContext,
    ) -> llm.APIInstance:

        return llm.APIInstance(
            api=self,
            api_prompt=(
                "Use Jarvis Intelligence tools according "
                "to their descriptions. Never interpret "
                "account context as proof of speaker "
                "identity or personal authorisation."
            ),
            llm_context=llm_context,
            tools=[
                IdentityStatusTool(),
            ],
        )
