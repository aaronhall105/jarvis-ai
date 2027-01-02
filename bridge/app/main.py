import asyncio
import hashlib
import os
import sys
import threading
import traceback
import json
import logging
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone
from email.utils import getaddresses, parseaddr
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlencode

from fastapi import FastAPI, Header, HTTPException, Query, Request, WebSocket
from fastapi.responses import (
    FileResponse,
    HTMLResponse,
    JSONResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)
from pydantic import BaseModel, Field

from app.admin_engine import AdminEngine
from app.action_proposals import ActionProposalService
from app.agent_planner import PlanStatus
from app.ai_engine import AIEngine, AIEngineError
from app.code_awareness import CodeAwarenessEngine
from app.config import get_settings
from app.connectors.credentials import redact_request_target
from app.conversation_engine import ConversationEngine
from app.dialogue_manager import DialogueManager, bare_confirmation
from app.document_reader import exact_evidence_answer, validate_model_evidence
from app.email_assistant import EmailAssistantPolicyEngine
from app.email_semantic_routing import (
    EmailCleanupClause,
    EmailCleanupIntent,
    EmailReadIntent,
    classify_email_cleanup,
    classify_email_read,
    grounded_sender_candidates,
    provider_from_text,
)
from app.executive_agent import ExecutiveConfig, ExecutiveRoute, ExecutiveTaskStore
from app.external_agent_runtime import ExternalAgentRuntime
from app.public_browser import browser_reply
from app.followup_engine import FollowUpEngine
from app.intent_engine import IntentEngine, IntentError
from app.house_awareness import HouseAwarenessEngine
from app.owner_calendar import Appointment, create as create_calendar_event, schedule
from app import food_transfer, tesco_control, tesco_orders
from app.owner_shopping import ShoppingChange, edit_shopping, shopping_snapshot
from app.home_assistant import (
    HomeAssistantClient,
    connection_test_with_timeout,
)
from app.home_experience import HomeExperienceService
from app.room_occupancy import RoomOccupancyEngine, RoomOccupancyPolicy
from app.logging_config import configure_logging
from app.memory_engine import MemoryEngine
from app.person_room_context import (
    resolve_person_room,
    room_followup_person,
)
from app.pending_interactions import PendingInteractionKind, PendingInteractionService
from app.self_improvement import SelfImprovementEngine
from app.development_requests import DevelopmentRequestError
from app.memory_models import (
    SaveMemoryRequest,
    SearchMemoryRequest,
)
from app.registry import RegistryEngine
from app.realtime_voice import RealtimeVoiceProxy
from app.realtime_turn_ledger import RealtimeTurnLedger
from app.response_presentation import present_user_response
from app.tool_engine import ToolEngine
from app.task_centre import TaskCentre
from app.tone_engine import ToneEngine
from app.user_context import UserContext, scope_conversation_id
from app.speech_corrections import SpeechCorrectionEngine
from app.speculative_reads import (
    SpeculativeReadCoordinator,
    ToolEffectRegistry,
    classify_core_tools,
)
from app.runtime_observability import configuration_report, runtime_metrics
from app.system_diagnostics import build_voice_reliability_report
from app.version import CORE_APPLICATION_VERSION, JARVIS_RELEASE
from app.working_context import (
    ReferenceQuery,
    ReferenceStatus,
    ResultIntelligence,
    WorkingContextService,
    classify_context_followup,
    common_numeric_metric,
    make_context_object,
)

settings = get_settings()
configure_logging(settings.jarvis_log_level)
logger = logging.getLogger("jarvis-core")
data_directory = Path(os.getenv("JARVIS_DATA_DIR", "/app/data"))


class _UvicornOAuthAccessFilter(logging.Filter):
    """Keep callback codes and state out of Uvicorn request-line logs."""

    def filter(self, record: logging.LogRecord) -> bool:
        arguments = record.args
        if isinstance(arguments, tuple) and len(arguments) >= 3:
            request_target = arguments[2]
            if isinstance(request_target, str) and "?" in request_target:
                safe = list(arguments)
                safe[2] = redact_request_target(request_target)
                record.args = tuple(safe)
        return True


logging.getLogger("uvicorn.access").addFilter(_UvicornOAuthAccessFilter())

home_assistant = HomeAssistantClient(
    base_url=settings.home_assistant_url,
    token=settings.home_assistant_token,
)

registry = RegistryEngine(home_assistant)
tools = ToolEngine(home_assistant, registry)
occupancy_engine = RoomOccupancyEngine(
    database_path=str(data_directory / "jarvis_room_occupancy.db"),
    policy=RoomOccupancyPolicy(
        strong_persistence_seconds=settings.jarvis_occupancy_strong_persistence_seconds,
        motion_persistence_seconds=settings.jarvis_occupancy_motion_persistence_seconds,
        clear_confirmation_seconds=settings.jarvis_occupancy_clear_confirmation_seconds,
        disconnected_stale_seconds=settings.jarvis_occupancy_disconnected_stale_seconds,
    ),
)
code_awareness = CodeAwarenessEngine.from_environment()
tone_engine = ToneEngine()
memory = MemoryEngine(
    database_path=str(data_directory / "jarvis_memory.db"),
)
conversations = ConversationEngine(
    database_path=str(data_directory / "jarvis_conversations.db"),
)
dialogue = DialogueManager(
    database_path=str(data_directory / "jarvis_dialogue.db"),
)
working_context = WorkingContextService(dialogue)
improvement = SelfImprovementEngine(
    database_path=str(data_directory / "jarvis_improvement.db"),
    enabled=settings.jarvis_self_improvement_enabled,
    auto_prepare=settings.jarvis_self_improvement_auto_prepare,
    repeat_threshold=settings.jarvis_self_improvement_repeat_threshold,
    latency_failure_ms=settings.jarvis_self_improvement_latency_failure_ms,
    core_version=CORE_APPLICATION_VERSION,
)
awareness = HouseAwarenessEngine(
    client=home_assistant,
    registry=registry,
    tools=tools,
    database_path=str(data_directory / "jarvis_house_awareness.db"),
    enabled=settings.jarvis_awareness_enabled,
    retention_days=settings.jarvis_awareness_retention_days,
    proactive_enabled=settings.jarvis_proactive_enabled,
    proactive_min_importance=settings.jarvis_proactive_min_importance,
    proactive_target=settings.jarvis_proactive_target,
    proactive_cooldown_seconds=settings.jarvis_proactive_cooldown_seconds,
    # v19 ProactiveEngine is the sole notification authority. House Awareness
    # remains the grounded event/state substrate and never delivers in parallel.
    direct_proactive_delivery=False,
    state_observer=occupancy_engine.observe_mapping,
    source_health_observer=occupancy_engine.set_source_connected,
)
admin = AdminEngine(
    client=home_assistant,
    database_path=str(data_directory / "jarvis_admin.db"),
    enabled=settings.jarvis_admin_mode_enabled,
    confirmation_ttl_seconds=settings.jarvis_admin_confirmation_ttl_seconds,
)
external_agent = ExternalAgentRuntime(
    api_key=settings.openai_api_key,
    web_model=settings.jarvis_web_search_model,
    external_enabled=settings.jarvis_external_agent_enabled,
    browser_enabled=settings.jarvis_playwright_enabled,
    web_enabled=(settings.jarvis_external_agent_enabled and settings.jarvis_web_search_enabled),
    home_assistant=home_assistant,
    tools=tools,
    admin=admin,
    health_ttl_seconds=settings.jarvis_connector_health_ttl_seconds,
    connector_timeout_seconds=settings.jarvis_connector_timeout_seconds,
    credential_encryption_key=settings.jarvis_credential_encryption_key,
    google_oauth_client_id=settings.jarvis_google_oauth_client_id,
    google_oauth_client_secret=settings.jarvis_google_oauth_client_secret,
    google_oauth_redirect_uri=settings.jarvis_google_oauth_redirect_uri,
    google_android_return_uri=settings.jarvis_google_android_return_uri,
    microsoft_client_id=settings.jarvis_microsoft_client_id,
    microsoft_client_secret=settings.jarvis_microsoft_client_secret,
    microsoft_redirect_uri=settings.jarvis_microsoft_redirect_uri,
    microsoft_authority=settings.jarvis_microsoft_authority,
    microsoft_android_return_uri=settings.jarvis_microsoft_android_return_uri,
    data_directory=data_directory,
)
email_policies = EmailAssistantPolicyEngine(
    data_directory / "jarvis_email_policies.db",
    external_agent.registry,
    conversations=conversations,
    notifier=tools.send_mobile_notification,
    focus_recorder=dialogue.record_email_notification_focus,
    account_resolver=external_agent.email_accounts,
)
external_agent.set_email_policy_engine(email_policies)
followups = FollowUpEngine(
    database_path=str(data_directory / "jarvis_followups.db"),
    conversations=conversations,
    states=tools,
    external_evaluator=(external_agent if settings.jarvis_external_agent_enabled else None),
    receipts=external_agent.receipts,
    notifier=tools.send_mobile_notification,
)


async def _persist_external_monitor(
    conversation_id: str,
    payload: Mapping[str, object],
    polling_interval_seconds: int,
    request_id: str | None,
) -> Mapping[str, object]:
    return await followups.create(
        conversation_id=conversation_id,
        kind="external_monitor",
        payload=dict(payload),
        due_at=(datetime.now(timezone.utc) + timedelta(seconds=polling_interval_seconds)),
        idempotency_key=request_id,
        principal_id=str(payload.get("principal_id") or "").strip() or None,
        capability_id=str(payload.get("capability_id") or "personal.monitor"),
    )


async def _list_external_monitors_for_conversation(
    conversation_id: str,
    status: str | None,
    limit: int,
) -> Sequence[Mapping[str, object]]:
    return await followups.list(
        conversation_id=conversation_id,
        kind="external_monitor",
        status=status,
        limit=limit,
    )


async def _cancel_external_monitor_for_conversation(
    conversation_id: str,
    job_id: str,
) -> Mapping[str, object] | None:
    return await followups.cancel(
        job_id,
        kind="external_monitor",
        conversation_id=conversation_id,
    )


external_agent.set_monitor_creator(
    _persist_external_monitor,
    lookup=followups.get_by_idempotency_key,
    lister=_list_external_monitors_for_conversation,
    canceller=_cancel_external_monitor_for_conversation,
)
intents = IntentEngine(registry, tools)
speech_corrections = SpeechCorrectionEngine(str(data_directory / "jarvis_speech_corrections.db"))
executive_store = ExecutiveTaskStore(data_directory / "jarvis_executive_tasks.db")
ai = AIEngine(
    api_key=settings.openai_api_key,
    model=settings.openai_model,
    registry=registry,
    tools=tools,
    memory=memory,
    conversations=conversations,
    admin=admin,
    dialogue=dialogue,
    awareness=awareness,
    code_awareness=code_awareness,
    improvement=improvement,
    speech_corrections=speech_corrections,
    # The runtime is always present for durable Home Assistant write receipts.
    # Its own enabled flag independently controls optional external-agent tools.
    external_runtime=external_agent,
    executive_config=ExecutiveConfig(
        enabled=settings.jarvis_executive_enabled,
        router_enabled=settings.jarvis_model_router_enabled,
        model=settings.jarvis_executive_model,
        reasoning=settings.jarvis_executive_reasoning,
        max_reasoning=settings.jarvis_executive_max_reasoning,
        timeout_seconds=settings.jarvis_executive_timeout_seconds,
        websocket_enabled=settings.jarvis_executive_websocket_enabled,
    ),
    executive_store=executive_store,
)
task_centre = TaskCentre(
    database_path=data_directory / "jarvis_task_centre.db",
    followups=followups,
    executive_store=executive_store,
    planner=external_agent.planner,
    email_policies=email_policies,
    notifier=tools.send_mobile_notification,
    legacy_task_path=data_directory / "jarvis_tasks.db",
    legacy_recurring_path=data_directory / "jarvis_recurring_schedules.db",
)
action_proposals = ActionProposalService(
    runtime=external_agent,
    task_centre=task_centre,
    ttl_seconds=settings.jarvis_admin_confirmation_ttl_seconds,
)
external_agent.set_action_proposal_creator(action_proposals.propose_capability)
pending_interactions = PendingInteractionService(
    dialogue=dialogue,
    action_proposals=action_proposals,
    ttl_seconds=settings.jarvis_admin_confirmation_ttl_seconds,
)
task_centre.set_pending_interaction_service(pending_interactions)

_external_agent_state: dict[str, object] = {
    "initialized": False,
    "error": None,
}


realtime_turn_ledger = RealtimeTurnLedger(data_directory / "jarvis_realtime_turns.db")

realtime_voice = RealtimeVoiceProxy.from_environment(
    turn_ledger=realtime_turn_ledger,
)


async def _speculative_get_entity_state(arguments: Mapping[str, Any]) -> dict[str, Any]:
    entity_id = str(arguments.get("entity_id") or "").strip()
    if not entity_id or "." not in entity_id:
        raise ValueError("A valid entity identity is required.")
    result = await tools.get_entity_state(entity_id)
    return {"tool": "get_entity_state", "arguments": dict(arguments), "result": result}


async def _speculative_search_entity_states(arguments: Mapping[str, Any]) -> dict[str, Any]:
    domain = str(arguments["domain"]) if arguments.get("domain") is not None else None
    area_id = str(arguments["area_id"]) if arguments.get("area_id") is not None else None
    state_filter = (
        str(arguments["state_filter"]) if arguments.get("state_filter") is not None else None
    )
    result = await tools.search_entity_states(
        str(arguments.get("query") or ""),
        domain=domain,
        area_id=area_id,
        state_filter=state_filter,
        limit=int(arguments.get("limit", 12)),
    )
    return {"tool": "search_entity_states", "arguments": dict(arguments), "result": result}


async def _speculative_list_area_states(arguments: Mapping[str, Any]) -> dict[str, Any]:
    area_id = str(arguments.get("area_id") or "").strip()
    if not area_id:
        raise ValueError("An exact area identity is required.")
    result = await tools.list_area_states(
        area_id,
        domain=str(arguments["domain"]) if arguments.get("domain") is not None else None,
        state_filter=(
            str(arguments["state_filter"]) if arguments.get("state_filter") is not None else None
        ),
        limit=int(arguments.get("limit", 30)),
    )
    return {"tool": "list_area_states", "arguments": dict(arguments), "result": result}


async def _speculative_inspect_presence(arguments: Mapping[str, Any]) -> dict[str, Any]:
    reference = str(arguments.get("reference") or "").strip()
    if not reference:
        raise ValueError("An exact person reference is required.")
    result = await tools.inspect_presence(reference)
    return {"tool": "inspect_presence", "arguments": dict(arguments), "result": result}


speculative_tool_effects = ToolEffectRegistry()
classify_core_tools(speculative_tool_effects)
speculative_tool_effects.register_read(
    "get_entity_state",
    _speculative_get_entity_state,
    provider="home_assistant",
)
speculative_tool_effects.register_read(
    "search_entity_states",
    _speculative_search_entity_states,
    provider="home_assistant",
)
speculative_tool_effects.register_read(
    "list_area_states",
    _speculative_list_area_states,
    provider="home_assistant",
)
speculative_tool_effects.register_read(
    "inspect_presence",
    _speculative_inspect_presence,
    provider="home_assistant",
)
speculative_reads = SpeculativeReadCoordinator(
    speculative_tool_effects.read_projection(),
    enabled=realtime_voice.config.speculative_reads_enabled,
)
ai.set_speculative_read_coordinator(speculative_reads)


async def _handle_provisional_transcript(
    text: str,
    metadata: dict[str, Any],
) -> None:
    """Plan at most one read candidate for one authenticated utterance."""

    session_id = str(metadata.get("session_id") or "").strip()
    generation = int(metadata.get("speculation_generation") or 0)
    if not session_id or generation <= 0:
        return
    if not speculative_reads.reserve_planning(session_id, generation):
        return
    actor = UserContext.from_request(
        user_id=str(metadata.get("user_id") or "") or None,
        user_name=str(metadata.get("user_name") or "") or None,
        user_is_admin=bool(metadata.get("user_is_admin", False)),
        device_id=str(metadata.get("device_id") or "") or None,
        voice_mode=True,
        privilege_verified=bool(metadata.get("user_is_admin", False)),
        area_id=str(metadata.get("area_id") or "") or None,
    )
    _, storage_conversation_id = scope_conversation_id(
        str(metadata.get("conversation_id") or "") or None,
        actor.user_key,
    )
    try:
        plan = await ai.plan_provisional_read(
            text,
            actor=actor,
            session_id=session_id,
            conversation_id=storage_conversation_id,
            generation=generation,
            input_version=int(metadata.get("provisional_input_version") or 0),
        )
        if plan is None:
            runtime_metrics.increment("voice_speculation_rejected_unstable")
            return
        await speculative_reads.start(plan)
    finally:
        speculative_reads.release_planning(session_id, generation)


realtime_voice.provisional_transcript_handler = _handle_provisional_transcript


def _invalidate_speculative_session(session_id: str, generation: int) -> None:
    speculative_reads.invalidate_session(session_id, generation)


realtime_voice.speculation_invalidation_handler = _invalidate_speculative_session

_voice_pe_ducked_media: dict[str, dict[str, float]] = {}
_voice_pe_duck_lock = asyncio.Lock()


async def _duck_media_for_voice_pe(metadata: dict[str, object]) -> None:
    session_id = str(metadata.get("session_id") or "")
    area_id = str(metadata.get("area_id") or "")
    if not session_id or not area_id:
        return
    async with _voice_pe_duck_lock:
        entities = await tools.readable_entity_states(refresh=True)
        restored: dict[str, float] = {}
        for entity in entities:
            entity_id = str(entity.get("entity_id") or "")
            if (
                entity.get("domain") != "media_player"
                or entity.get("area_id") != area_id
                or entity.get("state") not in {"playing", "on", "buffering"}
                or "home_assistant_voice" in entity_id
                or entity_id.endswith(".everywhere")
            ):
                continue
            attributes = entity.get("attributes") or {}
            volume = attributes.get("volume_level") if isinstance(attributes, dict) else None
            if not isinstance(volume, (int, float)) or volume <= 0.08:
                continue
            restored[entity_id] = float(volume)
            await home_assistant.call_service(
                "media_player",
                "volume_set",
                entity_ids=[entity_id],
                service_data={"volume_level": max(0.05, float(volume) * 0.35)},
            )
        _voice_pe_ducked_media[session_id] = restored
        logger.info(
            "VOICE_PE_MEDIA_DUCK session=%s area=%s entities=%s",
            session_id,
            area_id,
            sorted(restored),
        )


async def _restore_media_after_voice_pe(metadata: dict[str, object]) -> None:
    session_id = str(metadata.get("session_id") or "")
    async with _voice_pe_duck_lock:
        restored = _voice_pe_ducked_media.pop(session_id, {})
        for entity_id, volume in restored.items():
            await home_assistant.call_service(
                "media_player",
                "volume_set",
                entity_ids=[entity_id],
                service_data={"volume_level": volume},
            )
        logger.info(
            "VOICE_PE_MEDIA_RESTORE session=%s entities=%s",
            session_id,
            sorted(restored),
        )


async def _proactive_interaction_started(metadata: dict[str, object]) -> None:
    await proactive_engine.voice_session_started(dict(metadata))


async def _proactive_interaction_ended(metadata: dict[str, object]) -> None:
    await proactive_engine.voice_session_ended(dict(metadata))


async def _interrupt_proactive_speech(metadata: dict[str, object]) -> None:
    await proactive_engine.voice_user_speech_started(dict(metadata))


realtime_voice.voice_pe_session_started = _duck_media_for_voice_pe
realtime_voice.voice_pe_session_ended = _restore_media_after_voice_pe
realtime_voice.interaction_session_started = _proactive_interaction_started
realtime_voice.interaction_session_ended = _proactive_interaction_ended
realtime_voice.interaction_user_speech_started = _interrupt_proactive_speech


async def _registry_transcription_prompt(metadata: dict[str, object]) -> str:
    snapshot = await registry.ensure_loaded()
    area_id = str(metadata.get("area_id") or "")
    device_areas = {
        str(device.get("id") or ""): str(device.get("area_id") or "") for device in snapshot.devices
    }
    weighted: list[tuple[int, str]] = []

    def add(priority: int, value: object) -> None:
        text = " ".join(str(value or "").replace("_", " ").split()).strip()
        if 2 <= len(text) <= 80:
            weighted.append((priority, text))

    add(100, "Jarvis")
    add(100, "Aaron")
    add(100, "Amber")
    add(100, "TV television")
    user_key = str(metadata.get("user_id") or "guest").strip().casefold() or "guest"
    for learned_term in await speech_corrections.prompt_terms(user_key):
        add(98, learned_term)
    for area in snapshot.areas:
        add(95, area.get("name"))
        for alias in area.get("aliases") or []:
            add(90, alias)
    for device in snapshot.devices:
        priority = 90 if str(device.get("area_id") or "") == area_id else 55
        add(priority, device.get("name_by_user"))
        add(priority - 5, device.get("name"))
    for entity in snapshot.entities:
        if entity.get("disabled_by") is not None:
            continue
        entity_id = str(entity.get("entity_id") or "")
        domain = entity_id.split(".", 1)[0]
        if domain not in {"light", "switch", "media_player", "climate", "script", "person"}:
            continue
        effective_area = str(
            entity.get("area_id") or device_areas.get(str(entity.get("device_id") or "")) or ""
        )
        priority = 85 if effective_area == area_id else 50
        add(priority, entity.get("name"))
        add(priority - 5, entity.get("original_name"))
        if "." in entity_id:
            add(priority - 10, entity_id.split(".", 1)[1])

    seen: set[str] = set()
    terms: list[str] = []
    base = realtime_voice.config.transcription_prompt.strip()
    prefix = "Household vocabulary: "
    for _, term in sorted(weighted, key=lambda item: (-item[0], item[1].casefold())):
        key = term.casefold()
        if key in seen:
            continue
        candidate_terms = ", ".join([*terms, term])
        candidate_prompt = ". ".join(part for part in [base, prefix + candidate_terms] if part)
        if len(candidate_prompt) > 1024:
            break
        seen.add(key)
        terms.append(term)
    prompt = ". ".join(part for part in [base, prefix + ", ".join(terms)] if part)
    logger.info(
        "VOICE_TRANSCRIPTION_VOCAB area=%s user=%s terms=%s characters=%s",
        area_id or "none",
        user_key,
        len(terms),
        len(prompt),
    )
    return prompt


realtime_voice.transcription_prompt_provider = _registry_transcription_prompt


class TextCommandRequest(BaseModel):
    text: str = Field(
        min_length=1,
        max_length=5000,
        examples=["Turn the living room lights off"],
    )
    conversation_id: str | None = None
    request_id: str | None = Field(default=None, min_length=1, max_length=128)
    user_id: str | None = None
    user_name: str | None = None
    user_is_admin: bool = False
    device_id: str | None = None
    area_id: str | None = None
    satellite_id: str | None = None
    voice_session_id: str | None = None
    voice_session_turn: int | None = None
    voice_endpoint_kind: str | None = None
    voice_mode: bool = False


class AgentPlanStepRequest(BaseModel):
    step_id: str = Field(min_length=1, max_length=100)
    title: str = Field(min_length=1, max_length=500)
    capability_id: str = Field(min_length=3, max_length=200)
    access: str = Field(default="read", pattern="^(read|write)$")
    evidence: str = Field(default="accepted", pattern="^(accepted|verified)$")
    arguments: dict[str, object] = Field(default_factory=dict)
    depends_on: list[str] = Field(default_factory=list, max_length=20)
    risk: str = Field(
        default="low",
        pattern="^(low|moderate|high|critical)$",
    )
    requires_confirmation: bool = False
    max_attempts: int = Field(default=1, ge=1, le=3)


class AgentPlanRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=200)
    goal: str = Field(min_length=1, max_length=2000)
    steps: list[AgentPlanStepRequest] = Field(min_length=2, max_length=12)
    start: bool = True


class AgentReplanRequest(BaseModel):
    goal: str | None = Field(default=None, min_length=1, max_length=2000)
    steps: list[AgentPlanStepRequest] = Field(min_length=1, max_length=12)
    start: bool = True


class ExecutiveSteerRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)


class ExternalMonitorRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=200)
    provider: str = Field(min_length=1, max_length=100)
    capability_id: str = Field(min_length=3, max_length=200)
    query: object | None = None
    operation: object | None = None
    arguments: dict[str, object] = Field(default_factory=dict)
    value_path: str | None = Field(default=None, max_length=300)
    comparison: object = "changed"
    polling_interval_seconds: int = Field(default=900, ge=10, le=2_592_000)
    label: str | None = Field(default=None, max_length=200)
    max_attempts: int = Field(default=3, ge=1, le=10)
    expires_at: str | None = Field(default=None, max_length=100)
    notify_if_unchanged: bool = False
    request_id: str | None = Field(default=None, min_length=1, max_length=128)


class GoogleOAuthStartRequest(BaseModel):
    features: list[str] = Field(
        default_factory=lambda: [
            "gmail_read",
            "gmail_write",
            "calendar_read",
            "calendar_write",
            "contacts_read",
        ],
        min_length=1,
        max_length=5,
    )


class MicrosoftOAuthStartRequest(BaseModel):
    """Calendar consent uses a separate identity record and no mail scopes."""

    connect: bool = True
    calendar: bool = False


class ImprovementActionRequest(BaseModel):
    code: str | None = Field(default=None, min_length=6, max_length=12)


class ImprovementCreateRequest(BaseModel):
    request: str = Field(min_length=3, max_length=2000)


class DevelopmentCreateRequest(ImprovementCreateRequest):
    request_id: str = Field(min_length=36, max_length=36)


class DevelopmentScopeRequest(BaseModel):
    source_sha: str = Field(pattern=r"^[0-9a-f]{40}$")
    source_findings: dict[str, dict[str, str]]
    acceptance_criteria: list[str] = Field(min_length=1)


class EvidencedImprovementRequest(BaseModel):
    """Bind a new candidate to an existing, preserved failure record."""

    failure_id: int = Field(gt=0)
    summary: str = Field(min_length=3, max_length=2000)
    affected_files: list[str] = Field(min_length=1, max_length=32)
    profile: Literal["python-v1", "android-presentation-v1", "watch-presentation-v1"] = "python-v1"
    review: dict[str, Any] | None = None
    reevaluate_candidate_id: int | None = Field(default=None, gt=0)


class PersonalTaskMutationRequest(BaseModel):
    request_id: str | None = Field(default=None, min_length=1, max_length=255)


class PersonalTaskRescheduleRequest(PersonalTaskMutationRequest):
    due_at: datetime
    timezone: str = Field(min_length=1, max_length=100)


class TaskNotificationPreferenceRequest(BaseModel):
    notify_on_completion: bool = False
    notify_on_failure: bool = False


class HomeActionRequest(BaseModel):
    request_id: str = Field(min_length=1, max_length=255)


class TaskSteerRequest(BaseModel):
    instruction: str = Field(min_length=1, max_length=2000)


class EmailRetentionCreateRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=300)
    retention_days: int = Field(default=30, ge=1, le=3650)
    interval_seconds: int = Field(default=86_400, ge=3600, le=2_592_000)
    request_id: str | None = Field(default=None, min_length=1, max_length=255)


class EmailRetentionChangeRequest(BaseModel):
    retention_days: int = Field(ge=1, le=3650)


class EmailAssistantSettingsRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=300)
    important_email_alerts: bool | None = None
    reply_alerts: bool | None = None
    inbox_cleanup: bool | None = None
    cleanup_dry_run: bool | None = None
    importance_threshold: str | None = Field(default=None, max_length=20)
    cleanup_mode: str | None = Field(default=None, max_length=20)
    cleanup_age_days: int | None = Field(default=None, ge=1, le=3650)
    protected_senders: list[str] | None = Field(default=None, max_length=100)
    poll_interval_seconds: int | None = Field(default=None, ge=60, le=3600)
    cleanup_interval_seconds: int | None = Field(default=None, ge=3600, le=2_592_000)


class ImportantOnlyInboxRequest(BaseModel):
    conversation_id: str = Field(min_length=1, max_length=300)
    enabled: bool
    recoverable_cleanup_authority: bool
    gmail_enabled: bool = True
    outlook_enabled: bool = True
    uncertain_action: str = Field(default="keep", max_length=20)
    allow_permanent_delete: bool = False
    audit_enabled: bool = True


async def _try_handle_personal_task(
    text: str,
    *,
    actor: UserContext,
    conversation_id: str,
    request_id: str | None,
    timezone_name: str,
    endpoint: str | None,
) -> dict[str, object] | None:
    """Route personal work through the single durable follow-up lifecycle."""

    command = await followups.handle_command(
        text,
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        timezone_name=timezone_name,
        request_id=request_id,
        device_id=actor.device_id,
        originating_endpoint=endpoint,
    )
    if not command.handled:
        return None
    result: dict[str, object] = {
        "success": command.success,
        "response": command.response,
        "intent": command.intent,
    }
    if command.details is not None:
        result.update(command.details)
    return result


_TASK_COMPLETION_NOTIFICATION_PATTERN = re.compile(
    r"\b(?:notify me|let me know|tell me)\b.*\b(?:when|once)\b.*"
    r"\b(?:you(?:'re| are|r)?\s+done|it(?:'s| is)?\s+(?:done|finished|complete)|"
    r"done|finished|completes?)\b",
    re.I,
)
_TASK_FAILURE_NOTIFICATION_PATTERN = re.compile(
    r"\b(?:notify me|let me know|tell me)\b.*\bif\b.*\b(?:it\s+)?fails?\b",
    re.I,
)
_TASK_NOTIFICATION_DISABLE_PATTERN = re.compile(
    r"\b(?:do not|don't|dont|stop)\s+notify(?:ing)?\s+me\b.*\b(?:this|that|task)\b",
    re.I,
)
_TASK_RETRY_PATTERN = re.compile(
    r"^\s*(?:please\s+)?(?:try|retry)(?:\s+(?:it|that|again))?(?:\s+please)?[.!?]*\s*$",
    re.I,
)


async def _try_handle_task_notification(
    text: str,
    *,
    actor: UserContext,
    conversation_id: str,
) -> dict[str, object] | None:
    """Bind deictic completion requests to durable work, never generic prose."""

    notify_completion = bool(_TASK_COMPLETION_NOTIFICATION_PATTERN.search(text))
    notify_failure = bool(_TASK_FAILURE_NOTIFICATION_PATTERN.search(text))
    disable = bool(_TASK_NOTIFICATION_DISABLE_PATTERN.search(text))
    if not notify_completion and not notify_failure and not disable:
        return None
    binding = await task_centre.bind_notification_from_conversation(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        notify_on_completion=False if disable else notify_completion,
        notify_on_failure=False if disable else notify_failure,
    )
    return {
        "success": True,
        "response": str(binding["response"]),
        "intent": (
            "task_notification_bound" if binding.get("bound") else "task_notification_needs_task"
        ),
        "task_notification": binding,
    }


async def _try_handle_task_retry(
    text: str,
    *,
    actor: UserContext,
    conversation_id: str,
) -> dict[str, object] | None:
    if _TASK_RETRY_PATTERN.fullmatch(text) is None:
        return None
    result = await task_centre.retry_from_conversation(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
    )
    if not result.get("handled"):
        return None
    task = result.get("task") if isinstance(result.get("task"), Mapping) else None
    if (
        task is not None
        and task.get("task_type") == "email_cleanup"
        and task.get("status") == "WAITING_FOR_YOU"
    ):
        metadata = task.get("metadata") if isinstance(task.get("metadata"), Mapping) else {}
        action_context = [
            dict(item)
            for item in metadata.get("bulk_action_context") or ()
            if isinstance(item, Mapping) and item.get("bulk_action_id")
        ]
        if action_context:
            await dialogue.begin_goal(
                conversation_id,
                "email_bulk_confirmation",
                status="awaiting_confirmation",
                slots={
                    "principal_id": actor.user_key,
                    "conversation_id": conversation_id,
                    "bulk_action_ids": [str(item["bulk_action_id"]) for item in action_context],
                    "provider_accounts": [
                        {
                            "provider": item.get("provider"),
                            "account_id": item.get("account_id"),
                        }
                        for item in action_context
                    ],
                    "bulk_action_context": action_context,
                    "operation": metadata.get("operation") or "trash",
                    "candidate_counts": [
                        int(item.get("intended_count") or 0) for item in action_context
                    ],
                    "original_authorization_text": "Retry the saved cleanup preview",
                    "idempotency_key": str(task.get("task_id") or ""),
                },
                prompt=str(result["response"]),
                ttl_seconds=600,
            )
    task_status = str((task or {}).get("status") or "")
    outcome = {
        "RUNNING": "retry_started",
        "WAITING_FOR_JARVIS": "blocked",
        "WAITING_FOR_YOU": "awaiting_confirmation",
        "COMPLETED": "succeeded",
        "PARTIAL": "partial",
        "FAILED": "failed",
    }.get(task_status, "awaiting_clarification")
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": outcome if result.get("retried") else "awaiting_clarification",
        "response": str(result["response"]),
        "intent": "task_retry" if result.get("retried") else "task_retry_needs_task",
        "task_retry": result,
    }


_EMAIL_HISTORY_AFFIRMATIVES = frozenset(
    {
        "yes",
        "yeah",
        "yep",
        "correct",
        "that's right",
        "thats right",
        "go ahead",
        "go on",
        "do it",
        "do that",
        "do that then",
        "do the rest",
        "all of them",
        "carry on",
        "confirm",
    }
)
_EMAIL_HISTORY_CANCELLATIONS = frozenset(
    {
        "no",
        "nope",
        "no thanks",
        "cancel",
        "cancel it",
        "don't",
        "dont",
        "never mind",
        "nevermind",
    }
)


def _repeat_cleanup_request(command: str) -> bool:
    return any(
        phrase in command
        for phrase in (
            "put some more emails in the bin",
            "put more emails in the bin",
            "clean up some more emails",
            "clean up more emails",
            "use the same cleanup rule as before",
            "use the same clean up rule as before",
        )
    )


def _bulk_email_scope(command: str) -> tuple[str, str] | None:
    """Return (operation, frozen-filter kind) for explicit broad mutations."""

    operation = (
        "archive"
        if "archive" in command
        else (
            "trash"
            if any(
                phrase in command
                for phrase in (
                    " bin",
                    "bin ",
                    "trash",
                    "deleted items",
                    "delete all",
                    "move all",
                    "move everything",
                    "get rid of all",
                )
            )
            else ""
        )
    )
    if not operation:
        return None
    if "unread" in command and any(
        marker in command for marker in ("all", "every", "the rest", "more")
    ):
        return operation, "unread_inbox"
    if any(
        phrase in command
        for phrase in (
            "all emails",
            "all email",
            "all messages",
            "all of them",
            "everything",
            "do all emails",
        )
    ):
        return operation, "all_inbox"
    return None


def _merge_cleanup_intent(
    current: EmailCleanupIntent,
    update: EmailCleanupIntent,
) -> EmailCleanupIntent:
    """Apply a clarification to unresolved cleanup slots without widening authority."""

    clauses = list(current.clauses)
    if update.remove_clause_types:
        removed = set(update.remove_clause_types)
        clauses = [item for item in clauses if item.type not in removed]
    for new_clause in update.clauses:
        clauses = [item for item in clauses if item.type != new_clause.type]
        if new_clause.type == "unread_age" and new_clause.older_than_days is None:
            previous = next(
                (item for item in current.clauses if item.type == "unread_age"),
                None,
            )
            if previous is not None:
                new_clause = EmailCleanupClause(
                    type="unread_age",
                    unread=True,
                    older_than_days=previous.older_than_days,
                )
        clauses.append(new_clause)
    return EmailCleanupIntent(
        operation=update.operation or current.operation,
        provider_scope=update.provider_scope or current.provider_scope,
        clauses=tuple(clauses),
        combination="OR",
    )


def _cleanup_scope_warning(scope: EmailCleanupIntent) -> str:
    if any(item.type in {"unread", "unread_age", "all_inbox"} for item in scope.clauses):
        return " The unread-mail part can include personal or important messages."
    return ""


def _email_count_filter(command: str) -> str | None:
    if not ("how many" in command and any(word in command for word in ("email", "message"))):
        return None
    if "deleted items" in command or re.search(r"\b(?:the\s+)?bin\b", command):
        return "bin"
    if "unread" in command:
        return "unread_inbox"
    return "all_mail"


def _email_destination(provider: str, operation: str) -> str:
    if operation == "archive":
        return "Archive" if provider == "microsoft_outlook" else "archive"
    if provider == "microsoft_outlook":
        return "Outlook Deleted Items"
    if provider == "google_gmail":
        return "Gmail Bin"
    return "the account's recoverable deleted folder"


def _bulk_confirmation_prompt(provider: str, operation: str, count: int, filter_kind: str) -> str:
    provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
    destination = _email_destination(provider, operation)
    noun = "message" if count == 1 else "messages"
    if filter_kind == "unread_inbox":
        warning = " That includes personal and potentially important mail."
        scope = f"{count} unread {noun}"
    else:
        warning = ""
        scope = f"all {count} {noun} in your {provider_name} Inbox"
    verb = "archive" if operation == "archive" else f"move {scope} to {destination}"
    if operation == "archive":
        return f"I found {scope}.{warning} Do you want me to archive that exact set?"
    return f"I found {scope}.{warning} Do you really want me to {verb}?"


def _bulk_execution_response(result: Mapping[str, Any]) -> str:
    provider = str(result.get("provider") or "google_gmail")
    operation = str(result.get("operation") or "trash")
    succeeded = int(result.get("succeeded_count") or 0)
    failed = int(result.get("failed_count") or 0)
    remaining = int(result.get("remaining_count") or 0)
    destination = _email_destination(provider, operation)
    if operation == "archive":
        action = f"archived {succeeded} email{'s' if succeeded != 1 else ''}"
    else:
        action = f"moved {succeeded} email{'s' if succeeded != 1 else ''} to your {destination}"
    if failed:
        return f"I {action}, but {failed} couldn't be changed."
    if remaining:
        reason = str(result.get("halt_reason") or "the operation stopped")
        return f"I {action}. {remaining} remain because {reason[0].lower() + reason[1:]}."
    return f"Done — I {action}."


def _email_cleanup_history_detail_request(command: str) -> bool:
    return any(
        phrase in command
        for phrase in (
            "what emails did you move",
            "which emails did you delete",
            "what did you put in trash",
            "which ones did you archive",
            "show me the emails you cleaned up",
            "show me today's cleanup",
            "show me todays cleanup",
            "show me the last cleanup",
            "why did you delete those",
        )
    )


def _email_cleanup_history_operation(command: str) -> str | None:
    if "archive" in command:
        return "archive"
    if "delete" in command or "trash" in command:
        return "trash"
    return None


def _email_provider_from_command(command: str) -> str | None:
    if "gmail" in command:
        return "google_gmail"
    if "outlook" in command or "microsoft 365" in command or "deleted items" in command:
        return "microsoft_outlook"
    return None


def _recent_email_read_focus(focus: object) -> dict[str, Any] | None:
    if not isinstance(focus, Mapping):
        return None
    expires = str(focus.get("expires_at") or "")
    try:
        expiry = datetime.fromisoformat(expires.replace("Z", "+00:00"))
    except ValueError:
        return None
    if expiry.tzinfo is None:
        expiry = expiry.replace(tzinfo=timezone.utc)
    if expiry.astimezone(timezone.utc) <= datetime.now(timezone.utc):
        return None
    return dict(focus)


def _safe_mail_text(value: object, *, limit: int = 240) -> str:
    return " ".join(str(value or "").replace("\x00", " ").split())[:limit]


def _explicit_read_sender_address(value: object) -> tuple[str, str] | None:
    """Return one explicit current-turn sender address for a read-only filter.

    This deliberately does not establish contact trust or recipient authority.  It
    only recognises a bounded, injection-safe address supplied in the current user
    turn so a pending mailbox read can use it as an exact sender filter.
    """

    raw = str(value or "").strip()
    if not raw or len(raw) > 500 or any(character in raw for character in "\r\n\x00"):
        return None
    cleaned = raw.rstrip(" \t.,!?;:")
    if not cleaned:
        return None
    parsed = getaddresses([cleaned])
    if len(parsed) != 1:
        return None
    display_name, address = parsed[0]
    address = address.strip()
    local, separator, domain = address.rpartition("@")
    if (
        separator != "@"
        or address.count("@") != 1
        or not local
        or not domain
        or len(address) > 320
        or any(character.isspace() or ord(character) < 32 for character in address)
        or domain.startswith(".")
        or domain.endswith(".")
        or ".." in domain
    ):
        return None

    if "<" in cleaned or ">" in cleaned:
        display_match = re.fullmatch(r"[^<>]{0,160}<\s*([^<>\s]+)\s*>", cleaned)
        if display_match is None or display_match.group(1).casefold() != address.casefold():
            return None
    elif cleaned.casefold() != address.casefold():
        return None

    return _safe_mail_text(display_name, limit=160), address.casefold()


def _mail_sender(message: Mapping[str, Any]) -> tuple[str, str]:
    explicit_name = _safe_mail_text(message.get("sender_name"), limit=120)
    raw = _safe_mail_text(message.get("from"), limit=320)
    parsed_name, parsed_address = parseaddr(raw)
    address = _safe_mail_text(parsed_address or raw, limit=320)
    display = (
        explicit_name or _safe_mail_text(parsed_name, limit=120) or address or "an unknown sender"
    )
    return display, address


def _mail_time(message: Mapping[str, Any]) -> str:
    raw = str(message.get("received_at") or "").strip()
    if not raw and isinstance(message.get("internal_date_ms"), (int, float)):
        raw = datetime.fromtimestamp(
            float(message["internal_date_ms"]) / 1000, tz=timezone.utc
        ).isoformat()
    try:
        value = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return ""
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).strftime("%d %B at %H:%M").lstrip("0")


def _latest_mail_response(provider: str, message: Mapping[str, Any]) -> str:
    provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
    sender, _ = _mail_sender(message)
    subject = _safe_mail_text(message.get("subject"), limit=240) or "No subject"
    snippet = _safe_mail_text(message.get("snippet"), limit=280)
    received = _mail_time(message)
    timing = f", received {received}" if received else ""
    detail = f" {snippet}" if snippet else ""
    return f"Your latest {provider_name} email is from {sender} — ‘{subject}’{timing}.{detail}"


def _sender_search_response(
    provider: str,
    person: str,
    messages: Sequence[Mapping[str, Any]],
    *,
    exact: bool,
) -> str:
    provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
    count = len(messages)
    if not count:
        return f"I couldn't find any {provider_name} emails from {person}."
    subject = _safe_mail_text(messages[0].get("subject"), limit=240) or "No subject"
    qualifier = "" if exact else "at least "
    noun = "email" if count == 1 else "emails"
    return (
        f"I found {qualifier}{count} {provider_name} {noun} from {person}. "
        f"The latest is ‘{subject}’."
    )


def _latest_sender_response(
    provider: str,
    person: str,
    messages: Sequence[Mapping[str, Any]],
) -> str:
    """Render the completed result of a provider-backed latest-sender read."""

    provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
    if not messages:
        return f"I couldn't find any {provider_name} emails from {person}."
    message = messages[0]
    subject = _safe_mail_text(message.get("subject"), limit=240) or "No subject"
    snippet = _safe_mail_text(message.get("snippet"), limit=280)
    received = _mail_time(message)
    timing = f", received {received}" if received else ""
    detail = f" {snippet}" if snippet else ""
    return f"{person}'s latest {provider_name} email is ‘{subject}’{timing}.{detail}"


def _trusted_contact_candidates(resolution: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Return bounded contact/address identities without inventing address labels."""

    raw_candidates = resolution.get("candidates")
    candidates: list[dict[str, Any]] = []
    if isinstance(raw_candidates, Sequence) and not isinstance(raw_candidates, (str, bytes)):
        candidates = [dict(item) for item in raw_candidates if isinstance(item, Mapping)]
    if not candidates:
        contact = resolution.get("contact")
        display_name = (
            str(contact.get("display_name") or "").strip() if isinstance(contact, Mapping) else ""
        )
        candidates = [
            {
                "contact_id": (
                    str(contact.get("resource_name") or "").strip() or None
                    if isinstance(contact, Mapping)
                    else None
                ),
                "display_name": display_name,
                "address": str(address).strip().casefold(),
                "label": None,
            }
            for address in resolution.get("addresses") or ()
            if str(address).strip()
        ]
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in candidates[:100]:
        address = str(item.get("address") or "").strip().casefold()
        _, parsed = parseaddr(address)
        if not parsed or "@" not in parsed:
            continue
        display_name = _safe_mail_text(item.get("display_name"), limit=160)
        label = str(item.get("label") or "").strip().casefold()
        if label not in {"work", "personal"}:
            label = ""
        key = (display_name.casefold(), parsed.casefold(), label)
        if key in seen:
            continue
        seen.add(key)
        result.append(
            {
                "contact_id": _safe_mail_text(item.get("contact_id"), limit=320) or None,
                "display_name": display_name,
                "address": parsed.casefold(),
                "label": label or None,
            }
        )
    return result


def _contact_clarification_prompt(person: str, candidates: Sequence[Mapping[str, Any]]) -> str:
    """Ask only distinctions that trusted candidate metadata actually supports."""

    names = list(
        dict.fromkeys(
            _safe_mail_text(item.get("display_name"), limit=160)
            for item in candidates
            if _safe_mail_text(item.get("display_name"), limit=160)
        )
    )
    labels = {
        str(item.get("label") or "").casefold()
        for item in candidates
        if str(item.get("label") or "").casefold() in {"work", "personal"}
    }
    display = names[0] if len(names) == 1 else person
    if len(names) > 1:
        shown = " or ".join(names[:3])
        return f"Which {person} do you mean — {shown}?"
    if labels == {"work", "personal"}:
        return f"Do you mean {display}'s work address or personal address?"
    if len(candidates) > 1:
        return (
            f"I’ve got more than one trusted email address for {display}. "
            "Which exact address do you mean?"
        )
    return f"Which exact email address do you mean for {display}?"


def _select_trusted_contact_candidates(
    text: str, candidates: Sequence[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Narrow one pending contact slot strictly from grounded candidate fields."""

    command = " ".join(str(text or "").strip().split()).casefold().strip(" .?!")
    if command in {"work", "work account", "work address", "their work address"}:
        return [dict(item) for item in candidates if item.get("label") == "work"]
    if command in {
        "personal",
        "personal account",
        "personal address",
        "home",
        "home address",
        "their personal address",
    }:
        return [dict(item) for item in candidates if item.get("label") == "personal"]
    explicit_address = _explicit_read_sender_address(text)
    if explicit_address is not None:
        _, canonical = explicit_address
        return [
            dict(item)
            for item in candidates
            if str(item.get("address") or "").casefold() == canonical
        ]
    return [
        dict(item)
        for item in candidates
        if str(item.get("display_name") or "").strip().casefold() == command
    ]


def _repeat_cleanup_prompt(provider: str, *, age_days: int, mode: str) -> str:
    provider_name = "Gmail" if provider == "google_gmail" else "Outlook"
    destination = (
        "Archive" if mode == "archive" else "Bin" if provider == "google_gmail" else "Deleted Items"
    )
    return (
        "Use the same rule as before — read promotional and newsletter emails older "
        f"than {age_days} days on {provider_name}, moving them to {destination}?"
    )


def _cleanup_history_item_label(item: Mapping[str, Any]) -> str:
    sender = str(item.get("sender_display_name") or item.get("sender_address") or "").strip()
    subject = str(item.get("subject") or "").strip()
    if sender and subject:
        return f"{sender} — ‘{subject}’"
    if sender:
        return f"{sender} — the subject wasn't saved in this older cleanup record"
    if subject:
        return f"‘{subject}’ — the sender wasn't saved in this older cleanup record"
    return "An older cleanup record whose sender and subject weren't saved"


def _cleanup_history_list_text(page: Mapping[str, Any], *, why: bool = False) -> str:
    items = [dict(item) for item in page.get("items") or () if isinstance(item, Mapping)]
    selected_provider = str(page.get("provider") or "")
    providers = {str(item.get("provider") or "google_gmail") for item in items}
    if selected_provider:
        providers.add(selected_provider)
    destination = (
        "Outlook Deleted Items"
        if providers == {"microsoft_outlook"}
        else "Gmail Bin"
        if providers == {"google_gmail"}
        else "their provider folders"
    )
    if not items:
        operation = str(page.get("operation") or "")
        if operation == "archive":
            return "I haven't archived any emails in that cleanup history."
        if operation == "trash":
            return f"I haven't moved any emails to {destination} in that cleanup history."
        return "I haven't changed any emails in that cleanup history."
    operations = {str(item.get("operation") or "") for item in items}
    operation = str(page.get("operation") or "")
    if not operation and len(operations) == 1:
        operation = next(iter(operations))
    if len(items) == 1 and not why:
        label = _cleanup_history_item_label(items[0])
        if operation == "archive":
            return f"I archived {label}."
        if operation == "trash":
            return f"I moved {label} to {destination}."
        return f"I cleaned up {label}."
    lines: list[str] = []
    for index, item in enumerate(items, start=int(page.get("offset") or 0) + 1):
        label = _cleanup_history_item_label(item)
        if why:
            category = str(item.get("classification") or "low-value mail")
            reason = str(item.get("eligibility_reason") or "matched the safe cleanup rule")
            label = f"{label}: {category}; {reason.replace('_', ' ')}"
        lines.append(f"{index}. {label}")
    if operation == "archive":
        intro = "I archived these emails:"
    elif operation == "trash":
        intro = f"I moved these emails to {destination}:"
    else:
        intro = "These are the emails I cleaned up:"
    response = intro + "\n" + "\n".join(lines)
    if page.get("has_more"):
        remaining = max(0, int(page.get("total") or 0) - int(page.get("next_offset") or 0))
        response += (
            f"\nThere {'is' if remaining == 1 else 'are'} {remaining} more. Say “Show me the rest.”"
        )
    return response


def _cleanup_focus_is_recent(focus: Mapping[str, Any]) -> bool:
    observed = str(focus.get("observed_at") or "").strip()
    if not observed:
        return False
    try:
        parsed = datetime.fromisoformat(observed.replace("Z", "+00:00"))
    except ValueError:
        return False
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    age = datetime.now(timezone.utc) - parsed.astimezone(timezone.utc)
    return timedelta(0) <= age <= timedelta(hours=24)


def _explicit_cleanup_notification_request(command: str) -> bool:
    return any(
        phrase in command
        for phrase in (
            "send that list to my phone",
            "send the list to my phone",
            "send this list to my phone",
            "send those to my phone",
            "send it as a notification",
        )
    )


def _explicit_cleanup_restore_request(command: str) -> bool:
    return command.startswith("restore ") or command in {
        "put that one back",
        "undo the last cleanup",
        "undo the last email cleanup",
        "undo last email cleanup",
        "restore the last email you deleted",
    }


async def _continue_email_topic_sender_interaction(
    interaction: Mapping[str, Any],
    sender_address: str,
    request_id: str,
) -> Mapping[str, Any]:
    """Continue one provider-grounded topic search after sender clarification."""

    context = interaction.get("context")
    if not isinstance(context, Mapping):
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "I can't safely recover that mailbox clarification.",
            "intent": "email_topic_sender_invalid",
        }
    principal_id = str(interaction.get("principal_id") or "").strip()
    conversation_id = str(interaction.get("conversation_id") or "").strip()
    provider = str(context.get("provider") or "").strip()
    account_id = str(context.get("account_id") or "").strip()
    topic_query = str(context.get("topic_query") or "").strip()
    display_name = str(context.get("display_name") or "").strip()
    for option in interaction.get("options") or ():
        if (
            isinstance(option, Mapping)
            and str(option.get("value") or "").casefold() == sender_address.casefold()
        ):
            display_name = str(option.get("label") or display_name).strip()
            break
    explicit_sender = _explicit_read_sender_address(sender_address)
    if explicit_sender is not None:
        explicit_name, sender_address = explicit_sender
        display_name = display_name or explicit_name
    elif "@" not in sender_address:
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "waiting_user",
            "interaction_pending": True,
            "response": "Which exact sender email address do you mean?",
            "intent": "email_topic_sender_needs_address",
        }
    display_name = display_name or sender_address
    if (
        not principal_id
        or not conversation_id.startswith(f"usr:{principal_id}:")
        or provider not in {"google_gmail", "microsoft_outlook"}
        or not account_id
        or not topic_query
        or not sender_address
    ):
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "I can't safely recover that mailbox clarification.",
            "intent": "email_topic_sender_invalid",
        }
    result = await email_policies.search_mailbox(
        principal_id=principal_id,
        conversation_id=conversation_id,
        provider=provider,
        account_id=account_id,
        request_id=request_id,
        sender_address=sender_address,
        topic_query=topic_query,
        literal_query=None,
        filter_kind=None,
        limit=10,
    )
    if not result.get("success"):
        provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": f"I couldn't search {provider_name} safely just now.",
            "intent": "email_topic_sender_failed",
        }
    messages = [dict(item) for item in result.get("messages") or () if isinstance(item, Mapping)]
    for message in messages:
        message["provider"] = provider
        message["account_id"] = account_id
    await dialogue.record_email_read_focus(
        conversation_id,
        {
            **dict(result),
            "principal_id": principal_id,
            "provider": provider,
            "account_id": account_id,
            "query_kind": "topic_search",
            "topic_query": topic_query,
            "messages": messages,
            "contact": {
                "display_name": display_name,
                "email_addresses": [sender_address],
                "source": "provider_message_metadata",
            },
            "selected_index": 0,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        },
    )
    provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
    if not messages:
        response = (
            f"I didn't find a {provider_name} message from {display_name} matching "
            f"‘{_safe_mail_text(topic_query, limit=120)}’."
        )
    else:
        sender, _ = _mail_sender(messages[0])
        subject = _safe_mail_text(messages[0].get("subject"), limit=160) or "No subject"
        response = (
            f"I found {len(messages)} matching {provider_name} message"
            f"{'s' if len(messages) != 1 else ''} from {sender}; the newest is ‘{subject}’."
        )
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": "completed",
        "response": response,
        "intent": "email_topic_sender_search",
    }


pending_interactions.register_handler(
    "email_topic_sender_search",
    _continue_email_topic_sender_interaction,
)


def _document_metric_metadata(fact: Mapping[str, Any]) -> dict[str, object]:
    """Project a verified structured document fact into comparison metadata."""

    metric = str(fact.get("metric") or "").strip()
    if not metric:
        return {}
    output: dict[str, object] = {
        "facts": {metric: fact.get("raw_value")},
        "primary_metric": metric,
        "semantic_field": fact.get("semantic_field"),
        "value_kind": fact.get("value_kind"),
    }
    numeric = fact.get("numeric_value")
    if isinstance(numeric, (int, float)):
        output[metric] = numeric
        output[f"{metric}_value_kind"] = str(fact.get("value_kind") or "number")
    unit = str(fact.get("currency") or fact.get("unit") or "").strip()
    if unit:
        output[f"{metric}_unit"] = unit
        if fact.get("currency"):
            output["currency"] = unit
        else:
            output["unit"] = unit
    if isinstance(fact.get("money"), Mapping):
        output["money"] = dict(fact["money"])
    if isinstance(fact.get("currency_evidence"), Mapping):
        output["currency_evidence"] = dict(fact["currency_evidence"])
    if isinstance(fact.get("scalar"), Mapping):
        output["scalar"] = dict(fact["scalar"])
    return output


async def _answer_from_document(
    *, question: str, document: Mapping[str, Any]
) -> dict[str, Any] | None:
    selection = exact_evidence_answer(question, document)
    if selection is None:
        try:
            selected = await ai.select_document_evidence(
                question=question,
                filename=str(document.get("filename") or "document"),
                text_chunks=tuple(
                    item for item in document.get("text_chunks") or () if isinstance(item, Mapping)
                ),
            )
        except Exception:
            logger.exception("Document evidence selection failed")
            selected = None
        if selected is not None:
            selection = validate_model_evidence(selected, document)
    return selection


async def _read_grounded_document(
    *,
    actor: UserContext,
    conversation_id: str,
    source: Any,
    question: str,
    request_id: str | None,
    attachment_id: str | None = None,
) -> dict[str, object]:
    """Execute one registered read from a grounded email/attachment referent."""

    provider = str(source.provider or "")
    message_id = ""
    selected_attachment = attachment_id
    if source.object_type == "email_message":
        message_id = str(source.canonical_id or "")
    elif source.object_type == "attachment":
        message_id = str(source.metadata.get("message_id") or "")
        selected_attachment = selected_attachment or str(source.canonical_id or "")
    elif source.object_type == "document":
        message_id = str(source.metadata.get("message_id") or "")
        selected_attachment = selected_attachment or str(source.metadata.get("attachment_id") or "")
    if not provider or not message_id:
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "waiting_user",
            "response": "Which grounded email attachment should I read?",
            "intent": "document_read_missing_source",
        }
    payload: dict[str, object] = {
        "provider": provider,
        "message_id": message_id,
        "question": question,
    }
    thread_id = str(
        source.metadata.get("thread_id") or source.metadata.get("conversation_id") or ""
    ).strip()
    if thread_id and not selected_attachment:
        payload["thread_id"] = thread_id
    if selected_attachment:
        payload["attachment_id"] = selected_attachment
    execution = await external_agent.execute(
        "document.read",
        payload,
        operation="document_read",
        conversation_id=conversation_id,
        principal_id=actor.user_key,
        request_id=request_id or str(uuid.uuid4()),
        target=source.reference_id,
    )
    data = execution.get("data")
    result = dict(data) if isinstance(data, Mapping) else {}
    if result.get("selection_required") is True:
        attachments = [
            dict(item) for item in result.get("attachments") or () if isinstance(item, Mapping)
        ]
        attachment_objects = [
            make_context_object(
                object_type="attachment",
                display_name=str(item.get("filename") or "Attachment"),
                source="provider_attachment_metadata",
                canonical_id=str(item.get("attachment_id") or "") or None,
                provider=provider,
                capability="document.metadata",
                metadata={**item, "message_id": message_id},
                relations={"email_message": source.reference_id},
                immutable=True,
            )
            for item in attachments
            if item.get("attachment_id")
        ]
        if not attachment_objects:
            return {
                "success": False,
                "turn_handled": True,
                "action_outcome": "failed",
                "response": "I couldn’t obtain grounded attachment metadata for that email.",
                "intent": "document_attachment_metadata_failed",
            }
        await working_context.project(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            objects=attachment_objects,
            focus_refs=[item.reference_id for item in attachment_objects],
        )
        labels = [item.display_name for item in attachment_objects]
        prompt = (
            "That email has multiple readable attachments. Which one — " + " or ".join(labels) + "?"
        )
        interaction = await pending_interactions.begin(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            kind=PendingInteractionKind.SELECTION,
            goal="select a grounded document attachment",
            prompt=prompt,
            unresolved_slot="attachment_identity",
            handler_id="document_attachment_selection",
            context={"question": question, "source_reference": source.reference_id},
            options=[
                {
                    "option_id": item.reference_id,
                    "label": item.display_name,
                    "value": item.reference_id,
                    "evidence": {
                        "object_type": "attachment",
                        "provider": item.provider,
                        "source": item.source,
                    },
                }
                for item in attachment_objects
            ],
        )
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "waiting_user",
            "response": prompt,
            "intent": "document_attachment_ambiguous",
            "task_id": interaction.get("task_id"),
        }
    if not bool(execution.get("success")):
        error = str(execution.get("error") or "The document could not be read.")
        code = error.split(":", 1)[0]
        if code == "image_only_document":
            response = "The PDF appears image-based, and no registered OCR capability is available."
            outcome = "waiting_capability"
        elif code == "unsupported_document_type":
            response = "That attachment type isn’t supported by the document reader."
            outcome = "waiting_capability"
        elif code == "encrypted_document":
            response = "That document is encrypted, so I can’t read its contents."
            outcome = "waiting_user"
        else:
            response = "I couldn’t read that attachment safely just now."
            outcome = "failed"
        if outcome == "waiting_capability":
            await working_context.wait_for_capability(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                capability=("document.ocr" if code == "image_only_document" else "document.read"),
                object_refs=[source.reference_id],
                reason=error,
            )
        return {
            "success": outcome != "failed",
            "turn_handled": True,
            "action_outcome": outcome,
            "response": response,
            "intent": f"document_read_{code}",
        }
    raw_document = result.get("document")
    raw_attachment = result.get("attachment")
    if not isinstance(raw_document, Mapping) or not isinstance(raw_attachment, Mapping):
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "The attachment reader returned malformed evidence.",
            "intent": "document_read_malformed",
        }
    selected_message_id = str(result.get("message_id") or message_id)
    selected_message_raw = result.get("selected_message")
    selected_message = (
        dict(selected_message_raw) if isinstance(selected_message_raw, Mapping) else {}
    )
    message_reference = source.reference_id
    context_objects: list[Any] = []
    if selected_message_id != message_id:
        selected_message_object = make_context_object(
            object_type="email_message",
            display_name=str(selected_message.get("subject") or source.display_name),
            source="provider_thread_document_selection",
            canonical_id=selected_message_id,
            provider=provider,
            capability="email.read",
            metadata={
                "thread_id": selected_message.get("thread_id")
                or selected_message.get("conversation_id")
                or thread_id,
                "sender": selected_message.get("from"),
                "sender_name": selected_message.get("sender_name"),
                "received_at": selected_message.get("received_at"),
                "evidence_selection": "thread_document_candidate",
            },
            immutable=True,
        )
        context_objects.append(selected_message_object)
        message_reference = selected_message_object.reference_id
    attachment_identity = str(raw_attachment.get("attachment_id") or selected_attachment or "")
    source_type = str(
        result.get("source_type") or raw_attachment.get("source_type") or "attachment"
    )
    attachment_object = make_context_object(
        object_type="attachment",
        display_name=str(
            raw_attachment.get("filename") or raw_document.get("filename") or "Attachment"
        ),
        source=(
            "provider_message_body_evidence"
            if source_type == "message_body"
            else "provider_attachment_read"
        ),
        canonical_id=attachment_identity or None,
        provider=provider,
        capability="document.read",
        metadata={**dict(raw_attachment), "message_id": selected_message_id},
        relations={"email_message": message_reference},
        immutable=True,
    )
    selection = await _answer_from_document(question=question, document=raw_document)
    fact: dict[str, Any] | None = None
    fact_metadata: dict[str, object] = {}
    if selection is not None:
        fact = ResultIntelligence.document_fact(
            question=question,
            selection=selection,
            document=raw_document,
        )
        fact_metadata = _document_metric_metadata(fact)
    document_object = make_context_object(
        object_type="document",
        display_name=str(raw_document.get("filename") or attachment_object.display_name),
        source="verified_document_extraction",
        canonical_id=str(raw_document.get("fingerprint_sha256") or "") or None,
        provider=provider,
        capability="document.read",
        metadata={
            "message_id": selected_message_id,
            "attachment_id": attachment_identity,
            "filename": raw_document.get("filename"),
            "mime_type": raw_document.get("mime_type"),
            "page_count": raw_document.get("page_count"),
            "truncated": raw_document.get("truncated"),
            "fingerprint_sha256": raw_document.get("fingerprint_sha256"),
            "document_currency_evidence": raw_document.get("currency_evidence"),
            **fact_metadata,
        },
        relations={
            "email_message": message_reference,
            "attachment": attachment_object.reference_id,
        },
        immutable=True,
    )
    derived: list[Mapping[str, Any]] = []
    if selection is not None and fact is not None:
        derived.append(
            {
                "result_id": "document_fact:" + str(uuid.uuid4()),
                "type": "document_fact",
                "grounded_inputs": [document_object.reference_id],
                "label": selection.get("label"),
                "value": selection.get("value"),
                "semantic_field": fact.get("semantic_field"),
                "value_kind": fact.get("value_kind"),
                "numeric_value": fact.get("numeric_value"),
                "currency": fact.get("currency"),
                "currency_evidence": fact.get("currency_evidence"),
                "unit": fact.get("unit"),
                "money": fact.get("money"),
                "scalar": fact.get("scalar"),
                "evidence_quote": selection.get("evidence_quote"),
                "evidence_status": "verified",
                "observed_at": datetime.now(timezone.utc).isoformat(),
            }
        )
    await working_context.project(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        objects=[*context_objects, attachment_object, document_object],
        intent="document_read",
        result_set={
            "result_set_id": "document:" + str(uuid.uuid4()),
            "object_refs": [document_object.reference_id],
            "ordering": "current",
            "provider": provider,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        },
        focus_refs=[document_object.reference_id],
        derived_results=derived,
    )
    if selection is not None and fact is not None:
        response = str(fact["response"])
    elif {"open", "read"} & set(re.findall(r"[a-z0-9]+", question.casefold())):
        pages = raw_document.get("page_count")
        page_text = f" ({pages} page{'s' if pages != 1 else ''})" if pages else ""
        response = f"I read {document_object.display_name}{page_text}."
    else:
        response = (
            f"I can read {document_object.display_name}, but I couldn’t reliably identify "
            "that value from the extracted text."
        )
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": "completed",
        "response": response,
        "intent": "document_read",
        "cache_hit": bool(result.get("cache_hit")),
    }


async def _continue_document_attachment_selection(
    interaction: Mapping[str, Any], reference_id: str, request_id: str
) -> Mapping[str, Any]:
    context = interaction.get("context")
    if not isinstance(context, Mapping):
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "I can’t safely recover that attachment selection.",
        }
    principal_id = str(interaction.get("principal_id") or "")
    conversation_id = str(interaction.get("conversation_id") or "")
    resolution = await working_context.resolve(
        principal_id=principal_id,
        conversation_id=conversation_id,
        query=ReferenceQuery(
            explicit_reference=reference_id,
            object_types=("attachment",),
        ),
    )
    if resolution.status is not ReferenceStatus.RESOLVED or not resolution.objects:
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "That grounded attachment is no longer available.",
        }
    actor = UserContext(
        user_id=principal_id,
        user_key=principal_id,
        display_name=principal_id.replace("_", " ").title() or "User",
        is_admin=False,
        device_id=None,
        voice_mode=False,
        privilege_verified=False,
        area_id=None,
    )
    return await _read_grounded_document(
        actor=actor,
        conversation_id=conversation_id,
        source=resolution.objects[0],
        question=str(context.get("question") or "read it"),
        request_id=request_id,
    )


pending_interactions.register_handler(
    "document_attachment_selection",
    _continue_document_attachment_selection,
)


def _context_object_types(attribute: str | None, kind: str) -> tuple[str, ...]:
    if attribute == "sender":
        return ("email_message",)
    if attribute == "room":
        return ("device", "person", "room")
    if attribute == "value":
        return ("measurement", "document", "attachment", "email_message", "search_result")
    if kind == "open":
        return ("attachment", "document", "email_message", "search_result")
    if kind == "document_question":
        return ("document", "attachment", "email_message")
    return ()


def _context_answer(*, kind: str, attribute: str | None, resolution: Any) -> str | None:
    if resolution.status is not ReferenceStatus.RESOLVED or not resolution.objects:
        return None
    if kind == "attribute" and attribute:
        return ResultIntelligence.answer_attribute(
            attribute=attribute,
            resolution=resolution,
        )
    if kind in {"select", "metric_select"}:
        return ResultIntelligence.describe(resolution.objects[0])
    if kind == "open":
        item = resolution.objects[0]
        if item.object_type == "email_message" and item.metadata.get("attachments"):
            return (
                f"I found the attachment on {item.display_name}, but I don’t currently have "
                "a registered capability that can open and read it."
            )
        return (
            f"I can identify {item.display_name}, but I don’t currently have a registered "
            "capability that can open it."
        )
    return None


async def _create_context_monitor(
    *,
    actor: UserContext,
    conversation_id: str,
    resolution: Any,
    request_id: str | None,
) -> dict[str, object]:
    item = resolution.objects[0]
    if item.object_type != "email_message" or item.provider not in {
        "google_gmail",
        "microsoft_outlook",
    }:
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "waiting_user",
            "response": "Which grounded result should I monitor for the next one?",
            "intent": "working_context_monitor_needs_target",
        }
    context = await working_context.get(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
    )
    active_set_id = str((context.get("temporal_context") or {}).get("active_result_set_id") or "")
    active_set = next(
        (
            row
            for row in context.get("result_sets") or ()
            if isinstance(row, Mapping) and str(row.get("result_set_id") or "") == active_set_id
        ),
        {},
    )
    filters = active_set.get("filters") if isinstance(active_set, Mapping) else {}
    query = ""
    if isinstance(filters, Mapping):
        query = str(filters.get("topic_query") or filters.get("literal_query") or "").strip()
    if not query:
        query = str(context.get("current_goal") or item.display_name).strip()
    provider = "google" if item.provider == "google_gmail" else "microsoft"
    capability_id = "gmail.search" if provider == "google" else "outlook.search"
    try:
        monitor = await external_agent.create_external_monitor(
            conversation_id=conversation_id,
            principal_id=actor.user_key,
            provider=provider,
            capability_id=capability_id,
            query=query,
            value_path="message_ids",
            comparison={"operator": "new_items"},
            polling_interval_seconds=300,
            label=f"Next {item.display_name}",
            continuous=False,
            notify=True,
            request_id=request_id,
        )
    except Exception:
        logger.exception("Could not create context-derived monitor")
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "I couldn’t create a durable monitor for that result safely.",
            "intent": "working_context_monitor_failed",
        }
    task_id = str(monitor.get("job_id") or monitor.get("task_id") or "").strip()
    if task_id:
        await dialogue.record_task_context(
            conversation_id,
            task_id=f"followup:{task_id}" if ":" not in task_id else task_id,
            intent="working_context_monitor_created",
        )
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": "completed",
        "response": f"Yes — I’ll let you know when the next {item.display_name} arrives.",
        "intent": "working_context_monitor_created",
        "task_id": task_id or None,
    }


async def _continue_working_context_selection(
    interaction: Mapping[str, Any], reference_id: str, request_id: str
) -> Mapping[str, Any]:
    del request_id
    context = interaction.get("context")
    if not isinstance(context, Mapping):
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "I can’t safely recover that selection.",
            "intent": "working_context_selection_invalid",
        }
    principal_id = str(interaction.get("principal_id") or "")
    conversation_id = str(interaction.get("conversation_id") or "")
    resolution = await working_context.resolve(
        principal_id=principal_id,
        conversation_id=conversation_id,
        query=ReferenceQuery(
            explicit_reference=reference_id,
            object_types=tuple(str(item) for item in context.get("object_types") or ()),
        ),
    )
    answer = _context_answer(
        kind=str(context.get("followup_kind") or "select"),
        attribute=str(context.get("attribute") or "") or None,
        resolution=resolution,
    )
    if answer is None:
        return {
            "success": False,
            "turn_handled": True,
            "action_outcome": "failed",
            "response": "That grounded result is no longer available.",
            "intent": "working_context_selection_unavailable",
        }
    followup_kind = str(context.get("followup_kind") or "select")
    if followup_kind == "open":
        await working_context.wait_for_capability(
            principal_id=principal_id,
            conversation_id=conversation_id,
            capability="document.read",
            object_refs=[item.reference_id for item in resolution.objects],
            reason="No registered attachment or document reader is available",
        )
    await working_context.focus_resolution(
        principal_id=principal_id,
        conversation_id=conversation_id,
        resolution=resolution,
    )
    await working_context.project(
        principal_id=principal_id,
        conversation_id=conversation_id,
        objects=(),
        active_interaction_id="",
    )
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": ("waiting_capability" if followup_kind == "open" else "completed"),
        "response": answer,
        "intent": "working_context_selection",
    }


pending_interactions.register_handler(
    "working_context_selection",
    _continue_working_context_selection,
)


async def _try_handle_working_context_followup(
    text: str,
    *,
    actor: UserContext,
    conversation_id: str,
    request_id: str | None = None,
) -> dict[str, object] | None:
    followup = classify_context_followup(text)
    if followup is None:
        return None
    # Mutating verbs must continue through the normal capability and authority
    # path. WorkingContext may ground their target later, but never executes them.
    words = set(re.findall(r"[a-z0-9]+", text.casefold()))
    task_action = next(
        (action for action in ("pause", "resume", "cancel", "retry") if action in words),
        None,
    )
    if task_action:
        return await _control_context_task(
            actor=actor,
            conversation_id=conversation_id,
            request_id=request_id,
            action=task_action,
            query=followup.query,
        )
    if words & {"turn", "switch", "send", "delete", "move", "archive"}:
        return None
    query = ReferenceQuery(
        relation=(
            "current"
            if followup.kind in {"monitor_next", "temporal_compare"}
            else followup.query.relation
        ),
        ordinal=followup.query.ordinal,
        object_types=_context_object_types(followup.attribute, followup.kind),
        provider=followup.query.provider,
        plural=followup.query.plural or followup.kind == "compare",
        explicit_reference=followup.query.explicit_reference,
        require_current_state=(
            followup.query.require_current_state or followup.attribute in {"room", "status"}
        ),
        relation_key=followup.query.relation_key,
        metric=followup.query.metric,
        metric_operator=followup.query.metric_operator,
        metric_value=followup.query.metric_value,
    )
    resolution = await working_context.resolve(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        query=query,
    )
    if resolution.status is ReferenceStatus.AMBIGUOUS and (
        followup.kind in {"open", "document_question"} or followup.attribute == "value"
    ):
        document_resolution = await working_context.resolve(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            query=ReferenceQuery(
                relation=query.relation,
                ordinal=query.ordinal,
                object_types=("document",),
                provider=query.provider,
                explicit_reference=query.explicit_reference,
            ),
        )
        if document_resolution.status is ReferenceStatus.RESOLVED:
            resolution = document_resolution
    if resolution.status is ReferenceStatus.STALE:
        # Let the applicable domain route obtain fresh provider evidence.
        return None
    if resolution.status is ReferenceStatus.AMBIGUOUS:
        labels = [item.display_name for item in resolution.objects]
        prompt = "Which one do you mean — " + " or ".join(labels) + "?"
        interaction = await pending_interactions.begin(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            kind=PendingInteractionKind.SELECTION,
            goal="resolve grounded conversational reference",
            prompt=prompt,
            unresolved_slot="object_reference",
            handler_id="working_context_selection",
            context={
                "followup_kind": followup.kind,
                "attribute": followup.attribute,
                "object_types": list(query.object_types),
            },
            options=[
                {
                    "option_id": item.reference_id,
                    "label": item.display_name,
                    "value": item.reference_id,
                    "evidence": {
                        "object_type": item.object_type,
                        "provider": item.provider,
                        "source": item.source,
                    },
                }
                for item in resolution.objects
            ],
        )
        await working_context.project(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            objects=(),
            active_interaction_id=str(interaction.get("interaction_id") or ""),
        )
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "waiting_user",
            "response": prompt,
            "intent": "working_context_ambiguous",
            "task_id": interaction.get("task_id"),
        }
    if resolution.status is not ReferenceStatus.RESOLVED:
        return None
    if (
        followup.kind in {"open", "document_question"} or followup.attribute == "value"
    ) and resolution.objects[0].object_type in {
        "email_message",
        "attachment",
        "document",
    }:
        return await _read_grounded_document(
            actor=actor,
            conversation_id=conversation_id,
            source=resolution.objects[0],
            question=text,
            request_id=request_id,
        )
    if followup.kind == "monitor_next":
        return await _create_context_monitor(
            actor=actor,
            conversation_id=conversation_id,
            resolution=resolution,
            request_id=request_id,
        )
    answer: str | None
    if followup.kind == "compare":
        if len(resolution.objects) < 2:
            return None
        metric = common_numeric_metric(resolution.objects)
        derived = await working_context.compare(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            objects=resolution.objects,
            metric=metric,
        )
        answer = ResultIntelligence.comparison(derived, resolution.objects)
    elif followup.kind == "temporal_compare":
        previous = await working_context.resolve(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            query=ReferenceQuery(
                relation="previous",
                object_types=query.object_types,
                provider=query.provider,
            ),
        )
        if previous.status is not ReferenceStatus.RESOLVED or not previous.objects:
            return None
        compared_objects = (resolution.objects[0], previous.objects[0])
        metric = common_numeric_metric(compared_objects)
        if metric is None:
            return None
        derived = await working_context.compare(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            objects=compared_objects,
            metric=metric,
        )
        answer = ResultIntelligence.comparison(derived, compared_objects)
    elif followup.kind == "explain":
        context = await working_context.get(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
        )
        dialogue_state = await dialogue.get(conversation_id)
        derived_results = [
            item for item in context.get("derived_results") or () if isinstance(item, Mapping)
        ]
        if not derived_results:
            return None
        explanation_subject = derived_results[0]
        subject_turn = explanation_subject.get("source_turn_index")
        if subject_turn is not None and subject_turn != dialogue_state.turn_index:
            # A bare explanation request must follow the immediately meaningful
            # result. Retained Home history remains available to the model for an
            # explicit, semantically grounded historical reference. Derived results
            # without turn provenance remain valid for pre-migration and in-turn
            # deterministic projections such as comparisons.
            return None
        answer = ResultIntelligence.explain(explanation_subject, resolution.objects)
    else:
        answer = _context_answer(
            kind=followup.kind,
            attribute=followup.attribute,
            resolution=resolution,
        )
    if answer is None:
        if followup.attribute == "value" and any(
            item.object_type in {"email_message", "attachment", "document"}
            for item in resolution.objects
        ):
            await working_context.wait_for_capability(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                capability="document.read",
                object_refs=[item.reference_id for item in resolution.objects],
                reason="No registered attachment or document reader is available",
            )
            return {
                "success": True,
                "turn_handled": True,
                "action_outcome": "waiting_capability",
                "response": (
                    "I can identify the document, but I don’t currently have a registered "
                    "capability that can read and verify the amount."
                ),
                "intent": "working_context_value_waiting_capability",
            }
        return None
    if followup.kind == "open":
        await working_context.wait_for_capability(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            capability="document.read",
            object_refs=[item.reference_id for item in resolution.objects],
            reason="No registered attachment or document reader is available",
        )
    await working_context.focus_resolution(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        resolution=resolution,
    )
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": ("waiting_capability" if followup.kind == "open" else "completed"),
        "response": answer,
        "intent": f"working_context_{followup.kind}",
    }


async def _project_task_result_context(
    *, actor: UserContext, conversation_id: str, result: Mapping[str, Any]
) -> None:
    """Project authoritative task records without copying their state machines."""

    candidates: list[Mapping[str, Any]] = []
    for key in ("job", "task"):
        value = result.get(key)
        if isinstance(value, Mapping):
            candidates.append(value)
    for parent_key in ("task_retry", "task_notification"):
        parent = result.get(parent_key)
        if isinstance(parent, Mapping) and isinstance(parent.get("task"), Mapping):
            candidates.append(parent["task"])
    if not candidates:
        return
    objects = []
    for raw in candidates:
        task_id = str(raw.get("task_id") or raw.get("job_id") or "").strip()
        if not task_id:
            continue
        if ":" not in task_id and raw.get("job_id"):
            task_id = f"followup:{task_id}"
        title = str(
            raw.get("title")
            or raw.get("label")
            or raw.get("objective")
            or raw.get("kind")
            or "Jarvis task"
        )
        objects.append(
            make_context_object(
                object_type="task",
                display_name=title,
                source="task_centre",
                canonical_id=task_id,
                capability="task.read",
                task_id=task_id,
                metadata={
                    "status": raw.get("status"),
                    "current_step": raw.get("current_step"),
                    "next_step": raw.get("next_step"),
                    "waiting_reason": raw.get("waiting_reason"),
                    "result_summary": raw.get("result_summary"),
                },
                freshness_seconds=10,
                immutable=False,
            )
        )
    if not objects:
        return
    await working_context.project(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        objects=objects,
        intent=str(result.get("intent") or "task_result"),
        result_set={
            "result_set_id": "tasks:" + str(uuid.uuid4()),
            "object_refs": [item.reference_id for item in objects],
            "ordering": "current_first",
            "observed_at": datetime.now(timezone.utc).isoformat(),
        },
        focus_refs=[item.reference_id for item in objects],
        active_task_id=objects[0].task_id,
    )


async def _control_context_task(
    *,
    actor: UserContext,
    conversation_id: str,
    request_id: str | None,
    action: str,
    query: ReferenceQuery,
) -> dict[str, object] | None:
    resolution = await working_context.resolve(
        principal_id=actor.user_key,
        conversation_id=conversation_id,
        query=ReferenceQuery(
            relation=query.relation,
            ordinal=query.ordinal,
            object_types=("task",),
            plural=False,
            explicit_reference=query.explicit_reference,
            relation_key=query.relation_key,
        ),
    )
    if resolution.status is not ReferenceStatus.RESOLVED or not resolution.objects:
        return None
    task_id = str(resolution.objects[0].canonical_id or "")
    if not task_id:
        return None
    control = getattr(task_centre, action, None)
    if not callable(control):
        return None
    task = await control(
        principal_id=actor.user_key,
        task_id=task_id,
        request_id=request_id or str(uuid.uuid4()),
    )
    if task is None:
        unavailable_wording = {
            "pause": "paused",
            "resume": "resumed",
            "cancel": "cancelled",
            "retry": "retried",
        }[action]
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "not_allowed",
            "response": f"That task can’t be {unavailable_wording} in its current state.",
            "intent": f"working_context_task_{action}_unavailable",
        }
    await _project_task_result_context(
        actor=actor,
        conversation_id=conversation_id,
        result={"intent": f"task_{action}", "task": task},
    )
    title = str(task.get("title") or resolution.objects[0].display_name)
    wording = {
        "pause": f"{title} is paused.",
        "resume": f"{title} has resumed.",
        "cancel": f"{title} is cancelled.",
        "retry": f"I retried {title}.",
    }[action]
    return {
        "success": True,
        "turn_handled": True,
        "action_outcome": "completed",
        "response": wording,
        "intent": f"working_context_task_{action}",
        "task_id": task_id,
    }


async def _try_handle_email_assistant(
    text: str,
    *,
    actor: UserContext,
    conversation_id: str,
    request_id: str | None,
) -> dict[str, object] | None:
    """Handle explicit Email Assistant status/configuration commands deterministically."""

    command = " ".join(str(text or "").casefold().replace("’", "'").split()).strip(" .?!")
    status = await email_policies.assistant_status(principal_id=actor.user_key)
    dialogue_state = await dialogue.get(conversation_id)

    async def known_accounts() -> list[dict[str, Any]]:
        values = [
            dict(item)
            for item in (status or {}).get("accounts") or ()
            if isinstance(item, Mapping)
            and item.get("provider") in {"google_gmail", "microsoft_outlook"}
            and str(item.get("account_id") or "").strip()
        ]
        if values:
            return values
        resolver = getattr(external_agent, "email_accounts", None)
        if resolver is None:
            return []
        return [
            dict(item)
            for item in await resolver(actor.user_key)
            if isinstance(item, Mapping)
            and item.get("provider") in {"google_gmail", "microsoft_outlook"}
            and str(item.get("account_id") or "").strip()
        ]

    async def connected_accounts() -> list[dict[str, Any]]:
        return [item for item in await known_accounts() if item.get("healthy") is not False]

    def scoped_accounts(accounts: Sequence[Mapping[str, Any]]) -> list[dict[str, str]]:
        return [
            {
                "provider": str(item.get("provider") or ""),
                "account_id": str(item.get("account_id") or ""),
            }
            for item in accounts
            if str(item.get("provider") or "") and str(item.get("account_id") or "")
        ]

    async def execute_sender_read(
        account: Mapping[str, Any],
        *,
        person: str,
        address: str,
        candidate: Mapping[str, Any] | None,
        latest_only: bool,
        source: str | None = None,
    ) -> dict[str, object]:
        """Execute and render a resolved sender lookup in this same turn."""

        provider = str(account["provider"])
        account_id = str(account["account_id"])
        result = await email_policies.search_mailbox(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            provider=provider,
            account_id=account_id,
            request_id=request_id or str(uuid.uuid4()),
            sender_address=address,
            literal_query=None,
            filter_kind=None,
            limit=10,
        )
        if not result.get("success"):
            await dialogue.clear_goal(conversation_id, outcome="failed")
            provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
            return {
                "success": False,
                "response": f"I couldn't read {provider_name} safely just now.",
                "intent": "email_read_failed",
            }
        messages = [
            dict(item) for item in result.get("messages") or () if isinstance(item, Mapping)
        ]
        for message in messages:
            message["provider"] = provider
            message["account_id"] = account_id
        contact = {
            "contact_id": (candidate or {}).get("contact_id"),
            "display_name": person,
            "email_addresses": [address],
            "selected_label": (candidate or {}).get("label"),
            "source": source
            or ("trusted_contact" if candidate else "explicit_current_turn_address"),
        }
        await dialogue.clear_goal(conversation_id, outcome="completed")
        await dialogue.record_email_read_focus(
            conversation_id,
            {
                **result,
                "principal_id": actor.user_key,
                "provider": provider,
                "account_id": account_id,
                "query_kind": "sender_search",
                "messages": messages,
                "contact": contact,
                "selected_index": 0,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        response = (
            _latest_sender_response(provider, person, messages)
            if latest_only
            else _sender_search_response(
                provider,
                person,
                messages,
                exact=bool(result.get("exact")),
            )
        )
        return {"success": True, "response": response, "intent": "email_mailbox_read"}

    async def begin_contact_clarification(
        accounts: Sequence[Mapping[str, Any]],
        *,
        provider: str | None,
        account_id: str | None,
        person_query: str,
        candidates: Sequence[Mapping[str, Any]],
        latest_only: bool,
        prompt: str,
        missing_slot: str,
    ) -> dict[str, object]:
        await dialogue.begin_goal(
            conversation_id,
            "email_read_contact_clarification",
            status="awaiting_slot",
            slots={
                "principal_id": actor.user_key,
                "conversation_id": conversation_id,
                "intent": "latest_email_from_person" if latest_only else "email_from_person",
                "provider": provider,
                "account_id": account_id,
                "accounts": scoped_accounts(accounts),
                "person_query": person_query,
                "candidates": [dict(item) for item in candidates[:100]],
                "latest_only": latest_only,
                "request_id": request_id or str(uuid.uuid4()),
            },
            missing_slots=(missing_slot,),
            prompt=prompt,
            ttl_seconds=600,
        )
        return {
            "success": True,
            "response": prompt,
            "intent": "email_read_contact_clarification",
        }

    async def resolve_contact_for_account(
        account: Mapping[str, Any],
        *,
        accounts: Sequence[Mapping[str, Any]],
        person_query: str,
        latest_only: bool,
        resolution_query: str | None = None,
    ) -> dict[str, object]:
        query = str(resolution_query or person_query).strip()
        resolution = await email_policies.resolve_email_contact(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            query=query,
            request_id=request_id or str(uuid.uuid4()),
        )
        candidates = _trusted_contact_candidates(resolution)
        unique_addresses = list(
            dict.fromkeys(str(item.get("address") or "") for item in candidates)
        )
        if len(unique_addresses) == 1:
            selected = next(
                item for item in candidates if item.get("address") == unique_addresses[0]
            )
            display_name = str(selected.get("display_name") or query).strip() or query
            return await execute_sender_read(
                account,
                person=display_name,
                address=unique_addresses[0],
                candidate=selected,
                latest_only=latest_only,
            )
        if candidates:
            prompt = _contact_clarification_prompt(query, candidates)
        elif resolution.get("available") is False:
            prompt = (
                "I couldn't verify that contact safely just now. "
                "Which exact email address do you mean?"
            )
        else:
            prompt = (
                f"I couldn't uniquely match {query} to a trusted contact. "
                "Which exact email address do you mean?"
            )
        return await begin_contact_clarification(
            accounts,
            provider=str(account["provider"]),
            account_id=str(account["account_id"]),
            person_query=query,
            candidates=candidates,
            latest_only=latest_only,
            prompt=prompt,
            missing_slot="contact_identity",
        )

    if (
        dialogue_state.active_goal == "email_read_contact_clarification"
        and dialogue_state.status == "awaiting_slot"
    ):
        slots = dict(dialogue_state.slots)
        if (
            str(slots.get("principal_id") or "") != actor.user_key
            or str(slots.get("conversation_id") or "") != conversation_id
        ):
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover that email clarification.",
                "intent": "email_read_contact_invalid",
            }
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I won't search that mailbox.",
                "intent": "email_read_contact_cancelled",
            }
        available_accounts = await connected_accounts()
        allowed = {
            (str(item.get("provider") or ""), str(item.get("account_id") or ""))
            for item in slots.get("accounts") or ()
            if isinstance(item, Mapping)
        }
        available_accounts = [
            item
            for item in available_accounts
            if (str(item.get("provider") or ""), str(item.get("account_id") or "")) in allowed
        ]
        selected_provider = str(slots.get("provider") or "") or None
        address_like_reply = any(marker in str(text) for marker in ("@", "<", ">"))
        provider_reply = None if address_like_reply else provider_from_text(command)
        if provider_reply is not None:
            selected_provider = provider_reply
        selected_accounts = [
            item for item in available_accounts if item.get("provider") == selected_provider
        ]
        if selected_provider is None:
            return await begin_contact_clarification(
                available_accounts,
                provider=None,
                account_id=None,
                person_query=str(slots.get("person_query") or "that person"),
                candidates=[],
                latest_only=bool(slots.get("latest_only")),
                prompt="Do you mean Gmail or Outlook?",
                missing_slot="provider",
            )
        if len(selected_accounts) != 1:
            return await begin_contact_clarification(
                available_accounts,
                provider=selected_provider,
                account_id=None,
                person_query=str(slots.get("person_query") or "that person"),
                candidates=[],
                latest_only=bool(slots.get("latest_only")),
                prompt=(
                    f"Which {'Outlook' if selected_provider == 'microsoft_outlook' else 'Gmail'} "
                    "account do you mean?"
                ),
                missing_slot="account_identity",
            )
        account = selected_accounts[0]
        previous_provider = str(slots.get("provider") or "") or None
        if previous_provider != selected_provider:
            return await resolve_contact_for_account(
                account,
                accounts=available_accounts,
                person_query=str(slots.get("person_query") or "that person"),
                latest_only=bool(slots.get("latest_only")),
            )
        contact_candidates = [
            dict(item) for item in slots.get("candidates") or () if isinstance(item, Mapping)
        ]
        explicit_address = _explicit_read_sender_address(text)
        if explicit_address is not None:
            display_name, canonical_address = explicit_address
            selected_contact = next(
                (
                    item
                    for item in contact_candidates
                    if str(item.get("address") or "").casefold() == canonical_address
                ),
                None,
            )
            sender_display = (
                str((selected_contact or {}).get("display_name") or display_name).strip()
                or str(slots.get("person_query") or canonical_address).strip()
                or canonical_address
            )
            return await execute_sender_read(
                account,
                person=sender_display,
                address=canonical_address,
                candidate=selected_contact,
                latest_only=bool(slots.get("latest_only")),
                source=(
                    "trusted_contact"
                    if selected_contact is not None
                    else "explicit_current_turn_address"
                ),
            )
        if "@" in str(text) or "<" in str(text) or ">" in str(text):
            return await begin_contact_clarification(
                available_accounts,
                provider=selected_provider,
                account_id=str(account["account_id"]),
                person_query=str(slots.get("person_query") or "that person"),
                candidates=contact_candidates,
                latest_only=bool(slots.get("latest_only")),
                prompt="Please give me one exact email address.",
                missing_slot="contact_identity",
            )
        if not contact_candidates:
            return await resolve_contact_for_account(
                account,
                accounts=available_accounts,
                person_query=str(slots.get("person_query") or "that person"),
                latest_only=bool(slots.get("latest_only")),
                resolution_query=str(text),
            )
        contact_matches = _select_trusted_contact_candidates(text, contact_candidates)
        unique_addresses = list(
            dict.fromkeys(str(item.get("address") or "") for item in contact_matches)
        )
        if len(unique_addresses) == 1:
            selected_contact = next(
                item for item in contact_matches if item.get("address") == unique_addresses[0]
            )
            display_name = (
                str(
                    selected_contact.get("display_name")
                    or slots.get("person_query")
                    or "that sender"
                ).strip()
                or "that sender"
            )
            return await execute_sender_read(
                account,
                person=display_name,
                address=unique_addresses[0],
                candidate=selected_contact,
                latest_only=bool(slots.get("latest_only")),
            )
        if contact_matches:
            return await begin_contact_clarification(
                available_accounts,
                provider=selected_provider,
                account_id=str(account["account_id"]),
                person_query=str(slots.get("person_query") or "that person"),
                candidates=contact_matches,
                latest_only=bool(slots.get("latest_only")),
                prompt=_contact_clarification_prompt(
                    str(
                        contact_matches[0].get("display_name")
                        or slots.get("person_query")
                        or "that person"
                    ),
                    contact_matches,
                ),
                missing_slot="contact_identity",
            )
        return await resolve_contact_for_account(
            account,
            accounts=available_accounts,
            person_query=str(slots.get("person_query") or "that person"),
            latest_only=bool(slots.get("latest_only")),
            resolution_query=str(text),
        )

    async def snapshot_and_confirm(
        accounts: Sequence[Mapping[str, Any]],
        *,
        operation: str,
        filter_kind: str,
        authorization_text: str,
        action_request_id: str,
    ) -> dict[str, object]:
        snapshots: list[dict[str, Any]] = []
        for selected in accounts:
            scoped_request_id = (
                f"{action_request_id}:{selected['provider']}:{selected['account_id']}"
            )
            snapshot = await email_policies.snapshot_bulk_action(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                provider=str(selected["provider"]),
                account_id=str(selected["account_id"]),
                operation=operation,
                filter_kind=filter_kind,
                original_authorization_text=authorization_text,
                request_id=scoped_request_id,
                task_group_id=action_request_id,
            )
            if not snapshot.get("success"):
                return {
                    "success": False,
                    "response": (
                        "I couldn't freeze an exact set of messages safely, so I haven't changed "
                        "any email."
                    ),
                    "intent": "email_bulk_snapshot_failed",
                }
            if int(snapshot.get("intended_count") or 0) > 0:
                snapshots.append(snapshot)
            else:
                await email_policies.cancel_bulk_action(
                    principal_id=actor.user_key,
                    conversation_id=conversation_id,
                    bulk_action_id=str(snapshot["bulk_action_id"]),
                )
        if not snapshots:
            return {
                "success": True,
                "response": "I couldn't find any messages matching that exact scope.",
                "intent": "email_bulk_no_candidates",
            }
        if len(snapshots) == 1:
            item = snapshots[0]
            prompt = _bulk_confirmation_prompt(
                str(item["provider"]),
                operation,
                int(item["intended_count"]),
                filter_kind,
            )
        else:
            parts = [
                (
                    f"{int(item['intended_count'])} in "
                    f"{'Gmail' if item['provider'] == 'google_gmail' else 'Outlook'}"
                )
                for item in snapshots
            ]
            destinations = " and ".join(
                _email_destination(str(item["provider"]), operation) for item in snapshots
            )
            prompt = (
                f"I found {' and '.join(parts)}. Do you really want that exact frozen set moved "
                f"to {destinations}?"
            )
        await dialogue.begin_goal(
            conversation_id,
            "email_bulk_confirmation",
            status="awaiting_confirmation",
            slots={
                "principal_id": actor.user_key,
                "conversation_id": conversation_id,
                "bulk_action_ids": [str(item["bulk_action_id"]) for item in snapshots],
                "provider_accounts": [
                    {"provider": item["provider"], "account_id": item["account_id"]}
                    for item in snapshots
                ],
                "operation": operation,
                "filter_kind": filter_kind,
                "candidate_counts": [int(item["intended_count"]) for item in snapshots],
                "original_authorization_text": authorization_text,
                "idempotency_key": action_request_id,
            },
            prompt=prompt,
            ttl_seconds=600,
        )
        return {
            "success": True,
            "response": prompt,
            "intent": "email_bulk_awaiting_confirmation",
        }

    def accounts_for_cleanup_scope(
        accounts: Sequence[Mapping[str, Any]], scope: EmailCleanupIntent
    ) -> list[dict[str, Any]]:
        selected = [dict(item) for item in accounts]
        if scope.provider_scope in {"google_gmail", "microsoft_outlook"}:
            selected = [item for item in selected if item.get("provider") == scope.provider_scope]
        return selected

    async def begin_compound_cleanup_clarification(
        accounts: Sequence[Mapping[str, Any]],
        *,
        scope: EmailCleanupIntent,
        authorization_text: str,
        action_request_id: str,
        prompt: str,
    ) -> dict[str, object]:
        await dialogue.begin_goal(
            conversation_id,
            "email_compound_cleanup_scope",
            status="awaiting_slot",
            slots={
                "principal_id": actor.user_key,
                "conversation_id": conversation_id,
                "accounts": scoped_accounts(accounts),
                "scope": scope.as_dict(),
                "original_authorization_text": authorization_text,
                "idempotency_key": action_request_id,
            },
            missing_slots=("cleanup_scope",),
            prompt=prompt,
            ttl_seconds=600,
        )
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "awaiting_clarification",
            "response": prompt,
            "intent": "email_compound_cleanup_needs_scope",
        }

    async def snapshot_compound_and_confirm(
        accounts: Sequence[Mapping[str, Any]],
        *,
        scope: EmailCleanupIntent,
        authorization_text: str,
        action_request_id: str,
    ) -> dict[str, object]:
        snapshots: list[dict[str, Any]] = []
        provider_results: list[dict[str, Any]] = []
        clauses = [item.as_dict() for item in scope.clauses]
        for selected in accounts:
            provider = str(selected["provider"])
            account_id = str(selected["account_id"])
            snapshot = await email_policies.snapshot_compound_bulk_action(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                provider=provider,
                account_id=account_id,
                operation=str(scope.operation),
                clauses=clauses,
                combination=scope.combination,
                original_authorization_text=authorization_text,
                request_id=f"{action_request_id}:{provider}:{account_id}:compound",
                task_group_id=action_request_id,
            )
            provider_results.append(
                {
                    "provider": provider,
                    "account_id": account_id,
                    "success": bool(snapshot.get("success")),
                    "intended_count": int(snapshot.get("intended_count") or 0),
                    "status": snapshot.get("status"),
                    "failure_kind": snapshot.get("failure_kind"),
                    "error": snapshot.get("error"),
                    "unsupported_clauses": list(snapshot.get("unsupported_clauses") or ()),
                }
            )
            if snapshot.get("success"):
                snapshots.append(snapshot)

        failures = [
            item
            for item in provider_results
            if not item["success"]
            and (item.get("failure_kind") or item.get("status")) != "unsupported_scope"
        ]
        if failures:
            for snapshot in snapshots:
                await email_policies.cancel_bulk_action(
                    principal_id=actor.user_key,
                    conversation_id=conversation_id,
                    bulk_action_id=str(snapshot["bulk_action_id"]),
                )
            failed_names = [
                "Outlook" if item["provider"] == "microsoft_outlook" else "Gmail"
                for item in failures
            ]
            return {
                "success": False,
                "turn_handled": True,
                "action_outcome": "not_started",
                "provider_results": provider_results,
                "response": (
                    f"I couldn't safely build the exact set for {' and '.join(failed_names)}, "
                    "so nothing was changed."
                ),
                "intent": "email_compound_cleanup_snapshot_failed",
            }

        actionable = [item for item in snapshots if int(item.get("intended_count") or 0) > 0]
        for snapshot in snapshots:
            if int(snapshot.get("intended_count") or 0) == 0:
                await email_policies.cancel_bulk_action(
                    principal_id=actor.user_key,
                    conversation_id=conversation_id,
                    bulk_action_id=str(snapshot["bulk_action_id"]),
                )
        if not actionable:
            await dialogue.clear_goal(conversation_id, outcome="no_candidates")
            unsupported_outlook_categories = any(
                item["provider"] == "microsoft_outlook"
                and item.get("status") == "unsupported_scope"
                and any(
                    str(clause.get("type") or "") == "category"
                    for clause in item["unsupported_clauses"]
                    if isinstance(clause, Mapping)
                )
                for item in provider_results
            )
            return {
                "success": True,
                "turn_handled": True,
                "action_outcome": "not_started",
                "provider_results": provider_results,
                "response": (
                    "Outlook doesn't expose Gmail-style Promotions or Social labels, so I "
                    "can't safely build that Outlook cleanup set. Nothing was changed."
                    if unsupported_outlook_categories
                    else "I couldn't find any messages matching that exact scope."
                ),
                "intent": "email_compound_cleanup_no_candidates",
            }

        counts = " and ".join(
            f"{int(item['intended_count'])} "
            f"{'Outlook message' if item['provider'] == 'microsoft_outlook' else 'Gmail message'}"
            f"{'s' if int(item['intended_count']) != 1 else ''}"
            for item in provider_results
        )
        destinations = " and ".join(
            dict.fromkeys(
                _email_destination(str(item["provider"]), str(scope.operation))
                for item in actionable
            )
        )
        unsupported_outlook_categories = any(
            item["provider"] == "microsoft_outlook"
            and any(
                str(clause.get("type") or "") == "category"
                for clause in item["unsupported_clauses"]
                if isinstance(clause, Mapping)
            )
            for item in provider_results
        )
        limitation = (
            " Outlook doesn't expose Gmail-style promotion or social labels, so its set "
            "uses only the other grounded filters you requested."
            if unsupported_outlook_categories
            else ""
        )
        verb = "archive" if scope.operation == "archive" else "move"
        prompt = (
            f"I found {counts} matching that exact scope."
            f"{_cleanup_scope_warning(scope)}{limitation} Shall I {verb} this exact frozen set"
            f"{' to ' + destinations if verb == 'move' else ''}?"
        )
        await dialogue.begin_goal(
            conversation_id,
            "email_bulk_confirmation",
            status="awaiting_confirmation",
            slots={
                "principal_id": actor.user_key,
                "conversation_id": conversation_id,
                "bulk_action_ids": [str(item["bulk_action_id"]) for item in actionable],
                "bulk_action_context": [
                    {
                        "bulk_action_id": str(item["bulk_action_id"]),
                        "provider": item["provider"],
                        "account_id": item["account_id"],
                        "intended_count": int(item["intended_count"]),
                    }
                    for item in actionable
                ],
                "provider_accounts": [
                    {"provider": item["provider"], "account_id": item["account_id"]}
                    for item in provider_results
                ],
                "operation": scope.operation,
                "filter_kind": "compound",
                "structured_scope": scope.as_dict(),
                "provider_results": provider_results,
                "original_authorization_text": authorization_text,
                "idempotency_key": action_request_id,
            },
            prompt=prompt,
            ttl_seconds=600,
        )
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "awaiting_confirmation",
            "provider_results": provider_results,
            "response": prompt,
            "intent": "email_compound_cleanup_awaiting_confirmation",
        }

    async def snapshot_repeat_cleanup(
        account: Mapping[str, Any],
        *,
        cleanup_mode: str,
        cleanup_age_days: int,
        authorization_text: str,
        action_request_id: str,
        inherited_slots: Mapping[str, Any] | None = None,
    ) -> dict[str, object]:
        provider = str(account.get("provider") or "")
        account_id = str(account.get("account_id") or "")
        frozen = await email_policies.snapshot_safe_cleanup_action(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            provider=provider,
            account_id=account_id,
            operation=cleanup_mode,
            cleanup_age_days=cleanup_age_days,
            original_authorization_text=authorization_text,
            request_id=f"{action_request_id}:{provider}:{account_id}:safe",
        )
        if not frozen.get("success"):
            return {
                "success": False,
                "response": "I couldn't freeze the exact safe cleanup set, so I haven't changed anything.",
                "intent": "email_cleanup_repeat_snapshot_failed",
            }
        if int(frozen.get("intended_count") or 0) == 0:
            await email_policies.cancel_bulk_action(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                bulk_action_id=str(frozen["bulk_action_id"]),
            )
            return {
                "success": True,
                "response": "I couldn't find any more email matching that safe cleanup rule.",
                "intent": "email_cleanup_repeat_no_candidates",
            }
        prompt = _repeat_cleanup_prompt(provider, age_days=cleanup_age_days, mode=cleanup_mode)
        await dialogue.begin_goal(
            conversation_id,
            "email_cleanup_repeat_confirmation",
            status="awaiting_confirmation",
            slots={
                **dict(inherited_slots or {}),
                "principal_id": actor.user_key,
                "conversation_id": conversation_id,
                "provider": provider,
                "account_id": account_id,
                "cleanup_mode": cleanup_mode,
                "cleanup_age_days": cleanup_age_days,
                "bulk_action_id": str(frozen["bulk_action_id"]),
                "candidate_count": int(frozen["intended_count"]),
                "original_authorization_text": authorization_text,
                "idempotency_key": action_request_id,
            },
            prompt=prompt,
            ttl_seconds=600,
        )
        return {
            "success": True,
            "response": prompt,
            "intent": "email_cleanup_repeat_awaiting_confirmation",
        }

    if (
        dialogue_state.active_goal == "email_compound_cleanup_scope"
        and dialogue_state.status == "awaiting_slot"
    ):
        slots = dict(dialogue_state.slots)
        if (
            str(slots.get("principal_id") or "") != actor.user_key
            or str(slots.get("conversation_id") or "") != conversation_id
        ):
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "turn_handled": True,
                "action_outcome": "not_started",
                "response": "I can't safely recover that cleanup request, so nothing was changed.",
                "intent": "email_compound_cleanup_invalid",
            }
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "turn_handled": True,
                "action_outcome": "cancelled",
                "response": "Okay, I haven't changed any email.",
                "intent": "email_compound_cleanup_cancelled",
            }
        raw_scope = slots.get("scope")
        existing_scope = EmailCleanupIntent.from_dict(
            dict(raw_scope) if isinstance(raw_scope, Mapping) else {}
        )
        update = classify_email_cleanup(text)
        if update is None:
            return await begin_compound_cleanup_clarification(
                [dict(item) for item in slots.get("accounts") or ()],
                scope=existing_scope,
                authorization_text=str(slots.get("original_authorization_text") or text),
                action_request_id=str(slots.get("idempotency_key") or request_id or uuid.uuid4()),
                prompt=str(
                    dialogue_state.prompt or "Which messages should I include in that cleanup?"
                ),
            )
        scope = _merge_cleanup_intent(existing_scope, update)
        available_cleanup_accounts = await connected_accounts()
        allowed = {
            (str(item.get("provider") or ""), str(item.get("account_id") or ""))
            for item in slots.get("accounts") or ()
            if isinstance(item, Mapping)
        }
        available_cleanup_accounts = [
            item
            for item in available_cleanup_accounts
            if (str(item.get("provider") or ""), str(item.get("account_id") or "")) in allowed
        ]
        selected_accounts_for_scope = accounts_for_cleanup_scope(available_cleanup_accounts, scope)
        if not selected_accounts_for_scope:
            return await begin_compound_cleanup_clarification(
                available_cleanup_accounts,
                scope=scope,
                authorization_text=str(slots.get("original_authorization_text") or text),
                action_request_id=str(slots.get("idempotency_key") or request_id or uuid.uuid4()),
                prompt="That mailbox isn't connected and healthy. Do you mean Gmail or Outlook?",
            )
        if scope.operation is None:
            return await begin_compound_cleanup_clarification(
                available_cleanup_accounts,
                scope=scope,
                authorization_text=str(slots.get("original_authorization_text") or text),
                action_request_id=str(slots.get("idempotency_key") or request_id or uuid.uuid4()),
                prompt=(
                    "Should I archive the matching messages, move them to the recoverable deleted "
                    "folders, or only remove promotional and social mail?"
                ),
            )
        if not scope.clauses:
            return await begin_compound_cleanup_clarification(
                available_cleanup_accounts,
                scope=scope,
                authorization_text=str(slots.get("original_authorization_text") or text),
                action_request_id=str(slots.get("idempotency_key") or request_id or uuid.uuid4()),
                prompt="Which messages should I include in that cleanup?",
            )
        if any(
            item.type == "unread_age" and item.older_than_days is None for item in scope.clauses
        ):
            return await begin_compound_cleanup_clarification(
                available_cleanup_accounts,
                scope=scope,
                authorization_text=str(slots.get("original_authorization_text") or text),
                action_request_id=str(slots.get("idempotency_key") or request_id or uuid.uuid4()),
                prompt="How old should unread messages be before I include them?",
            )
        return await snapshot_compound_and_confirm(
            selected_accounts_for_scope,
            scope=scope,
            authorization_text=(
                f"{str(slots.get('original_authorization_text') or '').strip()}\n"
                f"Cleanup scope clarification: {str(text).strip()}"
            ).strip(),
            action_request_id=request_id or str(uuid.uuid4()),
        )

    if (
        dialogue_state.active_goal == "email_bulk_account_selection"
        and dialogue_state.status == "awaiting_slot"
    ):
        slots = dict(dialogue_state.slots)
        if (
            str(slots.get("principal_id") or "") != actor.user_key
            or str(slots.get("conversation_id") or "") != conversation_id
        ):
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover that mailbox choice, so I haven't changed anything.",
                "intent": "email_bulk_invalid",
            }
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I haven't changed any email.",
                "intent": "email_bulk_cancelled",
            }
        candidates = [
            dict(item) for item in slots.get("accounts") or () if isinstance(item, Mapping)
        ]
        if command in {"both", "do both", "both accounts"}:
            selected_accounts = candidates
        else:
            requested_provider = _email_provider_from_command(command)
            selected_accounts = [
                item for item in candidates if item.get("provider") == requested_provider
            ]
        if not selected_accounts:
            return {
                "success": True,
                "response": "Do you mean Gmail, Outlook, or both?",
                "intent": "email_bulk_needs_account",
            }
        return await snapshot_and_confirm(
            selected_accounts,
            operation=str(slots["operation"]),
            filter_kind=str(slots["filter_kind"]),
            authorization_text=str(slots["original_authorization_text"]),
            action_request_id=str(slots["idempotency_key"]),
        )

    if (
        dialogue_state.active_goal == "email_bulk_confirmation"
        and dialogue_state.status == "awaiting_confirmation"
    ):
        slots = dict(dialogue_state.slots)
        scoped = (
            str(slots.get("principal_id") or "") == actor.user_key
            and str(slots.get("conversation_id") or "") == conversation_id
            and bool(slots.get("bulk_action_ids"))
            and str(slots.get("original_authorization_text") or "").strip()
            and str(slots.get("idempotency_key") or "").strip()
        )
        if not scoped:
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover that exact email action, so I haven't changed anything.",
                "intent": "email_bulk_invalid",
            }
        action_ids = [str(item) for item in slots.get("bulk_action_ids") or () if str(item)]
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            for action_id in action_ids:
                await email_policies.cancel_bulk_action(
                    principal_id=actor.user_key,
                    conversation_id=conversation_id,
                    bulk_action_id=action_id,
                )
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I haven't changed any email.",
                "intent": "email_bulk_cancelled",
            }
        structured_scope_value = slots.get("structured_scope")
        structured_scope = (
            EmailCleanupIntent.from_dict(structured_scope_value)
            if isinstance(structured_scope_value, Mapping)
            else None
        )
        structured_update = classify_email_cleanup(text) if structured_scope is not None else None
        if (
            structured_scope is not None
            and structured_update is not None
            and command not in _EMAIL_HISTORY_AFFIRMATIVES
        ):
            for action_id in action_ids:
                await email_policies.cancel_bulk_action(
                    principal_id=actor.user_key,
                    conversation_id=conversation_id,
                    bulk_action_id=action_id,
                )
            revised = _merge_cleanup_intent(structured_scope, structured_update)
            accounts = [
                dict(item)
                for item in slots.get("provider_accounts") or ()
                if isinstance(item, Mapping)
            ]
            accounts = accounts_for_cleanup_scope(accounts, revised)
            if not accounts:
                return await begin_compound_cleanup_clarification(
                    [
                        dict(item)
                        for item in slots.get("provider_accounts") or ()
                        if isinstance(item, Mapping)
                    ],
                    scope=revised,
                    authorization_text=str(text),
                    action_request_id=request_id or str(uuid.uuid4()),
                    prompt="That mailbox isn't available. Do you mean Gmail, Outlook, or both?",
                )
            if not revised.clauses:
                return await begin_compound_cleanup_clarification(
                    accounts,
                    scope=revised,
                    authorization_text=str(text),
                    action_request_id=request_id or str(uuid.uuid4()),
                    prompt="Which messages should I include in that cleanup?",
                )
            return await snapshot_compound_and_confirm(
                accounts,
                scope=revised,
                authorization_text=str(text),
                action_request_id=request_id or str(uuid.uuid4()),
            )
        revised_scope = _bulk_email_scope(command)
        if revised_scope is not None and command not in _EMAIL_HISTORY_AFFIRMATIVES:
            for action_id in action_ids:
                await email_policies.cancel_bulk_action(
                    principal_id=actor.user_key,
                    conversation_id=conversation_id,
                    bulk_action_id=action_id,
                )
            return await snapshot_and_confirm(
                [dict(item) for item in slots.get("provider_accounts") or ()],
                operation=revised_scope[0],
                filter_kind=revised_scope[1],
                authorization_text=str(text),
                action_request_id=request_id or str(uuid.uuid4()),
            )
        if command in _EMAIL_HISTORY_AFFIRMATIVES:
            results = []
            provider_by_action = {
                str(item.get("bulk_action_id") or ""): dict(item)
                for item in slots.get("bulk_action_context") or ()
                if isinstance(item, Mapping) and str(item.get("bulk_action_id") or "")
            }
            for action_id in action_ids:
                try:
                    result = await email_policies.execute_bulk_action(
                        principal_id=actor.user_key,
                        conversation_id=conversation_id,
                        bulk_action_id=action_id,
                    )
                except ValueError as exc:
                    provider_result = provider_by_action.get(action_id, {})
                    intended = int(provider_result.get("intended_count") or 0)
                    result = {
                        "success": False,
                        "bulk_action_id": action_id,
                        "provider": provider_result.get("provider"),
                        "account_id": provider_result.get("account_id"),
                        "operation": slots.get("operation"),
                        "status": "provider_unavailable",
                        "intended_count": intended,
                        "succeeded_count": 0,
                        "failed_count": intended,
                        "remaining_count": 0,
                        "halt_reason": str(exc),
                    }
                results.append(result)
                if result.get("bulk_action_id"):
                    await dialogue.record_email_bulk_focus(conversation_id, result)
            await dialogue.clear_goal(
                conversation_id,
                outcome=(
                    "completed"
                    if results and all(item.get("success") for item in results)
                    else "partial"
                ),
            )
            if len(results) == 1:
                response = _bulk_execution_response(results[0])
            else:
                response = " ".join(_bulk_execution_response(item) for item in results)
            succeeded_results = [
                item
                for item in results
                if item.get("success") or int(item.get("succeeded_count") or 0) > 0
            ]
            failed_results = [item for item in results if not item.get("success")]
            return {
                "success": bool(results) and all(item.get("success") for item in results),
                "turn_handled": True,
                "action_outcome": (
                    "succeeded"
                    if results and not failed_results
                    else "partial"
                    if succeeded_results
                    else "failed"
                ),
                "provider_results": results,
                "response": response,
                "intent": "email_bulk_executed",
            }
        return {
            "success": True,
            "response": str(dialogue_state.prompt or "Do you want me to continue?"),
            "intent": "email_bulk_awaiting_confirmation",
        }
    if (
        dialogue_state.active_goal == "email_cleanup_repeat_account_selection"
        and dialogue_state.status == "awaiting_slot"
    ):
        slots = dict(dialogue_state.slots)
        scoped = (
            str(slots.get("principal_id") or "") == actor.user_key
            and str(slots.get("conversation_id") or "") == conversation_id
            and str(slots.get("original_authorization_text") or "").strip()
            and str(slots.get("idempotency_key") or "").strip()
        )
        if not scoped:
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover that cleanup request, so I haven't changed any email.",
                "intent": "email_cleanup_repeat_invalid",
            }
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I won't run that cleanup.",
                "intent": "email_cleanup_repeat_cancelled",
            }
        requested_provider = _email_provider_from_command(command)
        accounts = [dict(item) for item in slots.get("accounts") or () if isinstance(item, Mapping)]
        matches = [item for item in accounts if item.get("provider") == requested_provider]
        if requested_provider is None or len(matches) != 1:
            return {
                "success": True,
                "response": "Do you mean your Gmail account or your Outlook account?",
                "intent": "email_cleanup_repeat_needs_account",
            }
        account = matches[0]
        age_days = int(slots.get("cleanup_age_days") or 30)
        mode = str(slots.get("cleanup_mode") or "trash")
        return await snapshot_repeat_cleanup(
            account,
            cleanup_mode=mode,
            cleanup_age_days=age_days,
            authorization_text=str(slots["original_authorization_text"]),
            action_request_id=str(slots["idempotency_key"]),
            inherited_slots=slots,
        )
    if (
        dialogue_state.active_goal == "email_cleanup_repeat_confirmation"
        and dialogue_state.status == "awaiting_confirmation"
    ):
        slots = dict(dialogue_state.slots)
        scoped = (
            str(slots.get("principal_id") or "") == actor.user_key
            and str(slots.get("conversation_id") or "") == conversation_id
            and str(slots.get("provider") or "") in {"google_gmail", "microsoft_outlook"}
            and str(slots.get("account_id") or "").strip()
            and str(slots.get("bulk_action_id") or "").strip()
            and str(slots.get("original_authorization_text") or "").strip()
            and str(slots.get("idempotency_key") or "").strip()
        )
        if not scoped:
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover that cleanup request, so I haven't changed any email.",
                "intent": "email_cleanup_repeat_invalid",
            }
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I won't run that cleanup.",
                "intent": "email_cleanup_repeat_cancelled",
            }
        revised_scope = _bulk_email_scope(command)
        if revised_scope is not None:
            await dialogue.clear_goal(conversation_id, outcome="scope_changed")
            return await snapshot_and_confirm(
                [
                    {
                        "provider": str(slots["provider"]),
                        "account_id": str(slots["account_id"]),
                    }
                ],
                operation=revised_scope[0],
                filter_kind=revised_scope[1],
                authorization_text=str(text),
                action_request_id=request_id or str(uuid.uuid4()),
            )
        if command in _EMAIL_HISTORY_AFFIRMATIVES:
            result = await email_policies.execute_bulk_action(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                bulk_action_id=str(slots.get("bulk_action_id") or ""),
            )
            await dialogue.clear_goal(
                conversation_id,
                outcome="completed" if result.get("success") else "failed",
            )
            moved = int(result.get("succeeded_count") or 0)
            if result.get("bulk_action_id"):
                await dialogue.record_email_bulk_focus(conversation_id, result)
            folder = "Gmail Bin" if slots["provider"] == "google_gmail" else "Outlook Deleted Items"
            if not result.get("success"):
                response = _bulk_execution_response(result)
            elif str(slots.get("cleanup_mode") or "trash") == "archive":
                response = f"Done — I archived {moved} matching email{'s' if moved != 1 else ''}."
            else:
                response = (
                    f"Done — I moved {moved} matching email{'s' if moved != 1 else ''} "
                    f"to your {folder}."
                )
            return {
                "success": bool(result.get("success")),
                "response": response,
                "intent": "email_cleanup_repeat",
            }
        return {
            "success": True,
            "response": str(dialogue_state.prompt or "Use the same cleanup rule as before?"),
            "intent": "email_cleanup_repeat_awaiting_confirmation",
        }
    if (
        dialogue_state.active_goal == "email_cleanup_confirmation"
        and dialogue_state.status == "awaiting_confirmation"
    ):
        if command in {
            "cancel",
            "cancel it",
            "never mind",
            "nevermind",
            "don't do it",
            "dont do it",
            "no",
            "no thanks",
        }:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I won't enable that cleanup.",
                "intent": "email_cleanup_cancelled",
            }
        if command in {"yes", "yeah", "yep", "go ahead", "do it", "confirm"}:
            slots = dict(dialogue_state.slots)
            authorization_text = str(slots.get("original_authorization_text") or "")
            if not _email_cleanup_policy_request(authorization_text):
                await dialogue.clear_goal(conversation_id, outcome="invalid")
                return {
                    "success": False,
                    "response": "I couldn't safely recover the cleanup request, so I haven't changed anything.",
                    "intent": "email_cleanup_confirmation_expired",
                }
            configured = await email_policies.configure_assistant(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                inbox_cleanup=True,
                cleanup_dry_run=False,
                cleanup_mode=str(slots.get("cleanup_mode") or "trash"),
                cleanup_age_days=int(slots.get("cleanup_age_days") or 30),
            )
            await dialogue.clear_goal(conversation_id, outcome="confirmed")
            action = (
                "archive"
                if configured["cleanup_mode"] == "archive"
                else "move to the account's recoverable deleted folder"
            )
            return {
                "success": True,
                "response": (
                    f"Okay — I’ll {action} only read, low-value promotional or newsletter mail "
                    f"once it’s {configured['cleanup_age_days']} days old. I’ll keep anything uncertain."
                ),
                "intent": "email_cleanup_settings",
            }
        return {
            "success": True,
            "response": "Would you like me to enable that safe cleanup policy?",
            "intent": "email_cleanup_awaiting_confirmation",
        }
    if (
        dialogue_state.active_goal == "email_cleanup_restore_selection"
        and dialogue_state.status == "awaiting_slot"
    ):
        if command in _EMAIL_HISTORY_CANCELLATIONS:
            await dialogue.clear_goal(conversation_id, outcome="cancelled")
            return {
                "success": True,
                "response": "Okay, I won't restore anything.",
                "intent": "email_cleanup_restore_cancelled",
            }
        slots = dict(dialogue_state.slots)
        if (
            str(slots.get("principal_id") or "") != actor.user_key
            or str(slots.get("conversation_id") or "") != conversation_id
        ):
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover which cleanup email you meant, so I haven't restored anything.",
                "intent": "email_cleanup_restore_expired",
            }
        original = " ".join(str(slots.get("original_authorization_text") or "").casefold().split())
        candidates = [
            dict(item)
            for item in slots.get("candidates") or ()
            if isinstance(item, Mapping) and str(item.get("message_id") or "").strip()
        ][:10]
        if not _explicit_cleanup_restore_request(original) or not candidates:
            await dialogue.clear_goal(conversation_id, outcome="invalid")
            return {
                "success": False,
                "response": "I can't safely recover which cleanup email you meant, so I haven't restored anything.",
                "intent": "email_cleanup_restore_expired",
            }
        selected: dict[str, Any] | None = None
        number = re.fullmatch(r"(?:number\s+)?(\d{1,2})(?:st|nd|rd|th)?", command)
        if number is not None:
            index = int(number.group(1)) - 1
            if 0 <= index < len(candidates):
                selected = candidates[index]
        if selected is None and command not in _EMAIL_HISTORY_AFFIRMATIVES:
            matches = [
                item
                for item in candidates
                if command
                and command
                in " ".join(
                    str(item.get(key) or "")
                    for key in ("sender_display_name", "sender_address", "subject")
                ).casefold()
            ]
            if len(matches) == 1:
                selected = matches[0]
        if selected is None:
            return {
                "success": True,
                "response": "Which one should I restore? You can give me its number, sender or subject.",
                "intent": "email_cleanup_restore_awaiting_selection",
            }
        restored = await email_policies.restore_cleanup_item(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            message_id=str(selected["message_id"]),
            request_id=request_id or str(uuid.uuid4()),
        )
        await dialogue.clear_goal(
            conversation_id,
            outcome="confirmed" if restored.get("restored") else "not_completed",
        )
        return {
            "success": bool(restored.get("success")),
            "response": (
                f"Done — I restored {_cleanup_history_item_label(selected)}."
                if restored.get("restored")
                else "I couldn't verify that email was restored, so I haven't claimed it was."
            ),
            "intent": "email_cleanup_restore",
        }
    if dialogue_state.active_goal:
        # AIEngine owns all other durable pending-task continuations and runs
        # them before generic intent/tool routing. Do not intercept their slot
        # answers with Email Assistant status/configuration commands.
        return None

    if command in {
        "tell me what you can do",
        "what can you do with email",
        "what can you do with my email",
        "what can the email assistant do",
    }:
        snapshotter = getattr(external_agent, "capability_snapshot", None)
        capabilities: list[dict[str, Any]] = []
        if snapshotter is not None:
            capabilities = [
                dict(item)
                for item in await snapshotter(refresh=False, principal_id=actor.user_key)
                if isinstance(item, Mapping)
            ]
        available = {
            str(item.get("capability_id") or "")
            for item in capabilities
            if item.get("available") is True
        }
        registered = {str(item.get("capability_id") or "") for item in capabilities}
        gmail_available = any(item.startswith("gmail.") for item in available)
        outlook_available = any(item.startswith("outlook.") for item in available)
        outlook_registered = any(item.startswith("outlook.") for item in registered)

        def provider_phrase(provider: str, display_name: str) -> str | None:
            actions: list[str] = []
            if {f"{provider}.search", f"{provider}.read"} & available:
                actions.append(f"check and search {display_name}")
            if {f"{provider}.send", f"{provider}.reply"} & available:
                actions.append("send and reply safely")
            if {f"{provider}.trash", f"{provider}.archive"} & available:
                destination = (
                    "Gmail Bin or archive"
                    if provider == "gmail"
                    else ("Outlook Deleted Items or Archive")
                )
                actions.append(f"tidy mail into {destination}")
            if not actions:
                return None
            if len(actions) == 1:
                return actions[0]
            return f"{', '.join(actions[:-1])}, and {actions[-1]}"

        provider_phrases = [
            phrase
            for phrase in (
                provider_phrase("gmail", "Gmail") if gmail_available else None,
                provider_phrase("outlook", "Outlook") if outlook_available else None,
            )
            if phrase
        ]
        operational_phrases = list(provider_phrases)
        if {"gmail.changes", "outlook.changes"} & available:
            operational_phrases.append(
                "watch connected mailboxes for important messages and replies"
            )
        if operational_phrases:
            if len(operational_phrases) == 1:
                response = f"I can {operational_phrases[0]}."
            else:
                response = (
                    f"I can {'; '.join(operational_phrases[:-1])}; and {operational_phrases[-1]}."
                )
        else:
            response = "I don't currently have a healthy connected email capability to use."
        if not outlook_available and outlook_registered:
            response += " Outlook support is available once you connect your Microsoft account."
        return {"success": True, "response": response, "intent": "email_capabilities"}

    bulk_focus = (
        dialogue_state.focus.get("email_bulk_action")
        if isinstance(dialogue_state.focus, dict)
        else None
    )
    if command in {"do the rest", "carry on", "continue", "continue with the rest"}:
        if not isinstance(bulk_focus, Mapping) or not bulk_focus.get("bulk_action_id"):
            return {
                "success": True,
                "response": "Which email action would you like me to continue?",
                "intent": "email_bulk_no_context",
            }
        result = await email_policies.execute_bulk_action(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            bulk_action_id=str(bulk_focus["bulk_action_id"]),
        )
        if result.get("bulk_action_id"):
            await dialogue.record_email_bulk_focus(conversation_id, result)
        return {
            "success": bool(result.get("success")),
            "response": _bulk_execution_response(result),
            "intent": "email_bulk_resumed",
        }

    if isinstance(bulk_focus, Mapping) and (
        "thought you put more" in command
        or "thought you moved more" in command
        or command in {"why", "why did you stop"}
    ):
        succeeded = int(bulk_focus.get("succeeded_count") or 0)
        intended = int(bulk_focus.get("intended_count") or 0)
        halt = str(bulk_focus.get("halt_reason") or "").strip()
        if succeeded == intended and not halt:
            response = f"The verified receipts show all {succeeded} messages were changed."
        elif halt:
            response = (
                f"The verified receipts show {succeeded} of {intended} were changed. "
                f"I stopped because {halt[0].lower() + halt[1:]}."
            )
        else:
            response = (
                f"The verified receipts show {succeeded} of {intended} were changed, but they "
                "don't contain a verified reason for the stop."
            )
        return {"success": True, "response": response, "intent": "email_bulk_explanation"}

    compound_cleanup = classify_email_cleanup(text)
    if (
        compound_cleanup is not None
        and (
            compound_cleanup.provider_scope == "all"
            or len(compound_cleanup.clauses) > 1
            or any(item.type in {"unread_age", "all_inbox"} for item in compound_cleanup.clauses)
        )
        and not (
            isinstance(bulk_focus, Mapping)
            and any(phrase in command for phrase in ("do all emails", "do all messages"))
        )
    ):
        accounts = await connected_accounts()
        selected_accounts_for_scope = accounts_for_cleanup_scope(accounts, compound_cleanup)
        if not accounts:
            return {
                "success": False,
                "turn_handled": True,
                "action_outcome": "not_started",
                "response": "I don't have a connected healthy email account to clean up.",
                "intent": "email_compound_cleanup_provider_unavailable",
            }
        if compound_cleanup.provider_scope is None and len(accounts) > 1:
            return await begin_compound_cleanup_clarification(
                accounts,
                scope=compound_cleanup,
                authorization_text=str(text),
                action_request_id=request_id or str(uuid.uuid4()),
                prompt="Do you mean Gmail, Outlook, or both?",
            )
        if compound_cleanup.operation is None or not compound_cleanup.clauses:
            prompt = (
                "Should I archive everything, move everything to the recoverable deleted "
                "folders, or only remove promotional and social emails?"
                if not compound_cleanup.clauses
                else "Should I archive those messages or move them to the recoverable deleted folders?"
            )
            return await begin_compound_cleanup_clarification(
                accounts,
                scope=compound_cleanup,
                authorization_text=str(text),
                action_request_id=request_id or str(uuid.uuid4()),
                prompt=prompt,
            )
        return await snapshot_compound_and_confirm(
            selected_accounts_for_scope,
            scope=compound_cleanup,
            authorization_text=str(text),
            action_request_id=request_id or str(uuid.uuid4()),
        )

    bulk_scope = _bulk_email_scope(command)
    if (
        bulk_scope is None
        and isinstance(bulk_focus, Mapping)
        and any(phrase in command for phrase in ("do all emails", "do all messages"))
    ):
        bulk_scope = (str(bulk_focus.get("operation") or "trash"), "all_inbox")
    if bulk_scope is not None:
        accounts = await connected_accounts()
        requested_provider = _email_provider_from_command(command)
        if requested_provider:
            accounts = [item for item in accounts if item.get("provider") == requested_provider]
        elif isinstance(bulk_focus, Mapping) and bulk_focus.get("provider"):
            accounts = [
                item
                for item in accounts
                if item.get("provider") == bulk_focus.get("provider")
                and item.get("account_id") == bulk_focus.get("account_id")
            ]
        if not accounts:
            return {
                "success": False,
                "response": "That email account isn't connected and healthy right now.",
                "intent": "email_bulk_provider_unavailable",
            }
        if len(accounts) > 1:
            await dialogue.begin_goal(
                conversation_id,
                "email_bulk_account_selection",
                status="awaiting_slot",
                slots={
                    "principal_id": actor.user_key,
                    "conversation_id": conversation_id,
                    "accounts": accounts,
                    "operation": bulk_scope[0],
                    "filter_kind": bulk_scope[1],
                    "original_authorization_text": str(text),
                    "idempotency_key": request_id or str(uuid.uuid4()),
                },
                missing_slots=("account",),
                prompt="Do you mean Gmail, Outlook, or both?",
                ttl_seconds=600,
            )
            return {
                "success": True,
                "response": "Do you mean Gmail, Outlook, or both?",
                "intent": "email_bulk_needs_account",
            }
        return await snapshot_and_confirm(
            accounts,
            operation=bulk_scope[0],
            filter_kind=bulk_scope[1],
            authorization_text=str(text),
            action_request_id=request_id or str(uuid.uuid4()),
        )

    read_focus = _recent_email_read_focus(
        dialogue_state.focus.get("email_read_query")
        if isinstance(dialogue_state.focus, Mapping)
        else None
    )
    if read_focus and str(read_focus.get("principal_id") or "") != actor.user_key:
        read_focus = None
    read_intent = classify_email_read(
        text,
        focused_provider=str((read_focus or {}).get("provider") or "") or None,
        focused_kind=str((read_focus or {}).get("query_kind") or "") or None,
        focused_topic=str((read_focus or {}).get("topic_query") or "") or None,
    )
    context_followup = classify_context_followup(text)
    resume_topic_for_document = bool(
        read_intent is None
        and read_focus
        and str(read_focus.get("query_kind") or "") == "topic_search"
        and str(read_focus.get("topic_query") or "").strip()
        and context_followup is not None
        and (
            context_followup.kind in {"open", "document_question"}
            or context_followup.attribute == "value"
        )
    )
    if resume_topic_for_document:
        read_intent = EmailReadIntent(
            kind="topic_document_followup",
            provider=str((read_focus or {}).get("provider") or "") or None,
            topic_query=str((read_focus or {}).get("topic_query") or "").strip(),
        )
    if read_intent is not None and read_intent.kind in {"focused_sender", "previous"}:
        messages = [
            dict(item)
            for item in (read_focus or {}).get("messages") or ()
            if isinstance(item, Mapping)
        ]
        selected_index = int((read_focus or {}).get("selected_index") or 0)
        if not messages:
            return {
                "success": True,
                "response": "Which email do you mean?",
                "intent": "email_read_needs_context",
            }
        if read_intent.kind == "focused_sender":
            sender, _ = _mail_sender(messages[min(selected_index, len(messages) - 1)])
            return {
                "success": True,
                "response": f"It was from {sender}.",
                "intent": "email_focused_sender",
            }
        next_index = selected_index + 1
        if next_index >= len(messages):
            return {
                "success": True,
                "response": "I don't have the preceding email in this grounded result.",
                "intent": "email_previous_unavailable",
            }
        await dialogue.record_email_read_focus(
            conversation_id,
            {**dict(read_focus or {}), "selected_index": next_index, "messages": messages},
        )
        return {
            "success": True,
            "response": _latest_mail_response(
                str((read_focus or {}).get("provider") or ""), messages[next_index]
            ).replace("Your latest ", "The one before was an ", 1),
            "intent": "email_previous_message",
        }

    if read_intent is not None and read_intent.kind == "topic_sender_narrowing":
        provider = str((read_focus or {}).get("provider") or "")
        account_id = str((read_focus or {}).get("account_id") or "")
        topic_query = str((read_focus or {}).get("topic_query") or "").strip()
        messages = [
            dict(item)
            for item in (read_focus or {}).get("messages") or ()
            if isinstance(item, Mapping)
        ]
        person_query = str(read_intent.person or "").strip()
        if (
            provider not in {"google_gmail", "microsoft_outlook"}
            or not account_id
            or not topic_query
        ):
            return {
                "success": True,
                "response": "Which email search do you want to narrow by sender?",
                "intent": "email_topic_sender_needs_context",
            }
        candidates = grounded_sender_candidates(messages, person_query)
        context = {
            "provider": provider,
            "account_id": account_id,
            "topic_query": topic_query,
            "sender_query": person_query,
        }
        if len(candidates) == 1:
            candidate = candidates[0]
            prompt = f"Do you mean {candidate['display_name']}?"
            interaction = await pending_interactions.begin(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                kind=PendingInteractionKind.CLARIFICATION,
                goal=f"Find ‘{_safe_mail_text(topic_query, limit=120)}’ emails from a sender",
                prompt=prompt,
                unresolved_slot="sender_identity",
                handler_id="email_topic_sender_search",
                context={**context, "display_name": candidate["display_name"]},
                options=(candidate,),
                proposed_value=candidate["address"],
            )
        elif candidates:
            labels = " or ".join(str(item["label"]) for item in candidates[:5])
            prompt = f"Which sender do you mean — {labels}?"
            interaction = await pending_interactions.begin(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                kind=PendingInteractionKind.SELECTION,
                goal=f"Find ‘{_safe_mail_text(topic_query, limit=120)}’ emails from a sender",
                prompt=prompt,
                unresolved_slot="sender_identity",
                handler_id="email_topic_sender_search",
                context=context,
                options=candidates,
            )
        else:
            prompt = "Which exact sender email address do you mean?"
            interaction = await pending_interactions.begin(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                kind=PendingInteractionKind.MISSING_INFORMATION,
                goal=f"Find ‘{_safe_mail_text(topic_query, limit=120)}’ emails from a sender",
                prompt=prompt,
                unresolved_slot="sender_identity",
                handler_id="email_topic_sender_search",
                context=context,
            )
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "waiting_user",
            "response": str(interaction["prompt"]),
            "intent": "email_topic_sender_clarification",
            "task_id": str(interaction["task_id"]),
        }

    if read_intent is not None and read_intent.kind == "count":
        count_filter = read_intent.filter_kind or str((read_focus or {}).get("filter_kind") or "")
        if not count_filter:
            count_filter = "all_mail"
        accounts = await connected_accounts()
        selected_provider = read_intent.provider
        if selected_provider is None and read_focus and read_focus.get("provider"):
            selected_provider = str(read_focus["provider"])
        if selected_provider is None and count_filter == "bin":
            if "deleted items" in command:
                selected_provider = "microsoft_outlook"
            elif re.search(r"\b(?:the\s+)?bin\b", command):
                selected_provider = "google_gmail"
        if selected_provider:
            accounts = [item for item in accounts if item.get("provider") == selected_provider]
        if not accounts:
            return {
                "success": False,
                "response": "I don't have that email account connected and healthy right now.",
                "intent": "email_count_provider_unavailable",
            }
        counts = []
        for index, account in enumerate(accounts):
            count_result = await email_policies.mailbox_count(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                provider=str(account["provider"]),
                account_id=str(account["account_id"]),
                filter_kind=count_filter,
                request_id=f"{request_id or uuid.uuid4()}:{index}",
            )
            counts.append(count_result)
        if not all(item.get("success") for item in counts):
            failed_provider = next(
                (
                    "Outlook" if item.get("provider") == "microsoft_outlook" else "Gmail"
                    for item in counts
                    if not item.get("success")
                ),
                "that mailbox",
            )
            return {
                "success": False,
                "response": f"I couldn't verify the current {failed_provider} count just now.",
                "intent": "email_count_failed",
            }
        parts = []
        for item in counts:
            provider_name = "Gmail" if item["provider"] == "google_gmail" else "Outlook"
            qualifier = "at least " if not item.get("exact") else ""
            count = int(item["count"])
            noun = "email" if count == 1 else "emails"
            if count_filter == "bin":
                destination = (
                    "Gmail Bin" if item["provider"] == "google_gmail" else "Outlook Deleted Items"
                )
                parts.append(f"{qualifier}{count} {noun} in your {destination}")
            elif count_filter == "unread_inbox":
                parts.append(f"{qualifier}{count} unread {noun} in your {provider_name} Inbox")
            else:
                location = "Outlook Inbox" if item["provider"] == "microsoft_outlook" else "Gmail"
                parts.append(f"{qualifier}{count} {noun} in {location}")
            await dialogue.record_email_read_focus(
                conversation_id,
                {
                    "principal_id": actor.user_key,
                    "provider": item["provider"],
                    "account_id": item["account_id"],
                    "query_kind": "count",
                    "filter_kind": count_filter,
                    "messages": [],
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                },
            )
        return {
            "success": True,
            "response": "You've got " + " and ".join(parts) + ".",
            "intent": "email_mailbox_count",
        }

    if read_intent is not None and read_intent.kind in {
        "topic_search",
        "topic_document_followup",
    }:
        query = str(read_intent.topic_query or (read_focus or {}).get("topic_query") or "").strip()
        accounts = await known_accounts()
        if read_intent.provider:
            accounts = [item for item in accounts if item.get("provider") == read_intent.provider]
        if read_intent.kind == "topic_document_followup" and (read_focus or {}).get("account_id"):
            accounts = [
                item
                for item in accounts
                if item.get("account_id") == (read_focus or {}).get("account_id")
            ]
        healthy_accounts = [item for item in accounts if item.get("healthy") is not False]
        unavailable_accounts = [item for item in accounts if item.get("healthy") is False]
        if not healthy_accounts:
            provider_name = (
                "Outlook"
                if read_intent.provider == "microsoft_outlook"
                else "Gmail"
                if read_intent.provider == "google_gmail"
                else "your connected email providers"
            )
            return {
                "success": False,
                "turn_handled": True,
                "action_outcome": "not_started",
                "response": f"I can't search {provider_name} because it isn't healthy right now.",
                "intent": "email_topic_search_provider_unavailable",
            }

        provider_results: list[dict[str, Any]] = []
        for index, account in enumerate(healthy_accounts):
            result = await email_policies.search_mailbox(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                provider=str(account["provider"]),
                account_id=str(account["account_id"]),
                request_id=f"{request_id or uuid.uuid4()}:{index}",
                sender_address=None,
                literal_query=None,
                topic_query=query,
                filter_kind=None,
                limit=10,
            )
            provider_results.append(
                {
                    **dict(result),
                    "provider": str(account["provider"]),
                    "account_id": str(account["account_id"]),
                }
            )

        successful = [item for item in provider_results if item.get("success")]
        failed = [item for item in provider_results if not item.get("success")]
        if not successful:
            names = [
                "Outlook" if item["provider"] == "microsoft_outlook" else "Gmail" for item in failed
            ]
            return {
                "success": False,
                "turn_handled": True,
                "action_outcome": "failed",
                "response": f"I couldn't safely search {' and '.join(names)} just now.",
                "intent": "email_topic_search_failed",
            }

        topic_matches: list[dict[str, Any]] = []
        topic_no_matches: list[dict[str, Any]] = []
        document_source: tuple[str, str] | None = None
        for item in successful:
            provider = str(item["provider"])
            provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
            messages = [
                dict(message)
                for message in item.get("messages") or ()
                if isinstance(message, Mapping)
            ]
            for message in messages:
                message["provider"] = provider
                message["account_id"] = item["account_id"]
            if messages:
                if document_source is None:
                    document_source = (provider, str(messages[0].get("message_id") or ""))
                sender, _ = _mail_sender(messages[0])
                subject = _safe_mail_text(messages[0].get("subject"), limit=160) or "No subject"
                received = _mail_time(messages[0])
                display_date = received.split(" at ", 1)[0] if received else ""
                count = int(item.get("count") or len(messages))
                topic_matches.append(
                    {
                        "provider_name": provider_name,
                        "subject": subject,
                        "sender": sender,
                        "date": display_date,
                        "count": count,
                        "received_at": messages[0].get("received_at"),
                    }
                )
            else:
                topic_no_matches.append(
                    {
                        "provider_name": provider_name,
                        "bounded": item.get("search_strategy") == "bounded_metadata_fallback",
                        "checked": int(item.get("searched_metadata_count") or 0),
                    }
                )
            await dialogue.record_email_read_focus(
                conversation_id,
                {
                    "principal_id": actor.user_key,
                    "provider": provider,
                    "account_id": item["account_id"],
                    "query_kind": "topic_search",
                    "topic_query": query,
                    "semantic_match": item.get("search_strategy") == "bounded_metadata_fallback",
                    "messages": messages,
                    "selected_index": 0,
                    "observed_at": datetime.now(timezone.utc).isoformat(),
                },
            )

        unavailable_names = [
            "Outlook" if item.get("provider") == "microsoft_outlook" else "Gmail"
            for item in unavailable_accounts
        ]
        failed_names = [
            "Outlook" if item["provider"] == "microsoft_outlook" else "Gmail" for item in failed
        ]
        unavailable_or_failed = list(dict.fromkeys([*unavailable_names, *failed_names]))
        response = ResultIntelligence.mailbox_topic_search(
            topic=query,
            matches=topic_matches,
            no_matches=topic_no_matches,
            unavailable=unavailable_or_failed,
        )
        if read_intent.kind == "topic_document_followup":
            if document_source is None or not document_source[1]:
                return {
                    "success": True,
                    "turn_handled": True,
                    "action_outcome": "not_found",
                    "response": response,
                    "intent": "email_topic_document_not_found",
                }
            source_resolution = await working_context.resolve(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                query=ReferenceQuery(
                    object_types=("email_message",),
                    provider=document_source[0],
                    explicit_reference=document_source[1],
                ),
            )
            if (
                source_resolution.status is not ReferenceStatus.RESOLVED
                or not source_resolution.objects
            ):
                return {
                    "success": False,
                    "turn_handled": True,
                    "action_outcome": "failed",
                    "response": "I found the mailbox result, but couldn't preserve its grounded reference.",
                    "intent": "email_topic_document_grounding_failed",
                }
            return await _read_grounded_document(
                actor=actor,
                conversation_id=conversation_id,
                source=source_resolution.objects[0],
                question=text,
                request_id=request_id,
            )
        return {
            "success": True,
            "turn_handled": True,
            "action_outcome": "partial" if unavailable_or_failed else "completed",
            "response": response,
            "intent": "email_topic_search",
        }

    if read_intent is not None and read_intent.kind in {
        "latest",
        "sender_search",
        "literal_search",
        "list_filter",
    }:
        accounts = await connected_accounts()
        latest_sender_request = read_intent.kind == "sender_search" and any(
            marker in command
            for marker in ("latest", "newest", "most recent", "last email", "last message")
        )
        selected_provider = read_intent.provider
        if selected_provider:
            accounts = [item for item in accounts if item.get("provider") == selected_provider]
        elif read_focus and read_focus.get("provider"):
            accounts = [
                item
                for item in accounts
                if item.get("provider") == read_focus.get("provider")
                and item.get("account_id") == read_focus.get("account_id")
            ]
        if not accounts:
            provider_name = "Outlook" if selected_provider == "microsoft_outlook" else "Gmail"
            return {
                "success": False,
                "response": f"{provider_name} isn't connected and healthy right now.",
                "intent": "email_read_provider_unavailable",
            }
        if len(accounts) != 1:
            if read_intent.kind == "sender_search" and read_intent.person:
                return await begin_contact_clarification(
                    accounts,
                    provider=None,
                    account_id=None,
                    person_query=read_intent.person,
                    candidates=[],
                    latest_only=latest_sender_request,
                    prompt="Do you mean Gmail or Outlook?",
                    missing_slot="provider",
                )
            return {
                "success": True,
                "response": "Do you mean Gmail or Outlook?",
                "intent": "email_read_needs_account",
            }
        account = accounts[0]
        provider = str(account["provider"])
        person = read_intent.person
        sender_address: str | None = None
        contact: dict[str, Any] | None = None
        if read_intent.kind == "sender_search":
            if person is None and read_focus:
                previous_contact = read_focus.get("contact")
                if isinstance(previous_contact, Mapping):
                    contact = dict(previous_contact)
                    person = str(contact.get("display_name") or "").strip() or None
                    addresses = [
                        str(item).strip()
                        for item in contact.get("email_addresses") or ()
                        if str(item).strip()
                    ]
                    if len(set(addresses)) == 1:
                        sender_address = addresses[0]
            if person and sender_address is None:
                _, literal_address = parseaddr(person)
                if literal_address and "@" in literal_address:
                    sender_address = literal_address.casefold()
                    contact = {
                        "display_name": person,
                        "email_addresses": [sender_address],
                    }
                else:
                    resolution = await email_policies.resolve_email_contact(
                        principal_id=actor.user_key,
                        conversation_id=conversation_id,
                        query=person,
                        request_id=request_id or str(uuid.uuid4()),
                    )
                    if resolution.get("ambiguous"):
                        resolved_candidates = _trusted_contact_candidates(resolution)
                        prompt = _contact_clarification_prompt(person, resolved_candidates)
                        return await begin_contact_clarification(
                            accounts,
                            provider=provider,
                            account_id=str(account["account_id"]),
                            person_query=person,
                            candidates=resolved_candidates,
                            latest_only=latest_sender_request,
                            prompt=prompt,
                            missing_slot="contact_identity",
                        )
                    if not resolution.get("resolved"):
                        return await begin_contact_clarification(
                            accounts,
                            provider=provider,
                            account_id=str(account["account_id"]),
                            person_query=person,
                            candidates=_trusted_contact_candidates(resolution),
                            latest_only=latest_sender_request,
                            prompt=(
                                f"I couldn't uniquely match {person} to a trusted contact. "
                                "Which exact email address do you mean?"
                            ),
                            missing_slot="contact_identity",
                        )
                    contact_value = resolution.get("contact")
                    contact = dict(contact_value) if isinstance(contact_value, Mapping) else None
                    sender_address = str((resolution.get("addresses") or [""])[0])
                    person = str((contact or {}).get("display_name") or person)
            if not person or not sender_address:
                return {
                    "success": True,
                    "response": "Which person or exact sender address should I search for?",
                    "intent": "email_contact_needed",
                }
            return await execute_sender_read(
                account,
                person=person,
                address=sender_address,
                candidate=(
                    {
                        "contact_id": (contact or {}).get("resource_name"),
                        "display_name": person,
                        "address": sender_address,
                        "label": (contact or {}).get("selected_label"),
                    }
                    if contact
                    else None
                ),
                latest_only=latest_sender_request,
            )
        literal_query = (
            read_intent.literal_query
            if read_intent.kind == "literal_search"
            else str((read_focus or {}).get("literal_query") or "") or None
        )
        filter_kind = (
            str((read_focus or {}).get("filter_kind") or "") or None
            if read_intent.kind == "list_filter"
            else None
        )
        result = await email_policies.search_mailbox(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            provider=provider,
            account_id=str(account["account_id"]),
            request_id=request_id or str(uuid.uuid4()),
            sender_address=sender_address,
            literal_query=literal_query,
            filter_kind=filter_kind,
            limit=10,
        )
        if not result.get("success"):
            provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
            return {
                "success": False,
                "response": f"I couldn't read {provider_name} safely just now.",
                "intent": "email_read_failed",
            }
        messages = [
            dict(item) for item in result.get("messages") or () if isinstance(item, Mapping)
        ]
        for message in messages:
            message["provider"] = provider
            message["account_id"] = str(account["account_id"])
        focus_evidence = {
            **result,
            "principal_id": actor.user_key,
            "provider": provider,
            "account_id": str(account["account_id"]),
            "query_kind": read_intent.kind,
            "messages": messages,
            "contact": contact,
            "literal_query": literal_query,
            "filter_kind": filter_kind,
            "selected_index": 0,
            "observed_at": datetime.now(timezone.utc).isoformat(),
        }
        await dialogue.record_email_read_focus(conversation_id, focus_evidence)
        if read_intent.kind == "latest":
            response = (
                _latest_mail_response(provider, messages[0])
                if messages
                else f"There aren't any messages in your {'Outlook' if provider == 'microsoft_outlook' else 'Gmail'} Inbox."
            )
        elif read_intent.kind == "sender_search":
            response = _sender_search_response(
                provider,
                person or sender_address or "that sender",
                messages,
                exact=bool(result.get("exact")),
            )
        elif read_intent.kind == "list_filter":
            provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
            if not messages:
                response = f"There aren't any matching messages in your {provider_name} mailbox."
            else:
                message_labels: list[str] = []
                for item in messages[:5]:
                    sender, _ = _mail_sender(item)
                    subject = _safe_mail_text(item.get("subject"), limit=160) or "No subject"
                    message_labels.append(f"{sender} — ‘{subject}’")
                qualifier = "latest " if not result.get("exact") else ""
                response = (
                    f"Here are the {qualifier}{len(message_labels)} matching {provider_name} emails: "
                    + "; ".join(message_labels)
                    + "."
                )
        else:
            provider_name = "Outlook" if provider == "microsoft_outlook" else "Gmail"
            count = len(messages)
            response = (
                f"I found {'at least ' if not result.get('exact') else ''}{count} "
                f"{provider_name} message{'s' if count != 1 else ''} matching that exact text."
            )
        return {"success": True, "response": response, "intent": "email_mailbox_read"}

    cleanup_focus = (
        dialogue_state.focus.get("email_cleanup_history")
        if isinstance(dialogue_state.focus, dict)
        else None
    )
    if (
        "outlook" in command
        and any(term in command for term in ("deleted", "deleted items", "where", "why"))
        and cleanup_focus
    ):
        items = [
            dict(item) for item in cleanup_focus.get("items") or () if isinstance(item, Mapping)
        ]
        providers = {str(item.get("provider") or "") for item in items}
        if providers == {"google_gmail"}:
            return {
                "success": True,
                "response": (
                    "Those were cleaned up from Gmail, so they're in your Gmail Bin rather "
                    "than Outlook's Deleted Items. I can't force the Outlook app to sync."
                ),
                "intent": "email_cleanup_provider_explanation",
            }
        if providers == {"microsoft_outlook"}:
            return {
                "success": True,
                "response": "Those were cleaned up from Outlook, so they belong in Deleted Items.",
                "intent": "email_cleanup_provider_explanation",
            }
        return {
            "success": True,
            "response": "Which cleanup emails do you mean — Gmail or Outlook?",
            "intent": "email_cleanup_provider_needs_context",
        }
    if _repeat_cleanup_request(command):
        if status is None:
            return {
                "success": True,
                "response": "Which email account and cleanup rule would you like me to use?",
                "intent": "email_cleanup_repeat_needs_context",
            }
        accounts = [
            dict(item)
            for item in status.get("accounts") or ()
            if isinstance(item, Mapping)
            and item.get("provider") in {"google_gmail", "microsoft_outlook"}
            and str(item.get("account_id") or "").strip()
        ]
        explicit_provider = _email_provider_from_command(command)
        if explicit_provider:
            accounts = [item for item in accounts if item.get("provider") == explicit_provider]
        if len(accounts) > 1:
            await dialogue.begin_goal(
                conversation_id,
                "email_cleanup_repeat_account_selection",
                status="awaiting_slot",
                slots={
                    "principal_id": actor.user_key,
                    "conversation_id": conversation_id,
                    "accounts": accounts,
                    "cleanup_mode": str(status.get("cleanup_mode") or "trash"),
                    "cleanup_age_days": int(status.get("cleanup_age_days") or 30),
                    "original_authorization_text": str(text),
                    "idempotency_key": request_id or str(uuid.uuid4()),
                },
                missing_slots=("account",),
                prompt="Do you mean your Gmail account or your Outlook account?",
                ttl_seconds=600,
            )
            return {
                "success": True,
                "response": "Do you mean your Gmail account or your Outlook account?",
                "intent": "email_cleanup_repeat_needs_account",
            }
        selected = accounts[0] if len(accounts) == 1 else {}
        provider = str(selected.get("provider") or status.get("provider") or "google_gmail")
        account_id = str(status.get("account_id") or "").strip()
        if selected:
            account_id = str(selected.get("account_id") or "").strip()
        if not account_id:
            return {
                "success": True,
                "response": "Which connected email account should I clean up?",
                "intent": "email_cleanup_repeat_needs_account",
            }
        age_days = int(status.get("cleanup_age_days") or 30)
        mode = str(status.get("cleanup_mode") or "trash")
        return await snapshot_repeat_cleanup(
            {"provider": provider, "account_id": account_id},
            cleanup_mode=mode,
            cleanup_age_days=age_days,
            authorization_text=str(text),
            action_request_id=request_id or str(uuid.uuid4()),
        )
    cleanup_focus = (
        dict(cleanup_focus)
        if isinstance(cleanup_focus, Mapping) and _cleanup_focus_is_recent(cleanup_focus)
        else None
    )
    status_phrases = (
        "is my email assistant running",
        "email assistant status",
        "what email alerts are enabled",
        "is inbox cleanup on",
        "when did you last check gmail",
    )
    if any(phrase in command for phrase in status_phrases):
        if ("raw" in command or "technical" in command) and status is not None:
            response = json.dumps(status, ensure_ascii=False, sort_keys=True)
        elif status is None:
            response = "Your email assistant isn't enabled yet."
        elif status.get("provider_error"):
            response = (
                "Your email assistant is paused by a Gmail problem. Google may need reconnecting."
            )
        else:
            enabled: list[str] = []
            if status["important_email_alerts"]:
                enabled.append("important-email alerts")
            if status["reply_alerts"]:
                enabled.append("reply alerts")
            if status["inbox_cleanup"]:
                enabled.append(
                    "inbox cleanup in preview mode"
                    if status["cleanup_dry_run"]
                    else "inbox cleanup"
                )
            response = (
                "Your email assistant is running with " + ", ".join(enabled) + "."
                if enabled
                else "Your email assistant is paused."
            )
            if "last check" in command and status.get("last_gmail_check"):
                response = f"I last checked Gmail at {status['last_gmail_check']}."
        return {"success": True, "response": response, "intent": "email_assistant_status"}

    if "what are you watching" in command or "which emails are you waiting" in command:
        watches = await email_policies.list_reply_watches(principal_id=actor.user_key)
        active = [item for item in watches if item["status"] == "active"]
        names = [
            str(item.get("display_name") or item.get("recipient") or "that email")
            for item in active
        ]
        response = (
            "I'm waiting for replies from " + ", ".join(dict.fromkeys(names)) + "."
            if names
            else "I'm not waiting for any email replies at the moment."
        )
        return {"success": True, "response": response, "intent": "email_assistant_watches"}

    if "stop watching that email" in command:
        state = await dialogue.get(conversation_id)
        focused = state.focus.get("gmail_reply") if isinstance(state.focus, dict) else None
        thread_id = str(focused.get("thread_id") or "") if isinstance(focused, dict) else ""
        stopped = bool(
            thread_id
            and await email_policies.set_reply_watch_status(
                principal_id=actor.user_key,
                thread_id=thread_id,
                status="cancelled",
            )
        )
        return {
            "success": True,
            "response": (
                "Okay, I’ve stopped watching that email."
                if stopped
                else "I don't have a specific email in focus to stop watching."
            ),
            "intent": "email_assistant_stop_watch",
        }

    if "don't clean up that email" in command or "do not clean up that email" in command:
        state = await dialogue.get(conversation_id)
        focused = state.focus.get("gmail_reply") if isinstance(state.focus, dict) else None
        message_id = (
            str(focused.get("latest_reply_message_id") or "") if isinstance(focused, dict) else ""
        )
        thread_id = str(focused.get("thread_id") or "") if isinstance(focused, dict) else ""
        protected = await email_policies.protect_message(
            principal_id=actor.user_key,
            message_id=message_id,
            thread_id=thread_id or None,
        )
        return {
            "success": True,
            "response": (
                "Okay, I won't include that email in automatic cleanup."
                if protected
                else "Which email would you like me to protect from cleanup?"
            ),
            "intent": "email_cleanup_protect",
        }

    if command in {
        "are they in trash now",
        "are those in trash now",
        "are those emails in trash now",
        "are the emails in trash now",
        "are they in the bin now",
        "are those in the bin now",
        "are they in deleted items now",
    }:
        message_ids = list((cleanup_focus or {}).get("message_ids") or ())
        if not message_ids:
            return {
                "success": True,
                "response": "Which cleanup emails would you like me to check?",
                "intent": "email_cleanup_state_needs_context",
            }
        verified = await email_policies.verify_cleanup_items_state(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            message_ids=message_ids,
            expected_operation="trash",
        )
        checked = int(verified.get("checked") or 0)
        matching = int(verified.get("matching") or 0)
        unavailable = int(verified.get("unavailable") or 0)
        focused_provider = str((cleanup_focus or {}).get("provider") or "")
        if not focused_provider:
            focused_providers = {
                str(item.get("provider") or "")
                for item in (cleanup_focus or {}).get("items") or ()
                if isinstance(item, Mapping) and item.get("provider")
            }
            if len(focused_providers) == 1:
                focused_provider = next(iter(focused_providers))
        destination = (
            "Outlook Deleted Items"
            if focused_provider == "microsoft_outlook"
            else "Gmail Bin"
            if focused_provider == "google_gmail"
            else "the deleted folder"
        )
        if not checked or unavailable == checked:
            response = f"I can't verify whether those emails are still in {destination} right now."
        elif matching == checked and not unavailable:
            response = (
                f"Yes — that email is currently in {destination}."
                if checked == 1
                else f"Yes — all {checked} are currently in {destination}."
            )
        elif not matching and not unavailable:
            response = (
                f"No — that email isn't currently in {destination}."
                if checked == 1
                else f"No — none of those emails is currently in {destination}."
            )
        else:
            response = (
                f"I confirmed {matching} of the {checked} checked emails are currently in "
                f"{destination}, "
                "but I couldn't verify all of them."
            )
        return {
            "success": True,
            "response": response,
            "intent": "email_cleanup_state_verified",
        }

    if _explicit_cleanup_notification_request(command):
        focused_items = [
            dict(item)
            for item in (cleanup_focus or {}).get("items") or ()
            if isinstance(item, Mapping)
        ]
        if not focused_items:
            return {
                "success": True,
                "response": "Which cleanup list would you like me to send?",
                "intent": "email_cleanup_notification_needs_context",
            }
        page = {
            "items": focused_items,
            "offset": int((cleanup_focus or {}).get("offset") or 0),
            "operation": (cleanup_focus or {}).get("operation"),
            "has_more": False,
        }
        notification = await email_policies.send_cleanup_history_notification(
            principal_id=actor.user_key,
            text=_cleanup_history_list_text(page),
        )
        accepted = bool(notification.get("success") or notification.get("command_accepted"))
        return {
            "success": accepted,
            "response": (
                "Done — I sent that cleanup list to your phone."
                if accepted
                else "I couldn't send that list to your phone right now."
            ),
            "intent": "email_cleanup_notification",
        }

    if "what would you delete" in command or "show me what would be deleted" in command:
        preview_arguments: dict[str, Any] = {
            "principal_id": actor.user_key,
            "conversation_id": conversation_id,
        }
        selected_provider = _email_provider_from_command(command)
        if selected_provider:
            preview_arguments["provider"] = selected_provider
        preview = await email_policies.preview_cleanup(
            **preview_arguments,
        )
        preview_count = int(preview.get("dry_run_candidates") or 0)
        quantified = (
            f"at least {preview_count}" if preview.get("coverage_partial") else str(preview_count)
        )
        response = (
            f"I found {quantified} old low-value email{'s' if preview_count != 1 else ''} I'd move to "
            f"{'Outlook Deleted Items' if selected_provider == 'microsoft_outlook' else 'your Gmail Bin'}. "
            "I wouldn't touch unread, personal, starred or important mail."
            if preview_count
            else "I couldn't find any old low-value email I'd safely clean up right now."
        )
        return {"success": True, "response": response, "intent": "email_cleanup_preview"}

    if "what did you clean up" in command:
        today_since = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        history = await email_policies.cleanup_history_items(
            principal_id=actor.user_key,
            since=today_since,
            limit=10,
        )
        totals = history["totals"]
        trashed = int(totals["trashed"])
        archived = int(totals["archived"])
        providers = {
            str(item.get("provider") or "google_gmail")
            for item in history.get("items") or ()
            if isinstance(item, Mapping)
        }
        trash_destination = (
            "Outlook Deleted Items"
            if providers == {"microsoft_outlook"}
            else "your Gmail Bin"
            if providers == {"google_gmail"}
            else "the relevant mail bins"
        )
        if trashed and archived:
            response = (
                f"Today I moved {trashed} email{'s' if trashed != 1 else ''} to {trash_destination} "
                f"and archived {archived}."
            )
        elif trashed:
            response = (
                f"Today I moved {trashed} email{'s' if trashed != 1 else ''} "
                f"to {trash_destination}."
            )
        elif archived:
            response = f"Today I archived {archived} email{'s' if archived != 1 else ''}."
        else:
            response = "I haven't changed any emails today."
        await dialogue.record_email_cleanup_history_focus(
            conversation_id,
            {
                **history,
                "message_ids": [item["message_id"] for item in history["items"]],
                "since": today_since.isoformat(),
                "observed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return {"success": True, "response": response, "intent": "email_cleanup_history"}

    if command == "show me the rest" or _email_cleanup_history_detail_request(command):
        continuing = command == "show me the rest"
        if continuing and not cleanup_focus:
            return {
                "success": True,
                "response": "Which cleanup list would you like me to continue?",
                "intent": "email_cleanup_history_needs_context",
            }
        why = "why did you delete those" in command
        if continuing or why:
            since_text = str((cleanup_focus or {}).get("since") or "")
            try:
                since = datetime.fromisoformat(since_text.replace("Z", "+00:00"))
            except ValueError:
                since = None
            operation = str((cleanup_focus or {}).get("operation") or "") or None
            if operation == "all":  # Compatibility with focus written by an earlier build.
                operation = None
            offset = int((cleanup_focus or {}).get("next_offset" if continuing else "offset") or 0)
        else:
            since = (
                None
                if "last cleanup" in command
                else datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
            )
            operation = _email_cleanup_history_operation(command)
            selected_provider = _email_provider_from_command(command)
            offset = 0
        if continuing or why:
            selected_provider = str((cleanup_focus or {}).get("provider") or "") or None
        history_arguments: dict[str, Any] = {
            "principal_id": actor.user_key,
            "since": since,
            "operation": operation,
            "offset": offset,
            "limit": 10,
            "latest_run": (
                bool((cleanup_focus or {}).get("latest_run"))
                if continuing or why
                else "last cleanup" in command
            ),
        }
        if selected_provider:
            history_arguments["provider"] = selected_provider
        page = await email_policies.cleanup_history_items(
            **history_arguments,
        )
        response = _cleanup_history_list_text(page, why=why)
        await dialogue.record_email_cleanup_history_focus(
            conversation_id,
            {
                **page,
                "message_ids": [item["message_id"] for item in page["items"]],
                "since": since.isoformat() if since is not None else None,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        return {
            "success": True,
            "response": response,
            "intent": "email_cleanup_history_details",
        }

    if command in _EMAIL_HISTORY_AFFIRMATIVES | _EMAIL_HISTORY_CANCELLATIONS and cleanup_focus:
        return {
            "success": True,
            "response": (
                "There isn't a cleanup action waiting for confirmation. "
                "What would you like me to do?"
            ),
            "intent": "email_cleanup_no_pending_action",
        }

    if (
        "never delete emails from" in command
        or "don't clean up emails from" in command
        or "do not clean up emails from" in command
    ):
        addresses = sorted(external_agent._literal_user_emails(text))
        if len(addresses) != 1:
            return {
                "success": True,
                "response": "Which exact email address or domain should I protect?",
                "intent": "email_cleanup_protect_sender",
            }
        existing = list((status or {}).get("protected_senders") or ())
        protected_values = list(dict.fromkeys([*existing, addresses[0]]))
        await email_policies.configure_assistant(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            protected_senders=protected_values,
        )
        return {
            "success": True,
            "response": "Okay, I won't include emails from that address in automatic cleanup.",
            "intent": "email_cleanup_protect_sender",
        }

    if _explicit_cleanup_restore_request(command):
        if "cleanup batch" in command:
            restored_batch = await email_policies.restore_last_cleanup_batch(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                request_id=request_id or str(uuid.uuid4()),
            )
            restored_count = int(restored_batch.get("restored") or 0)
            failed_count = int(restored_batch.get("failed") or 0)
            if restored_batch.get("reason") == "not_found":
                response = "I couldn't find a verified recoverable cleanup batch to restore."
            elif failed_count:
                response = (
                    f"I restored {restored_count:,} messages from the last cleanup batch, "
                    f"but {failed_count:,} could not be verified."
                )
            else:
                response = (
                    f"Done — I restored {restored_count:,} messages from the last cleanup batch."
                )
            return {
                "success": bool(restored_batch.get("success")),
                "response": response,
                "intent": "email_cleanup_restore_batch",
            }
        history = await email_policies.cleanup_history_items(
            principal_id=actor.user_key,
            operation="trash",
            limit=25,
        )
        await dialogue.record_email_cleanup_history_focus(
            conversation_id,
            {
                **history,
                "message_ids": [item["message_id"] for item in history["items"]],
                "since": None,
                "observed_at": datetime.now(timezone.utc).isoformat(),
            },
        )
        candidates = [
            dict(item)
            for item in history.get("items") or ()
            if isinstance(item, Mapping) and not item.get("restored")
        ]
        if "last" in command or command.startswith("undo"):
            candidates = candidates[:1]
        elif command in {"put that one back", "restore that email"}:
            focused_ids = set((cleanup_focus or {}).get("message_ids") or ())
            candidates = [item for item in candidates if item.get("message_id") in focused_ids]
        else:
            ignored = {
                "restore",
                "the",
                "email",
                "message",
                "you",
                "deleted",
                "trashed",
                "put",
                "that",
                "one",
                "back",
            }
            terms = [
                cleaned
                for token in re.findall(r"[\w@.-]+", command)
                if (cleaned := token.strip(".,!?;:"))
                and len(cleaned) >= 3
                and cleaned not in ignored
            ]
            if terms:
                candidates = [
                    item
                    for item in candidates
                    if all(
                        term
                        in " ".join(
                            str(item.get(key) or "")
                            for key in ("sender_display_name", "sender_address", "subject")
                        ).casefold()
                        for term in terms
                    )
                ]
        if not candidates:
            return {
                "success": True,
                "response": "I couldn't match that to a verified email from your cleanup history.",
                "intent": "email_cleanup_restore_not_found",
            }
        if len(candidates) > 1:
            choices = candidates[:10]
            await dialogue.begin_goal(
                conversation_id,
                "email_cleanup_restore_selection",
                slots={
                    "principal_id": actor.user_key,
                    "conversation_id": conversation_id,
                    "original_authorization_text": str(text),
                    "candidates": choices,
                },
                missing_slots=("selection",),
                prompt="Which email should I restore?",
                ttl_seconds=600,
            )
            rendered = "\n".join(
                f"{index}. {_cleanup_history_item_label(item)}"
                for index, item in enumerate(choices, start=1)
            )
            return {
                "success": True,
                "response": "Which one should I restore?\n" + rendered,
                "intent": "email_cleanup_restore_awaiting_selection",
            }
        selected = candidates[0]
        restored = await email_policies.restore_cleanup_item(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            message_id=str(selected["message_id"]),
            request_id=request_id or str(uuid.uuid4()),
        )
        if restored.get("restored"):
            response = f"Done — I restored {_cleanup_history_item_label(selected)}."
        elif restored.get("reason") in {"already_restored", "not_in_trash"}:
            destination = _email_destination(str(selected.get("provider") or ""), "trash")
            response = f"That email isn't currently in {destination}, so I haven't changed it."
        else:
            response = "I couldn't verify that email was restored, so I haven't claimed it was."
        return {
            "success": bool(restored.get("success")),
            "response": response,
            "intent": "email_cleanup_restore",
        }

    cleanup_age = re.search(r"\b(\d{1,4})\s+days?\b", command)
    if _email_cleanup_policy_request(text):
        mode = "archive" if "archive" in command else "trash"
        age_days = (
            int(cleanup_age.group(1))
            if cleanup_age is not None
            else int((status or {}).get("cleanup_age_days") or 30)
        )
        try:
            preview = await email_policies.preview_cleanup(
                principal_id=actor.user_key,
                conversation_id=conversation_id,
                cleanup_mode=mode,
                cleanup_age_days=age_days,
            )
            await dialogue.begin_goal(
                conversation_id,
                "email_cleanup_confirmation",
                status="awaiting_confirmation",
                slots={
                    "original_authorization_text": str(text),
                    "cleanup_mode": mode,
                    "cleanup_age_days": age_days,
                },
                prompt="Would you like me to enable that safe cleanup policy?",
                ttl_seconds=600,
            )
        except ValueError as exc:
            return {
                "success": False,
                "response": str(exc),
                "intent": "email_cleanup_settings",
            }
        preview_count = int(preview.get("dry_run_candidates") or 0)
        quantified = (
            f"at least {preview_count}" if preview.get("coverage_partial") else str(preview_count)
        )
        selected_provider = _email_provider_from_command(command)
        action = (
            "archive"
            if mode == "archive"
            else f"move to {_email_destination(selected_provider or '', 'trash')}"
        )
        return {
            "success": True,
            "response": (
                f"I found {quantified} old low-value email{'s' if preview_count != 1 else ''} that fit. "
                f"Would you like me to {action} only matching read promotional or newsletter mail "
                f"once it’s {age_days} days old? I’ll keep anything uncertain."
            ),
            "intent": "email_cleanup_awaiting_confirmation",
        }

    setting: dict[str, bool] = {}
    if "pause email alerts" in command:
        setting = {"important_email_alerts": False, "reply_alerts": False}
    elif "resume email alerts" in command:
        setting = {"important_email_alerts": True, "reply_alerts": True}
    elif "pause inbox cleanup" in command:
        setting = {"inbox_cleanup": False}
    elif "resume inbox cleanup" in command:
        setting = {"inbox_cleanup": True}
    elif "keep my inbox clean" in command:
        setting = {"inbox_cleanup": True, "cleanup_dry_run": True}
    if setting:
        configured = await email_policies.configure_assistant(
            principal_id=actor.user_key,
            conversation_id=conversation_id,
            important_email_alerts=setting.get("important_email_alerts"),
            reply_alerts=setting.get("reply_alerts"),
            inbox_cleanup=setting.get("inbox_cleanup"),
            cleanup_dry_run=setting.get("cleanup_dry_run"),
        )
        if "email alerts" in command:
            response = (
                "Email alerts are paused." if "pause" in command else "Email alerts are back on."
            )
        elif configured["inbox_cleanup"] and configured["cleanup_dry_run"]:
            response = "Inbox cleanup is on in preview mode, so I won't change any mail yet."
        else:
            response = (
                "Inbox cleanup is paused." if "pause" in command else "Inbox cleanup is back on."
            )
        return {"success": True, "response": response, "intent": "email_assistant_settings"}
    return None


def _email_cleanup_policy_request(text: str) -> bool:
    """Recognise explicit broad cleanup requests, never message-level actions."""

    command = " ".join(str(text or "").casefold().replace("’", "'").split())
    if not command or any(
        phrase in command
        for phrase in (
            "what would you delete",
            "show me what would be deleted",
            "delete this email",
            "delete that email",
            "move this email to trash",
            "move that email to trash",
        )
    ):
        return False
    broad_target = any(
        phrase in command
        for phrase in (
            "clean my inbox",
            "clean up my inbox",
            "clean up promotional emails",
            "clean up promotion emails",
            "get rid of newsletters",
            "old newsletters",
            "old promotional emails",
            "old promotion emails",
        )
    ) or bool(
        re.search(
            r"\b(?:email|emails|gmail|inbox)\b.{0,80}"
            r"\b(?:older than|after)\b.{0,20}\b\d{1,4}\s+days?\b",
            command,
        )
    )
    return broad_target and any(
        verb in command for verb in ("clean", "delete", "trash", "archive", "get rid")
    )


async def _try_handle_explicit_memory(
    text: str,
    *,
    actor: UserContext,
    conversation_id: str,
) -> dict[str, object] | None:
    """Reliably handle explicit personal memory through the existing store."""
    state = await dialogue.get(conversation_id)
    focused = state.focus.get("memory") if isinstance(state.focus, dict) else None
    focused_id = focused.get("id") if isinstance(focused, dict) else None
    result = await memory.handle_explicit_command(
        text,
        owner_key=actor.user_key,
        focused_memory_id=focused_id if isinstance(focused_id, int) else None,
    )
    if result is None:
        return None
    focus_memory = result.pop("focus_memory", None)
    if isinstance(focus_memory, dict) and isinstance(focus_memory.get("id"), int):
        state.focus["memory"] = {
            "id": focus_memory["id"],
            "subject": focus_memory.get("subject"),
        }
        await dialogue.save(state, "memory_focused", state.focus["memory"])
    return result


# EVENT LOOP STALL DIAGNOSTICS
_EVENT_LOOP_HEARTBEAT_AT = 0.0
_EVENT_LOOP_THREAD_ID: int | None = None
_EVENT_LOOP_MONITOR_STARTED = False


def _event_loop_stack_monitor() -> None:
    """Capture the event-loop stack once per >=300 ms stall."""
    in_stall = False

    while True:
        time.sleep(0.050)

        heartbeat = _EVENT_LOOP_HEARTBEAT_AT
        thread_id = _EVENT_LOOP_THREAD_ID

        if heartbeat <= 0.0 or thread_id is None:
            continue

        stale_ms = (time.monotonic() - heartbeat) * 1000.0

        if stale_ms < 300.0:
            in_stall = False
            continue

        if in_stall:
            continue

        in_stall = True

        frame = sys._current_frames().get(thread_id)

        if frame is None:
            continue

        stack = "".join(traceback.format_stack(frame))

        timestamp = datetime.now(timezone.utc).isoformat()

        message = (
            "\n========== EVENT LOOP STALL STACK =========="
            f"\ntime={timestamp}"
            f"\nstale_ms={stale_ms:.1f}"
            f"\nthread_id={thread_id}"
            "\n" + stack + "========== EVENT LOOP STALL STACK END ==========\n"
        )

        try:
            os.write(
                2,
                message.encode(
                    "utf-8",
                    errors="replace",
                ),
            )
        except Exception:
            pass


def _start_event_loop_stack_monitor() -> None:
    global _EVENT_LOOP_MONITOR_STARTED

    if _EVENT_LOOP_MONITOR_STARTED:
        return

    _EVENT_LOOP_MONITOR_STARTED = True

    threading.Thread(
        target=_event_loop_stack_monitor,
        name="jarvis-event-loop-stack-monitor",
        daemon=True,
    ).start()


async def _event_loop_watchdog() -> None:
    global _EVENT_LOOP_HEARTBEAT_AT
    global _EVENT_LOOP_THREAD_ID

    _EVENT_LOOP_THREAD_ID = threading.get_ident()
    _EVENT_LOOP_HEARTBEAT_AT = time.monotonic()

    logger.info("Event-loop stall monitor armed threshold_ms=300")

    while True:
        await asyncio.sleep(0.050)
        _EVENT_LOOP_HEARTBEAT_AT = time.monotonic()


@asynccontextmanager
async def lifespan(_: FastAPI):
    _start_event_loop_stack_monitor()

    asyncio.create_task(
        _event_loop_watchdog(),
        name="jarvis_event_loop_watchdog",
    )

    logger.info("%s starting", settings.jarvis_name)

    try:
        external_status = await external_agent.initialize()
        _external_agent_state.update(
            initialized=True,
            error=None,
            startup=external_status,
        )
        logger.info(
            "External agent platform initialized providers=%s available=%s",
            external_status["connectors"].get("provider_count"),
            external_status["connectors"].get("available_provider_count"),
        )
    except Exception as exc:
        _external_agent_state.update(
            initialized=False,
            error=type(exc).__name__,
        )
        logger.exception("External agent platform initialization failed")

    executive_recovery = await ai.recover_executive_tasks()
    logger.info(
        "Executive task recovery recovered=%s failed_closed=%s",
        executive_recovery["recovered"],
        executive_recovery["failed_closed"],
    )
    executive_probe = await ai.probe_executive_model()
    logger.info(
        "Executive model probe supported=%s model=%s latency_ms=%s error_category=%s",
        executive_probe.get("supported"),
        executive_probe.get("model"),
        executive_probe.get("latency_ms"),
        executive_probe.get("error_category"),
    )

    status = await connection_test_with_timeout(home_assistant)

    if status.connected:
        logger.info("Home Assistant connection successful")

        try:
            await registry.refresh()
        except Exception:
            logger.exception("Initial registry refresh failed")

        admin_status = await admin.check_access()
        if admin_status.get("admin_access"):
            logger.info("Jarvis Admin Mode ready")
        elif admin_status.get("enabled"):
            logger.warning("Jarvis Admin Mode unavailable: %s", admin_status.get("message"))
        else:
            logger.info("Jarvis Admin Mode disabled")

        try:
            await awareness.start()
            occupancy_engine.reconcile(await tools.home_intelligence.snapshot())
            await occupancy_engine.start()

            proactive_engine.set_state_provider(awareness.grounded_state_snapshot)
            vision_engine.set_state_provider(awareness.state_snapshot)

            logger.info(
                "Shared Home Assistant state cache wired to Proactive and Vision Intelligence"
            )
        except Exception:
            logger.exception("House Awareness failed to start")
    else:
        logger.error(
            "Home Assistant connection failed: %s",
            status.message,
        )

    try:
        await followups.start()
        await email_policies.start()
        await task_centre.start()
        await proactive_engine.start()
        await vision_engine.start()
        yield
    finally:
        await tesco_orders.orders.shutdown()
        await task_centre.stop()
        await email_policies.stop()
        await followups.stop()
        await vision_engine.stop()
        await proactive_engine.stop()
        await occupancy_engine.stop()
        await awareness.stop()
        await external_agent.aclose()
        logger.info("%s stopping", settings.jarvis_name)


app = FastAPI(
    title=settings.jarvis_name,
    version=CORE_APPLICATION_VERSION,
    lifespan=lifespan,
)


def _liveness_payload() -> dict[str, str]:
    return {
        "status": "healthy",
        "service": settings.jarvis_name,
        "version": CORE_APPLICATION_VERSION,
        "release": JARVIS_RELEASE,
        "source_commit": os.getenv("JARVIS_SOURCE_SHA", "development"),
        "time": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/health")
async def health() -> dict[str, str]:
    return _liveness_payload()


@app.get("/health/live")
async def health_live() -> dict[str, str]:
    return _liveness_payload()


@app.get("/health/ready")
async def health_ready() -> JSONResponse:
    ha_status = await connection_test_with_timeout(home_assistant)
    realtime = realtime_voice.status()
    config = configuration_report(settings, realtime)
    external_health = await external_agent.health_snapshot()
    followup_health = await followups.health_snapshot()
    email_policy_health = await email_policies.health_snapshot()
    conversation_health = await conversations.health_snapshot()
    executive_health = await ai.executive_status()
    task_centre_health = await task_centre.health()
    external_database = external_health.get("database") or {}
    database_healthy = (
        bool(external_database.get("healthy"))
        and bool(followup_health.get("database_healthy"))
        and bool(email_policy_health.get("database_healthy"))
        and bool(conversation_health.get("healthy"))
        and bool((executive_health.get("database") or {}).get("healthy"))
        and bool(task_centre_health.get("database_healthy"))
    )
    ready = bool(
        ha_status.connected
        and config["valid"]
        and _external_agent_state.get("initialized")
        and external_health.get("healthy")
        and followup_health.get("healthy")
        and email_policy_health.get("healthy")
        and task_centre_health.get("healthy")
        and database_healthy
    )
    payload = {
        **_liveness_payload(),
        "status": "ready" if ready else "degraded",
        "ready": ready,
        "home_assistant": {
            "connected": ha_status.connected,
            "message": ha_status.message,
        },
        "configuration": config,
        "external_agent": {
            "initialized": bool(_external_agent_state.get("initialized")),
            "error": _external_agent_state.get("error"),
            "healthy": external_health.get("healthy"),
            "configured_provider_count": external_health.get("configured_provider_count"),
            "available_provider_count": external_health.get("available_provider_count"),
        },
        "followup_worker": followup_health,
        "email_policy_worker": email_policy_health,
        "database": {
            "healthy": database_healthy,
            "external_agent": external_database,
            "followups": followup_health.get("database"),
            "email_policies": email_policy_health.get("database"),
            "conversations": conversation_health,
            "executive": executive_health.get("database"),
            "task_centre": task_centre_health,
        },
        "realtime_voice": {
            "enabled": realtime.get("enabled"),
            "configured": realtime.get("configured"),
            "active_sessions": realtime.get("active_sessions"),
            "last_error": realtime.get("last_error"),
        },
        "executive_agent": executive_health,
        "task_centre": task_centre_health,
    }
    return JSONResponse(payload, status_code=200 if ready else 503)


@app.get("/api/system/status")
async def system_status() -> dict[str, object]:
    ha_status = await connection_test_with_timeout(home_assistant)
    realtime = realtime_voice.status()
    try:
        registry_status: dict[str, object] = await registry.summary()
    except Exception:
        logger.exception("Registry status failed")
        runtime_metrics.record_error("registry", "registry status unavailable")
        registry_status = {"error": "registry status unavailable"}
    runtime = runtime_metrics.snapshot()
    executive_status = await ai.executive_status()
    try:
        external_status: dict[str, object] = await external_agent.health_snapshot()
    except Exception:
        logger.exception("External agent status failed")
        runtime_metrics.record_error("external_agent", "external agent status unavailable")
        external_status = {
            "healthy": False,
            "error": "external agent status unavailable",
        }
    try:
        followup_status: dict[str, object] = await followups.health_snapshot()
    except Exception:
        logger.exception("Follow-up status failed")
        runtime_metrics.record_error("followups", "follow-up status unavailable")
        followup_status = {
            "healthy": False,
            "database_healthy": False,
            "error": "follow-up status unavailable",
        }
    try:
        email_policy_status: dict[str, object] = await email_policies.health_snapshot()
    except Exception:
        logger.exception("Email policy status failed")
        runtime_metrics.record_error("email_policies", "email policy status unavailable")
        email_policy_status = {
            "healthy": False,
            "error": "email policy status unavailable",
        }
    try:
        conversation_status: dict[str, object] = await conversations.health_snapshot()
    except Exception:
        logger.exception("Conversation database status failed")
        runtime_metrics.record_error("conversations", "conversation database status unavailable")
        conversation_status = {
            "healthy": False,
            "reason": "conversation database status unavailable",
        }
    try:
        task_centre_status: dict[str, object] = await task_centre.health()
    except Exception:
        logger.exception("Task Centre status failed")
        runtime_metrics.record_error("task_centre", "Task Centre status unavailable")
        task_centre_status = {
            "healthy": False,
            "database_healthy": False,
            "reason": "Task Centre status unavailable",
        }
    external_database = external_status.get("database")
    if not isinstance(external_database, dict):
        external_database = {"healthy": False}
    database_healthy = (
        bool(external_database.get("healthy"))
        and bool(followup_status.get("database_healthy"))
        and bool(email_policy_status.get("database_healthy"))
        and bool(conversation_status.get("healthy"))
        and bool((executive_status.get("database") or {}).get("healthy"))
        and bool(task_centre_status.get("database_healthy"))
    )
    return {
        "release": JARVIS_RELEASE,
        "core_application_version": CORE_APPLICATION_VERSION,
        "home_assistant": {
            "connected": ha_status.connected,
            "message": ha_status.message,
        },
        "registry": registry_status,
        "external_agent": {
            "initialized": bool(_external_agent_state.get("initialized")),
            **external_status,
        },
        "executive_agent": executive_status,
        "followup_worker": followup_status,
        "email_policy_worker": email_policy_status,
        "task_centre": task_centre_status,
        "database": {
            "healthy": database_healthy,
            "external_agent": external_database,
            "followups": followup_status.get("database"),
            "email_policies": email_policy_status.get("database"),
            "conversations": conversation_status,
            "executive": executive_status.get("database"),
            "task_centre": task_centre_status,
        },
        "realtime_voice": realtime,
        "configuration": configuration_report(settings, realtime),
        "runtime": runtime,
        "voice_reliability": build_voice_reliability_report(
            home_assistant_connected=ha_status.connected,
            realtime=realtime,
            runtime=runtime,
        ),
    }


@app.get("/api/integrations/providers")
async def integration_providers(
    refresh: bool = False,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    providers = await external_agent.providers_snapshot(
        refresh=refresh,
        principal_id=settings.jarvis_integrations_owner_principal or None,
    )
    return {"count": len(providers), "providers": providers}


@app.get("/api/integrations/capabilities")
async def integration_capabilities(
    refresh: bool = False,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    capabilities = await external_agent.capability_snapshot(
        refresh=refresh,
        principal_id=settings.jarvis_integrations_owner_principal or None,
    )
    return {"count": len(capabilities), "capabilities": capabilities}


@app.get("/api/integrations/health")
async def integration_health(
    refresh: bool = False,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    return await external_agent.health_snapshot(
        refresh=refresh,
        principal_id=settings.jarvis_integrations_owner_principal or None,
    )


@app.get("/api/integrations/mobile/connect", include_in_schema=False)
async def mobile_owner_connect() -> HTMLResponse:
    from app.owner_pairing import setup_page

    page = setup_page(
        os.environ.get("JARVIS_OWNER_ORIGIN", ""),
        settings.jarvis_mobile_voice_token.strip(),
    )
    if page is None:
        raise HTTPException(status_code=404, detail="Pairing unavailable")
    return HTMLResponse(
        page,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/integrations/mobile/shopping")
async def mobile_owner_shopping(
    authorization: str | None = Header(default=None), editable: bool = False
) -> JSONResponse:
    owner = _require_mobile_integration_principal(authorization)
    snapshot = await shopping_snapshot(home_assistant, editable=editable)
    if editable:
        snapshot["basket"] = tesco_orders.orders.view(owner, snapshot)
        snapshot["browser"] = (await tesco_control.control("status"))["state"]
        if ticket := food_transfer.offer(owner, snapshot):
            snapshot["foodTicket"] = ticket
    return JSONResponse(snapshot, headers={"Cache-Control": "private, no-store"})


@app.post("/api/integrations/mobile/shopping/food")
async def mobile_food_transfer(
    command: dict, authorization: str | None = Header(default=None)
) -> JSONResponse:
    owner = _require_mobile_integration_principal(authorization)
    review = food_transfer.claim(owner, command)
    snapshot = await shopping_snapshot(home_assistant, editable=True)
    link = await food_transfer.transfer(review, snapshot)
    return JSONResponse({"landingUrl": link}, headers={"Cache-Control": "private, no-store"})


@app.post("/api/integrations/mobile/shopping/tesco/session")
async def mobile_tesco_session(
    command: dict, authorization: str | None = Header(default=None)
) -> JSONResponse:
    _require_mobile_integration_principal(authorization)
    action = command.get("action")
    proof = command.get("proof", "")
    if (
        set(command) - {"action", "proof"}
        or not isinstance(proof, str)
        or action not in ("start", "release", "cancel", "status")
    ):
        raise HTTPException(422, "Invalid browser request")
    try:
        status = await tesco_control.control(action, proof)
    except ValueError:
        raise HTTPException(422, "Invalid browser request") from None
    return JSONResponse(status, headers={"Cache-Control": "private, no-store"})


@app.post("/api/integrations/mobile/shopping/tesco")
async def mobile_prepare_tesco(
    order: tesco_orders.Prepare, authorization: str | None = Header(default=None)
) -> JSONResponse:
    owner = _require_mobile_integration_principal(authorization)
    result = await tesco_orders.orders.start(owner, order.ticket, home_assistant)
    return JSONResponse(result, headers={"Cache-Control": "private, no-store"}, status_code=202)


@app.post("/api/integrations/mobile/shopping")
async def mobile_edit_list(
    change: ShoppingChange, authorization: str | None = Header(default=None)
) -> JSONResponse:
    _require_mobile_integration_principal(authorization)
    return JSONResponse(
        await edit_shopping(home_assistant, change), headers={"Cache-Control": "private, no-store"}
    )


@app.get("/api/integrations/mobile/calendar")
async def mobile_calendar(
    day: date, authorization: str | None = Header(default=None), month: bool = False
) -> JSONResponse:
    principal = _require_mobile_integration_principal(authorization)
    return JSONResponse(
        await schedule(
            home_assistant, external_agent.microsoft_connector, principal, day, month=month
        ),
        headers={"Cache-Control": "private, no-store"},
    )


@app.post("/api/integrations/mobile/calendar")
async def mobile_create_event(
    appointment: Appointment, authorization: str | None = Header(default=None)
) -> JSONResponse:
    principal = _require_mobile_integration_principal(authorization)
    return JSONResponse(
        await create_calendar_event(
            home_assistant, external_agent.microsoft_connector, principal, appointment
        ),
        headers={"Cache-Control": "private, no-store"},
    )


@app.get("/api/integrations/mobile/providers")
async def mobile_integration_providers(
    refresh: bool = True,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    providers = await external_agent.mobile_integrations_snapshot(
        principal_id=principal,
        refresh=refresh,
    )
    return {"count": len(providers), "providers": providers}


@app.post("/api/integrations/mobile/google/start")
async def start_mobile_google_oauth(
    request: GoogleOAuthStartRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    try:
        result = await external_agent.google_oauth.start(
            principal_id=principal,
            features=request.features,
        )
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return dict(result)


@app.get("/api/integrations/google/callback")
async def google_oauth_callback(
    state: str = Query(min_length=1, max_length=512),
    code: str | None = Query(default=None, max_length=4_096),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    status = "failed"
    session_id = ""
    try:
        session = await external_agent.google_oauth.callback(
            state=state,
            code=code,
            provider_error=error,
        )
        session_id = session.session_id
        status = "success"
        external_agent.registry.invalidate_status(
            "google",
            principal_id=session.principal_id,
        )
    except Exception:
        logger.info("Google OAuth callback did not complete")
    query = urlencode(
        {
            "status": status,
            **({"session_id": session_id} if session_id else {}),
        }
    )
    return RedirectResponse(
        url=f"{external_agent.google_oauth.config.android_return_uri}?{query}",
        status_code=302,
    )


@app.get("/api/integrations/mobile/google/sessions/{session_id}")
async def mobile_google_oauth_session(
    session_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    session = await external_agent.integration_accounts.oauth_session(
        session_id,
        principal_id=principal,
    )
    if session is None:
        raise HTTPException(status_code=404, detail="OAuth session not found.")
    return session.as_dict()


@app.delete("/api/integrations/mobile/google/accounts/{account_id}")
async def disconnect_mobile_google_account(
    account_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    result = await external_agent.google_connector.disconnect(
        principal_id=principal,
        account_id=account_id,
    )
    if not result.get("disconnected"):
        raise HTTPException(status_code=404, detail="Google account not found.")
    external_agent.registry.invalidate_status("google", principal_id=principal)
    return {**result, "provider_id": "google"}


@app.post("/api/integrations/mobile/microsoft/start")
async def start_mobile_microsoft_oauth(
    request: MicrosoftOAuthStartRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    if not request.connect:
        raise HTTPException(status_code=400, detail="Microsoft connection was not requested.")
    try:
        if request.calendar:
            result = await external_agent.microsoft_oauth.start(
                principal_id=principal, calendar=True
            )
        else:
            result = await external_agent.microsoft_oauth.start(principal_id=principal)
    except (RuntimeError, ValueError) as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return dict(result)


@app.get("/api/integrations/microsoft/callback")
async def microsoft_oauth_callback(
    state: str = Query(min_length=1, max_length=512),
    code: str | None = Query(default=None, max_length=4_096),
    error: str | None = Query(default=None, max_length=200),
) -> RedirectResponse:
    status = "failed"
    session_id = ""
    try:
        session = await external_agent.microsoft_oauth.callback(
            state=state, code=code, provider_error=error
        )
        session_id = session.session_id
        status = "success"
        external_agent.registry.invalidate_status("microsoft", principal_id=session.principal_id)
    except Exception:
        logger.info("Microsoft OAuth callback did not complete")
    query = urlencode({"status": status, **({"session_id": session_id} if session_id else {})})
    return RedirectResponse(
        url=f"{external_agent.microsoft_oauth.config.android_return_uri}?{query}",
        status_code=302,
    )


@app.get("/api/integrations/mobile/microsoft/sessions/{session_id}")
async def mobile_microsoft_oauth_session(
    session_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    session = await external_agent.integration_accounts.oauth_session(
        session_id, principal_id=principal
    )
    if session is None or session.provider != "microsoft":
        raise HTTPException(status_code=404, detail="OAuth session not found.")
    return session.as_dict()


@app.delete("/api/integrations/mobile/microsoft/accounts/{account_id}")
async def disconnect_mobile_microsoft_account(
    account_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal = _require_mobile_integration_principal(authorization)
    result = await external_agent.microsoft_connector.disconnect(
        principal_id=principal, account_id=account_id
    )
    if not result.get("disconnected"):
        raise HTTPException(status_code=404, detail="Outlook account not found.")
    external_agent.registry.invalidate_status("microsoft", principal_id=principal)
    return {**result, "provider_id": "microsoft"}


@app.get("/api/personal-assistant/jobs")
async def list_personal_tasks(
    authorization: str | None = Header(default=None),
    status: str | None = Query(default=None),
    kind: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    try:
        jobs = await followups.list(
            principal_id=principal_id, status=status, kind=kind, limit=limit
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"principal_id": principal_id, "count": len(jobs), "jobs": jobs}


@app.get("/api/personal-assistant/jobs/completions")
async def recent_personal_task_completions(
    authorization: str | None = Header(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    jobs = await followups.recent_completions(principal_id=principal_id, limit=limit)
    return {"principal_id": principal_id, "count": len(jobs), "jobs": jobs}


@app.get("/api/personal-assistant/jobs/diagnostics")
async def personal_task_diagnostics(
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await followups.diagnostics(principal_id=principal_id)


@app.get("/api/personal-assistant/jobs/{job_id}")
async def get_personal_task(
    job_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    job = await followups.get(job_id, principal_id=principal_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Personal task not found")
    return job


@app.post("/api/personal-assistant/jobs/{job_id}/cancel")
async def cancel_personal_task(
    job_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    job = await followups.cancel(job_id, principal_id=principal_id, request_id=request.request_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Personal task not found")
    return job


@app.post("/api/personal-assistant/jobs/{job_id}/pause")
async def pause_personal_task(
    job_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    job = await followups.pause(job_id, principal_id=principal_id, request_id=request.request_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Personal task not found")
    return job


@app.post("/api/personal-assistant/jobs/{job_id}/resume")
async def resume_personal_task(
    job_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    job = await followups.resume(job_id, principal_id=principal_id, request_id=request.request_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Personal task not found")
    return job


@app.post("/api/personal-assistant/jobs/{job_id}/reschedule")
async def reschedule_personal_task(
    job_id: str,
    request: PersonalTaskRescheduleRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    if request.due_at.tzinfo is None:
        raise HTTPException(status_code=400, detail="due_at must include a timezone")
    try:
        job = await followups.reschedule(
            job_id,
            principal_id=principal_id,
            due_at=request.due_at.astimezone(timezone.utc),
            timezone_name=request.timezone,
            request_id=request.request_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if job is None:
        raise HTTPException(status_code=404, detail="Personal task not found")
    return job


@app.get("/api/tasks")
async def list_task_centre(
    authorization: str | None = Header(default=None),
    filter: str = Query(default="ACTIVE"),
    limit: int = Query(default=100, ge=1, le=250),
) -> dict[str, object]:
    """Return the redacted, principal-owned projection used by mobile clients."""

    principal_id = _require_mobile_integration_principal(authorization)
    try:
        all_tasks = await task_centre.list_tasks(
            principal_id=principal_id,
            filter_name="ALL",
            limit=250,
        )
        tasks = [item for item in all_tasks if task_centre.matches_filter(item, filter)][:limit]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    counts = {
        name: sum(1 for item in all_tasks if task_centre.matches_filter(item, name))
        for name in ("ACTIVE", "WAITING_FOR_YOU", "SCHEDULED", "COMPLETED", "PROBLEMS")
    }
    return {
        "principal_id": principal_id,
        "filter": filter.upper(),
        "count": len(tasks),
        "counts": counts,
        "tasks": tasks,
        "refreshed_at": datetime.now(timezone.utc).isoformat(),
    }


@app.get("/api/tasks/{task_id}")
async def get_task_centre_item(
    task_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    task = await task_centre.get_task(principal_id=principal_id, task_id=task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@app.post("/api/tasks/{task_id}/notifications")
async def update_task_notifications(
    task_id: str,
    request: TaskNotificationPreferenceRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    task = await task_centre.set_notification_preference(
        principal_id=principal_id,
        task_id=task_id,
        notify_on_completion=request.notify_on_completion,
        notify_on_failure=request.notify_on_failure,
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


async def _task_mutation_result(
    task: dict[str, Any] | None,
    *,
    unavailable: str,
) -> dict[str, object]:
    if task is None:
        raise HTTPException(status_code=409, detail=unavailable)
    return task


@app.post("/api/tasks/{task_id}/cancel")
async def cancel_task_centre_item(
    task_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await _task_mutation_result(
        await task_centre.cancel(
            principal_id=principal_id,
            task_id=task_id,
            request_id=request.request_id or str(uuid.uuid4()),
        ),
        unavailable="This task cannot be cancelled in its current state.",
    )


@app.post("/api/tasks/{task_id}/pause")
async def pause_task_centre_item(
    task_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await _task_mutation_result(
        await task_centre.pause(
            principal_id=principal_id,
            task_id=task_id,
            request_id=request.request_id or str(uuid.uuid4()),
        ),
        unavailable="This task cannot be paused in its current state.",
    )


@app.post("/api/tasks/{task_id}/resume")
async def resume_task_centre_item(
    task_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await _task_mutation_result(
        await task_centre.resume(
            principal_id=principal_id,
            task_id=task_id,
            request_id=request.request_id or str(uuid.uuid4()),
        ),
        unavailable="This task cannot be resumed in its current state.",
    )


@app.post("/api/tasks/{task_id}/retry")
async def retry_task_centre_item(
    task_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await _task_mutation_result(
        await task_centre.retry(principal_id=principal_id, task_id=task_id),
        unavailable="This task cannot be retried safely in its current state.",
    )


@app.post("/api/tasks/{task_id}/confirm")
async def confirm_task_centre_item(
    task_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await _task_mutation_result(
        await task_centre.confirm(
            principal_id=principal_id,
            task_id=task_id,
        ),
        unavailable="This task is not waiting for a supported confirmation.",
    )


@app.post("/api/tasks/{task_id}/decline")
async def decline_task_centre_item(
    task_id: str,
    request: PersonalTaskMutationRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await _task_mutation_result(
        await task_centre.decline(
            principal_id=principal_id,
            task_id=task_id,
            request_id=request.request_id or str(uuid.uuid4()),
        ),
        unavailable="This task cannot be declined in its current state.",
    )


@app.post("/api/tasks/{task_id}/reschedule")
async def reschedule_task_centre_item(
    task_id: str,
    request: PersonalTaskRescheduleRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    if request.due_at.tzinfo is None:
        raise HTTPException(status_code=400, detail="due_at must include a timezone")
    return await _task_mutation_result(
        await task_centre.reschedule(
            principal_id=principal_id,
            task_id=task_id,
            request_id=request.request_id or str(uuid.uuid4()),
            due_at=request.due_at.astimezone(timezone.utc),
            timezone_name=request.timezone,
        ),
        unavailable="This task cannot be rescheduled in its current state.",
    )


@app.post("/api/tasks/{task_id}/steer")
async def steer_task_centre_item(
    task_id: str,
    request: TaskSteerRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    task = await task_centre.get_task(principal_id=principal_id, task_id=task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")
    if not task.get("can_steer") or not task_id.startswith("executive:"):
        raise HTTPException(status_code=409, detail="This task is not currently steerable.")
    executive_id = task_id.split(":", 1)[1]
    steered = bool(
        ai.executive_transport is not None
        and await ai.executive_transport.steer(executive_id, request.instruction)
    )
    if not steered:
        raise HTTPException(status_code=409, detail="Task is not at a steerable model point.")
    return await _task_mutation_result(
        await task_centre.get_task(principal_id=principal_id, task_id=task_id),
        unavailable="Task is no longer available.",
    )


@app.post("/api/email-assistant/retention")
async def create_email_retention_policy(
    request: EmailRetentionCreateRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    _, scoped_conversation = scope_conversation_id(request.conversation_id, principal_id)
    try:
        return await email_policies.create_retention_policy(
            principal_id=principal_id,
            conversation_id=scoped_conversation,
            retention_days=request.retention_days,
            interval_seconds=request.interval_seconds,
            request_id=request.request_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/email-assistant/status")
async def email_assistant_status(
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    status = await email_policies.assistant_status(principal_id=principal_id)
    important_only = await email_policies.important_only_status(principal_id=principal_id)
    if status is None:
        return {
            "principal_id": principal_id,
            "status": "paused",
            "important_email_alerts": False,
            "reply_alerts": False,
            "inbox_cleanup": False,
            "cleanup_dry_run": True,
            "importance_threshold": "important",
            "cleanup_mode": "trash",
            "cleanup_age_days": 30,
            "protected_senders": [],
            "last_gmail_check": None,
            "last_cleanup": None,
            "evaluated_count": 0,
            "important_detected_count": 0,
            "notified_count": 0,
            "important_only": important_only,
        }
    return {**status, "important_only": important_only}


@app.post("/api/email-assistant/settings")
async def configure_email_assistant(
    request: EmailAssistantSettingsRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    _, scoped_conversation = scope_conversation_id(request.conversation_id, principal_id)
    try:
        return await email_policies.configure_assistant(
            principal_id=principal_id,
            conversation_id=scoped_conversation,
            important_email_alerts=request.important_email_alerts,
            reply_alerts=request.reply_alerts,
            inbox_cleanup=request.inbox_cleanup,
            cleanup_dry_run=request.cleanup_dry_run,
            importance_threshold=request.importance_threshold,
            cleanup_mode=request.cleanup_mode,
            cleanup_age_days=request.cleanup_age_days,
            protected_senders=request.protected_senders,
            poll_interval_seconds=request.poll_interval_seconds,
            cleanup_interval_seconds=request.cleanup_interval_seconds,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/email-assistant/important-only")
async def important_only_inbox_status(
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await email_policies.important_only_status(principal_id=principal_id)


@app.post("/api/email-assistant/important-only")
async def configure_important_only_inbox(
    request: ImportantOnlyInboxRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    _, scoped_conversation = scope_conversation_id(request.conversation_id, principal_id)
    try:
        return await email_policies.configure_important_only(
            principal_id=principal_id,
            conversation_id=scoped_conversation,
            enabled=request.enabled,
            recoverable_cleanup_authority=request.recoverable_cleanup_authority,
            gmail_enabled=request.gmail_enabled,
            outlook_enabled=request.outlook_enabled,
            uncertain_action=request.uncertain_action,
            allow_permanent_delete=request.allow_permanent_delete,
            audit_enabled=request.audit_enabled,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/email-assistant/important-only/run")
async def run_important_only_inbox_once(
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await email_policies.run_important_only_once(principal_id=principal_id)


@app.post("/api/email-assistant/cleanup/preview")
async def preview_email_cleanup(
    request: EmailAssistantSettingsRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    _, scoped_conversation = scope_conversation_id(request.conversation_id, principal_id)
    return await email_policies.preview_cleanup(
        principal_id=principal_id,
        conversation_id=scoped_conversation,
        cleanup_mode=request.cleanup_mode,
        cleanup_age_days=request.cleanup_age_days,
    )


@app.get("/api/email-assistant/cleanup/history")
async def email_cleanup_history(
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    return await email_policies.cleanup_history(principal_id=principal_id)


@app.get("/api/email-assistant/reply-watches")
async def email_reply_watches(
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    watches = await email_policies.list_reply_watches(principal_id=principal_id)
    return {"count": len(watches), "watches": watches}


@app.get("/api/email-assistant/retention")
async def list_email_retention_policies(
    status: str | None = None,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    try:
        policies = await email_policies.list(principal_id=principal_id, status=status)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"principal_id": principal_id, "count": len(policies), "policies": policies}


@app.get("/api/email-assistant/retention/{policy_id}")
async def get_email_retention_policy(
    policy_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    policy = await email_policies.get(policy_id, principal_id=principal_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Email retention policy not found")
    return policy


@app.post("/api/email-assistant/retention/{policy_id}/pause")
async def pause_email_retention_policy(
    policy_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    policy = await email_policies.pause(policy_id, principal_id=principal_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Email retention policy not found")
    return policy


@app.post("/api/email-assistant/retention/{policy_id}/resume")
async def resume_email_retention_policy(
    policy_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    policy = await email_policies.resume(policy_id, principal_id=principal_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Email retention policy not found")
    return policy


@app.post("/api/email-assistant/retention/{policy_id}/change")
async def change_email_retention_policy(
    policy_id: str,
    request: EmailRetentionChangeRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    policy = await email_policies.change(
        policy_id,
        principal_id=principal_id,
        retention_days=request.retention_days,
    )
    if policy is None:
        raise HTTPException(status_code=404, detail="Email retention policy not found")
    return policy


@app.post("/api/email-assistant/retention/{policy_id}/disable")
async def disable_email_retention_policy(
    policy_id: str,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    policy = await email_policies.disable(policy_id, principal_id=principal_id)
    if policy is None:
        raise HTTPException(status_code=404, detail="Email retention policy not found")
    return policy


@app.get("/api/integrations/actions")
async def integration_actions(
    limit: int = 50,
    conversation_id: str | None = None,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    receipts = await external_agent.receipts.list_recent(
        limit=limit,
        conversation_id=conversation_id,
    )
    return {
        "count": len(receipts),
        "actions": [receipt.as_dict() for receipt in receipts],
    }


@app.post("/api/agent/plans")
async def create_agent_plan(
    request: AgentPlanRequest,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        return await external_agent.create_plan(
            conversation_id=request.conversation_id,
            principal_id=settings.jarvis_integrations_owner_principal or None,
            goal=request.goal,
            steps=[step.model_dump() for step in request.steps],
            start=request.start,
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/agent/plans")
async def list_agent_plans(
    conversation_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        resolved_status = PlanStatus(status) if status is not None else None
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="Unsupported plan status.") from exc
    plans = await external_agent.planner.list_plans(
        conversation_id=conversation_id,
        status=resolved_status,
        limit=limit,
    )
    values = [plan.as_dict() for plan in plans]
    return {"count": len(values), "plans": values}


@app.get("/api/agent/plans/{plan_id}")
async def get_agent_plan(
    plan_id: str,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    plan = await external_agent.planner.get(plan_id)
    if plan is None:
        raise HTTPException(status_code=404, detail="Agent plan not found.")
    return plan.as_dict()


@app.post("/api/agent/plans/{plan_id}/resume")
async def resume_agent_plan(
    plan_id: str,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        return await external_agent.resume_plan(plan_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Agent plan not found.") from exc


@app.post("/api/agent/plans/{plan_id}/replan")
async def replan_agent_plan(
    plan_id: str,
    request: AgentReplanRequest,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        return await external_agent.replan(
            plan_id,
            goal=request.goal,
            steps=[step.model_dump() for step in request.steps],
            start=request.start,
        )
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Agent plan not found.") from exc
    except (RuntimeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/agent/plans/{plan_id}/steps/{step_id}/approve")
async def approve_agent_plan_step(
    plan_id: str,
    step_id: str,
    approved: bool = True,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        plan = await external_agent.planner.approve(
            plan_id,
            step_id,
            approved=approved,
        )
        return await external_agent.resume_plan(plan.plan_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Agent plan or step not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/agent/plans/{plan_id}/cancel")
async def cancel_agent_plan(
    plan_id: str,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        return (await external_agent.planner.cancel(plan_id)).as_dict()
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="Agent plan not found.") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/executive/status")
async def executive_agent_status(
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    return await ai.executive_status()


@app.get("/api/executive/tasks/{task_id}")
async def executive_task_status(
    task_id: str,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    task = await executive_store.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Executive task not found.")
    owner = settings.jarvis_integrations_owner_principal.strip()
    if owner and str(task.get("principal_id") or "") != owner:
        raise HTTPException(status_code=404, detail="Executive task not found.")
    return task


@app.post("/api/executive/tasks/{task_id}/steer")
async def steer_executive_task(
    task_id: str,
    request: ExecutiveSteerRequest,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    task = await executive_store.get_task(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Executive task not found.")
    owner = settings.jarvis_integrations_owner_principal.strip()
    if owner and str(task.get("principal_id") or "") != owner:
        raise HTTPException(status_code=404, detail="Executive task not found.")
    steered = bool(
        ai.executive_transport is not None
        and await ai.executive_transport.steer(task_id, request.instruction)
    )
    if not steered:
        raise HTTPException(status_code=409, detail="Task is not at a steerable model point.")
    return {"success": True, "task_id": task_id, "status": "steering_applied"}


@app.post("/api/external-monitors")
async def create_external_monitor(
    request: ExternalMonitorRequest,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        result = await external_agent.create_external_monitor(
            conversation_id=request.conversation_id,
            principal_id=(settings.jarvis_integrations_owner_principal or "integrations_api"),
            provider=request.provider,
            capability_id=request.capability_id,
            query=request.query,
            operation=request.operation,
            arguments=request.arguments,
            value_path=request.value_path,
            comparison=request.comparison,
            polling_interval_seconds=request.polling_interval_seconds,
            label=request.label,
            max_attempts=request.max_attempts,
            expires_at=request.expires_at,
            notify_if_unchanged=request.notify_if_unchanged,
            request_id=request.request_id,
        )
    except (KeyError, RuntimeError, TypeError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return result


@app.get("/api/external-monitors")
async def list_external_monitors(
    conversation_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    try:
        jobs = await followups.list(
            conversation_id=conversation_id,
            kind="external_monitor",
            status=status,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"count": len(jobs), "monitors": jobs}


@app.post("/api/external-monitors/{job_id}/cancel")
async def cancel_external_monitor(
    job_id: str,
    x_jarvis_integrations_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_integrations_token(x_jarvis_integrations_token)
    job = await followups.cancel(job_id, kind="external_monitor")
    if job is None:
        raise HTTPException(status_code=404, detail="External monitor not found.")
    return {"success": job.get("status") == "cancelled", "job": job}


@app.get("/api/home-assistant/status")
async def home_assistant_status() -> dict[str, object]:
    status = await connection_test_with_timeout(home_assistant)

    return {
        "connected": status.connected,
        "message": status.message,
        "url": settings.home_assistant_url,
    }


@app.get("/api/admin/status")
async def admin_status() -> dict[str, object]:
    status = await admin.check_access()
    return {
        **status,
        "confirmation_ttl_seconds": admin.confirmation_ttl_seconds,
    }


@app.get("/api/admin/audit")
async def admin_audit(limit: int = 50) -> dict[str, object]:
    items = await admin.audit_log(limit=limit)
    return {
        "count": len(items),
        "items": items,
    }


def _privileged_admin_token_valid(
    token: str | None,
) -> bool:
    """Validate the separate credential used for privileged AI authority."""

    expected = settings.jarvis_privileged_admin_token.strip()

    supplied = (token or "").strip()

    return bool(
        expected
        and supplied
        and secrets.compare_digest(
            expected,
            supplied,
        )
    )


def _require_integrations_token(token: str | None) -> None:
    """Protect provider, receipt, plan and monitor administration APIs."""

    expected = settings.jarvis_integrations_admin_token.strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="JARVIS_INTEGRATIONS_ADMIN_TOKEN is not configured.",
        )
    supplied = str(token or "").strip()
    if not supplied or not secrets.compare_digest(expected, supplied):
        raise HTTPException(status_code=403, detail="Invalid integrations token.")


def _require_mobile_integration_principal(authorization: str | None) -> str:
    """Authenticate Android, then map it to a server-owned account principal."""

    expected = settings.jarvis_mobile_voice_token.strip()
    principal = settings.jarvis_integrations_owner_principal.strip()
    if not expected or not principal:
        raise HTTPException(
            status_code=503,
            detail="Mobile integrations require Core owner and mobile-token setup.",
        )
    scheme, separator, supplied = str(authorization or "").partition(" ")
    if (
        separator != " "
        or scheme.casefold() != "bearer"
        or not supplied
        or not secrets.compare_digest(expected, supplied.strip())
    ):
        candidate = supplied.strip() if separator == " " else ""
        logger.warning(
            "Mobile integrations authentication rejected supplied_length=%s "
            "supplied_fingerprint=%s expected_fingerprint=%s",
            len(candidate),
            _safe_token_fingerprint(candidate),
            _safe_token_fingerprint(expected),
        )
        raise HTTPException(status_code=403, detail="Invalid mobile integrations token.")
    return principal


def _safe_token_fingerprint(value: str) -> str:
    """Return a short one-way diagnostic fingerprint, never credential text."""

    candidate = str(value or "")
    if not candidate:
        return "absent"
    return hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]


def _require_improvement_token(token: str | None) -> None:
    expected = settings.jarvis_self_improvement_admin_token.strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail=(
                "JARVIS_SELF_IMPROVEMENT_ADMIN_TOKEN is not configured. "
                "Use authenticated Home Assistant voice commands or configure the token."
            ),
        )
    supplied = (token or "").strip()
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="Invalid improvement administration token.")


def _require_memory_token(token: str | None) -> None:
    expected = settings.jarvis_memory_admin_token.strip()
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="JARVIS_MEMORY_ADMIN_TOKEN is not configured.",
        )
    supplied = (token or "").strip()
    if not supplied or not secrets.compare_digest(supplied, expected):
        raise HTTPException(status_code=403, detail="Invalid memory administration token.")


@app.get("/api/voice/privacy/corrections")
async def voice_privacy_corrections(
    user_id: str = "aaron",
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_admin_token)
    user_key = re.sub(r"[^a-z0-9_-]+", "_", user_id.casefold()).strip("_")[:80]
    if not user_key:
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    items = await speech_corrections.list_for_user(user_key)
    return {
        "user_id": user_key,
        "stores_audio": False,
        "count": len(items),
        "items": items,
    }


@app.delete("/api/voice/privacy/corrections")
async def voice_privacy_forget_corrections(
    user_id: str = "aaron",
    heard_as: str | None = None,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_admin_token)
    user_key = re.sub(r"[^a-z0-9_-]+", "_", user_id.casefold()).strip("_")[:80]
    if not user_key:
        raise HTTPException(status_code=400, detail="Invalid user ID.")
    deleted = await speech_corrections.forget(user_key, heard_as)
    return {"user_id": user_key, "deleted": deleted, "stores_audio": False}


@app.get("/api/improvement/status")
async def improvement_status() -> dict[str, object]:
    return await improvement.status()


@app.get("/api/improvement/failures")
async def improvement_failures(
    limit: int = 20,
    status: str | None = None,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    items = await improvement.list_failures(limit=limit, status=status)
    return {"count": len(items), "items": items}


@app.get("/api/improvement/candidates")
async def improvement_candidates(
    limit: int = 20,
    status: str | None = None,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    items = await improvement.list_candidates(limit=limit, status=status)
    return {"count": len(items), "items": items}


@app.get("/api/improvement/audit")
async def improvement_audit(
    limit: int = 100,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    items = await improvement.audit_log(limit=limit)
    return {"count": len(items), "items": items}


@app.post("/api/improvement/request")
async def improvement_request(
    request: ImprovementCreateRequest, x_jarvis_admin_token: str | None = Header(default=None)
):
    _require_improvement_token(x_jarvis_admin_token)
    ok, candidate_id, status = await improvement.request_improvement(request.request, actor="api")
    if not ok:
        raise HTTPException(status_code=400, detail=status)
    return {"success": True, "candidate_id": candidate_id, "status": status}


@app.post("/api/improvement/development")
async def development_request_create(
    request: DevelopmentCreateRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_improvement_token(x_jarvis_admin_token)
    try:
        return await improvement.request_development(request.request_id, request.request, "aaron")
    except DevelopmentRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.get("/api/improvement/development/{request_id}")
async def development_request_status(
    request_id: str,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_improvement_token(x_jarvis_admin_token)
    try:
        return await improvement.development_request(request_id, "aaron")
    except DevelopmentRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/improvement/development/{request_id}/scope")
async def development_request_scope(
    request_id: str,
    request: DevelopmentScopeRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, Any]:
    _require_improvement_token(x_jarvis_admin_token)
    try:
        return await improvement.propose_development_scope(
            request_id,
            "aaron",
            request.source_sha,
            request.source_findings,
            request.acceptance_criteria,
        )
    except DevelopmentRequestError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from exc


@app.post("/api/improvement/request/evidenced")
async def improvement_request_evidenced(
    request: EvidencedImprovementRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    """Prepare a scoped task from an existing recorded application failure.

    The source failure is never rewritten.  The engine verifies the exact
    tracked files against its configured read-only source snapshot and stores
    the resulting evidence binding on the candidate itself.
    """
    _require_improvement_token(x_jarvis_admin_token)
    ok, candidate_id, status = await improvement.prepare_evidenced_improvement(
        failure_id=request.failure_id,
        affected_files=request.affected_files,
        profile=request.profile,
        review=request.review,
        reevaluate_candidate_id=request.reevaluate_candidate_id,
        summary=request.summary,
        actor="api",
    )
    if not ok:
        raise HTTPException(status_code=400, detail=status)
    return {"success": True, "candidate_id": candidate_id, "status": status}


@app.post("/api/improvement/candidates/{candidate_id}/retry")
async def improvement_retry_candidate(
    candidate_id: int,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)

    ok, new_candidate_id, state = await improvement.retry_candidate(
        candidate_id,
        actor="api",
    )

    if not ok:
        raise HTTPException(status_code=400, detail=state)

    return {
        "success": True,
        "candidate_id": new_candidate_id,
        "status": state,
        "retry_of_candidate_id": candidate_id,
    }


@app.get("/api/improvement/archive")
async def improvement_archive(
    limit: int = 50,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    items = await improvement.list_archived_candidates(limit=limit)
    return {"count": len(items), "items": items}


@app.get("/api/improvement/candidates/{candidate_id}")
async def improvement_candidate(
    candidate_id: int,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    item = await improvement.get_candidate(candidate_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Improvement candidate not found.")
    return item


@app.post("/api/improvement/failures/{failure_id}/prepare")
async def improvement_prepare(
    failure_id: int,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    ok, candidate_id, state = await improvement.queue_failure(
        failure_id,
        actor="api",
    )
    if not ok:
        raise HTTPException(status_code=400, detail=state)
    return {"success": True, "candidate_id": candidate_id, "status": state}


@app.post("/api/improvement/candidates/{candidate_id}/archive")
async def improvement_archive_candidate(
    candidate_id: int,
    x_jarvis_admin_token: str | None = Header(default=None),
):
    _require_improvement_token(x_jarvis_admin_token)
    ok, state = await improvement.set_candidate_archived(candidate_id, True, actor="api")
    if not ok:
        raise HTTPException(status_code=400, detail=state)
    return {"success": True, "status": state}


@app.post("/api/improvement/candidates/{candidate_id}/restore")
async def improvement_restore_candidate(
    candidate_id: int, x_jarvis_admin_token: str | None = Header(default=None)
):
    _require_improvement_token(x_jarvis_admin_token)
    ok, state = await improvement.set_candidate_archived(candidate_id, False, actor="api")
    if not ok:
        raise HTTPException(status_code=400, detail=state)
    return {"success": True, "status": state}


@app.post("/api/improvement/candidates/{candidate_id}/approve")
async def improvement_approve(
    candidate_id: int,
    request: ImprovementActionRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    result = await improvement.approve_candidate(
        candidate_id,
        request.code or "",
        actor="api",
    )
    return asdict(result)


@app.post("/api/improvement/candidates/{candidate_id}/deploy")
async def improvement_deploy(
    candidate_id: int,
    request: ImprovementActionRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    result = await improvement.request_deploy(
        candidate_id,
        request.code or "",
        actor="api",
    )
    return asdict(result)


@app.post("/api/improvement/candidates/{candidate_id}/reject")
async def improvement_reject(
    candidate_id: int,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    result = await improvement.reject_candidate(candidate_id, actor="api")
    return asdict(result)


@app.post("/api/improvement/candidates/{candidate_id}/rollback-ticket")
async def improvement_rollback_ticket(
    candidate_id: int, x_jarvis_admin_token: str | None = Header(default=None)
):
    _require_improvement_token(x_jarvis_admin_token)
    result = await improvement.issue_rollback_ticket(candidate_id, actor="api")
    return asdict(result)


@app.post("/api/improvement/candidates/{candidate_id}/rollback")
async def improvement_rollback(
    candidate_id: int,
    request: ImprovementActionRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_improvement_token(x_jarvis_admin_token)
    result = await improvement.request_rollback(
        candidate_id,
        request.code or "",
        actor="api",
    )
    return asdict(result)


@app.get("/api/awareness/status")
async def awareness_status() -> dict[str, object]:
    return await awareness.status()


@app.get("/api/occupancy/status")
async def occupancy_status() -> dict[str, object]:
    """Return redacted room-engine readiness without raw household evidence."""

    return occupancy_engine.status()


@app.get("/api/awareness/events")
async def awareness_events(
    minutes: int = 60,
    limit: int = 50,
    area_id: str | None = None,
    min_importance: int = 0,
) -> dict[str, object]:
    events = await awareness.recent_events(
        minutes=minutes,
        limit=limit,
        area_id=area_id,
        min_importance=min_importance,
    )
    return {
        "count": len(events),
        "events": [event.as_dict() for event in events],
    }


@app.get("/api/awareness/summary")
async def awareness_summary(
    minutes: int = 60,
    area_id: str | None = None,
) -> dict[str, object]:
    events = await awareness.recent_events(
        minutes=minutes,
        limit=80,
        area_id=area_id,
    )
    return {
        "count": len(events),
        "summary": awareness.summarise_events(events),
        "events": [event.as_dict() for event in events],
    }


@app.get("/api/awareness/proactive")
async def awareness_proactive(limit: int = 20) -> dict[str, object]:
    events = await awareness.proactive_candidates(limit=limit)
    return {
        "enabled": awareness.proactive_enabled,
        "count": len(events),
        "events": [event.as_dict() for event in events],
    }


@app.post("/api/awareness/proactive/{event_id}/delivered")
async def awareness_mark_delivered(event_id: int) -> dict[str, object]:
    updated = await awareness.mark_proactive_delivered(event_id)
    if not updated:
        raise HTTPException(status_code=404, detail="Awareness event not found.")
    return {"success": True, "event_id": event_id}


@app.get("/api/awareness/active-devices")
async def awareness_active_devices() -> dict[str, object]:
    summary, calls = await awareness.active_devices_summary()
    return {
        "success": True,
        "summary": summary,
        "calls": calls,
    }


@app.get("/api/registry/summary")
async def registry_summary() -> dict[str, object]:
    return await registry.summary()


@app.post("/api/registry/refresh")
async def refresh_registry() -> dict[str, object]:
    await registry.refresh()

    return {
        "success": True,
        **await registry.summary(),
    }


@app.get("/api/registry/areas")
async def registry_areas() -> dict[str, object]:
    areas = await registry.areas()

    return {
        "count": len(areas),
        "areas": areas,
    }


@app.get("/api/registry/areas/{area_id}")
async def registry_area(area_id: str) -> dict[str, object]:
    room = await registry.room(area_id)

    if room is None:
        raise HTTPException(
            status_code=404,
            detail=f"Unknown Home Assistant area: {area_id}",
        )

    return room


@app.get("/api/tools/lights/{area_id}")
async def area_lights(area_id: str) -> dict[str, object]:
    try:
        lights = await tools.lights_in_area(area_id)
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc

    return {
        "area_id": area_id,
        "count": len(lights),
        "lights": lights,
    }


async def _execute_home_api_action(
    *,
    operation: str,
    payload: dict[str, object],
    target: str,
    request_id: str | None,
) -> dict[str, object]:
    execution = await external_agent.execute(
        "homeassistant.control",
        payload,
        operation=operation,
        principal_id="core_api",
        request_id=request_id or str(uuid.uuid4()),
        target=target,
        idempotency_key=(f"{request_id}:{operation}:{target}" if request_id else None),
    )
    data = execution.get("data")
    result = dict(data) if isinstance(data, dict) else {}
    result.update(
        success=bool(execution.get("success")),
        accepted=bool(execution.get("accepted")),
        execution_status=execution.get("status"),
        provider_reference=execution.get("provider_reference"),
        action_receipt=execution.get("receipt"),
    )
    if execution.get("error") and not result.get("response_message"):
        result["response_message"] = execution["error"]
    return result


@app.post("/api/tools/lights/{area_id}/on")
async def turn_area_lights_on(
    area_id: str,
    x_request_id: str | None = Header(default=None),
) -> dict[str, object]:
    try:
        return await _execute_home_api_action(
            operation="control_area_lights",
            payload={"area_id": area_id, "action": "turn_on"},
            target=area_id,
            request_id=x_request_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@app.post("/api/tools/lights/{area_id}/off")
async def turn_area_lights_off(
    area_id: str,
    x_request_id: str | None = Header(default=None),
) -> dict[str, object]:
    try:
        return await _execute_home_api_action(
            operation="control_area_lights",
            payload={"area_id": area_id, "action": "turn_off"},
            target=area_id,
            request_id=x_request_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@app.get("/api/tools/devices")
async def controllable_devices() -> dict[str, object]:
    devices = await tools.controllable_devices()

    return {
        "count": len(devices),
        "devices": devices,
    }


@app.get("/api/tools/devices/search")
async def search_devices(
    q: str,
    limit: int = 20,
) -> dict[str, object]:
    devices = await tools.search_devices(
        query=q,
        limit=limit,
    )

    return {
        "query": q,
        "count": len(devices),
        "devices": devices,
    }


@app.post("/api/tools/devices/{entity_id:path}/on")
async def turn_device_on(
    entity_id: str,
    x_request_id: str | None = Header(default=None),
) -> dict[str, object]:
    try:
        return await _execute_home_api_action(
            operation="control_device",
            payload={"entity_id": entity_id, "action": "turn_on"},
            target=entity_id,
            request_id=x_request_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@app.post("/api/tools/devices/{entity_id:path}/off")
async def turn_device_off(
    entity_id: str,
    x_request_id: str | None = Header(default=None),
) -> dict[str, object]:
    try:
        return await _execute_home_api_action(
            operation="control_device",
            payload={"entity_id": entity_id, "action": "turn_off"},
            target=entity_id,
            request_id=x_request_id,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=404,
            detail=str(exc),
        ) from exc


@app.post("/api/assistant/text")
async def assistant_text(
    request: TextCommandRequest,
) -> dict[str, object]:
    try:
        parsed = await intents.parse(request.text)
        action = "turn_on" if parsed.intent.endswith("turn_on") else "turn_off"
        result = await _execute_home_api_action(
            operation="control_area_lights",
            payload={"area_id": parsed.area_id, "action": action},
            target=parsed.area_id,
            request_id=request.request_id,
        )
        action_text = "turned on" if action == "turn_on" else "turned off"
        entities = result.get("entities")
        entity_count = len(entities) if isinstance(entities, list) else 0
        if result.get("success"):
            response = (
                f"Yep, I’ve {action_text} {entity_count} light"
                f"{'' if entity_count == 1 else 's'} in the {parsed.area_name}."
            )
        else:
            response = str(
                result.get("response_message") or "The request could not be verified as completed."
            )
        return {
            "success": bool(result.get("success")),
            "response": present_user_response(response, request_text=request.text),
            "parsed": parsed.as_dict(),
            "result": result,
        }
    except IntentError as exc:
        raise HTTPException(
            status_code=400,
            detail=str(exc),
        ) from exc


async def _execute_ai_request(
    request: TextCommandRequest,
    on_text_delta: Callable[[str], Awaitable[None]] | None = None,
    trusted_context: dict[str, object] | None = None,
    privilege_verified: bool = False,
) -> dict[str, object]:
    """Execute one user-scoped Jarvis request."""

    request_started = time.monotonic()
    vision_payload: dict[str, object] | None = None
    actor = UserContext.from_request(
        user_id=request.user_id,
        user_name=request.user_name,
        user_is_admin=request.user_is_admin,
        device_id=request.device_id,
        voice_mode=request.voice_mode,
        privilege_verified=privilege_verified,
        area_id=request.area_id,
    )
    # Untrusted page excerpts go only to this turn, never into a tool prompt
    # or persistent Core conversation history.
    page_reply = await browser_reply(external_agent, request.text, actor.user_key, actor.voice_mode)
    if page_reply is not None:
        if on_text_delta:
            await on_text_delta(page_reply.text)
        return {
            "response": page_reply.text,
            "conversation_id": request.conversation_id or str(uuid.uuid4()),
            "turn_handled": True,
            "intent": "public_browser",
            "deterministic": True,
            "action_outcome": "not_applicable",
            "success": page_reply.success,
        }
    external_conversation_id, storage_conversation_id = scope_conversation_id(
        request.conversation_id,
        actor.user_key,
    )

    conversation = await conversations.ensure_conversation(
        conversation_id=storage_conversation_id,
        source=f"home_assistant:{actor.user_key}",
    )
    storage_conversation_id = str(conversation["conversation_id"])

    # Domain admission follows the current utterance, not whichever provider
    # interaction happens to be pending. Keep it lazy so deterministic task
    # continuations are not forced through an extra registry read.
    preflight_home_request = False
    preflight_complete = False
    preflight_history: list[dict[str, str]] = []

    async def ensure_home_preflight() -> bool:
        nonlocal preflight_complete, preflight_home_request, preflight_history
        if not preflight_complete:
            preflight_history = await conversations.get_ai_history(
                conversation_id=storage_conversation_id,
                limit=12,
            )
            understanding = await ai.understanding.interpret(
                request.text,
                preflight_history,
                actor,
            )
            preflight_home_request = understanding.house_relevant
            preflight_complete = True
        return preflight_home_request

    confirmation = bare_confirmation(request.text)
    active_interaction = await pending_interactions.current(
        principal_id=actor.user_key,
        conversation_id=storage_conversation_id,
    )
    if active_interaction is not None and confirmation is None:
        await ensure_home_preflight()

    allow_pending_unstructured = False
    if active_interaction is not None and confirmation is None and not preflight_home_request:
        allow_pending_unstructured = await ai.pending_interaction_relevant(
            answer=request.text,
            interaction=active_interaction,
            history=preflight_history,
        )

    interaction_resolution = await pending_interactions.resolve(
        principal_id=actor.user_key,
        conversation_id=storage_conversation_id,
        answer=request.text,
        request_id=request.request_id or str(uuid.uuid4()),
        allow_unstructured_answer=allow_pending_unstructured,
    )
    memory_result: dict[str, object] | None = None
    if interaction_resolution is not None and interaction_resolution.handled:
        if interaction_resolution.result is not None:
            memory_result = dict(interaction_resolution.result)
        else:
            memory_result = {
                "success": True,
                "turn_handled": True,
                "action_outcome": "not_applicable",
                "response": interaction_resolution.response or "That answer was handled.",
                "intent": f"pending_interaction_{interaction_resolution.kind}",
                "interaction_id": interaction_resolution.interaction_id,
            }
    if memory_result is None:
        memory_result = await _try_handle_working_context_followup(
            request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
            request_id=request.request_id,
        )
    if memory_result is None:
        memory_result = await _try_handle_task_notification(
            request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
        )
    if memory_result is None:
        memory_result = await _try_handle_task_retry(
            request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
        )
    if memory_result is None:
        await ensure_home_preflight()
    if memory_result is None and not preflight_home_request:
        memory_result = await _try_handle_email_assistant(
            request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
            request_id=request.request_id,
        )
    pending_state = await dialogue.get(storage_conversation_id) if confirmation else None
    if (
        memory_result is None
        and confirmation
        and pending_state is not None
        and not pending_state.active_goal
    ):
        memory_result = {
            "success": True,
            "response": (
                f"{'No' if confirmation == 'negative' else 'Yes'} to what, "
                f"{request.user_name or 'Aaron'}?"
            ),
            "intent": "dialogue_confirmation_without_context",
        }
    pending_confirmation = bool(
        memory_result is None and confirmation and pending_state and pending_state.active_goal
    )
    if memory_result is None and not pending_confirmation:
        memory_result = await _try_handle_explicit_memory(
            request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
        )
    requested_timezone = str((trusted_context or {}).get("timezone") or "").strip()
    personal_result = memory_result
    executive_preflight = ai.executive_preflight_decision(
        request.text,
        voice_mode=request.voice_mode,
    )
    if (
        personal_result is None
        and not pending_confirmation
        and not preflight_home_request
        and executive_preflight.route is not ExecutiveRoute.EXECUTIVE
    ):
        personal_result = await _try_handle_personal_task(
            request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
            request_id=request.request_id,
            timezone_name=requested_timezone or os.getenv("JARVIS_TIMEZONE", "Europe/London"),
            endpoint=request.voice_endpoint_kind,
        )
    if personal_result is not None:
        await _project_task_result_context(
            actor=actor,
            conversation_id=storage_conversation_id,
            result=personal_result,
        )
        response = present_user_response(
            str(personal_result["response"]),
            request_text=request.text,
        )
        personal_result["response"] = response
        await conversations.add_user_message(
            conversation_id=storage_conversation_id,
            content=request.text,
        )
        await conversations.add_assistant_message(
            conversation_id=storage_conversation_id,
            content=response,
        )
        personal_result.update(
            {
                "model": (
                    "memory-engine"
                    if str(personal_result.get("intent") or "").startswith("explicit_memory")
                    else (
                        "email-assistant"
                        if str(personal_result.get("intent") or "").startswith("email_")
                        else "followup-engine"
                    )
                ),
                "deterministic": True,
                "tool_called": False,
                "tool_rounds": 0,
                "calls": [],
                "memory_used": False,
            }
        )
        personal_result.setdefault("turn_handled", True)
        personal_result.setdefault(
            "action_outcome",
            "not_applicable" if personal_result.get("success") else "failed",
        )
        result = personal_result
        result["conversation_id"] = external_conversation_id
        result["message_count"] = await conversations.message_count(storage_conversation_id)
        return result

    proactive_reply = await proactive_engine.handle_reply(request.text, actor.user_key)
    if proactive_reply is not None:
        response = present_user_response(
            str(proactive_reply["response"]),
            request_text=request.text,
        )
        await conversations.add_user_message(
            conversation_id=storage_conversation_id, content=request.text
        )
        await conversations.add_assistant_message(
            conversation_id=storage_conversation_id, content=response
        )
        return {
            "success": True,
            "response": response,
            "model": "proactive-initiative",
            "intent": "proactive_reply",
            "deterministic": True,
            "tool_called": False,
            "tool_rounds": 0,
            "calls": [],
            "memory_used": False,
            "conversation_id": storage_conversation_id,
            "proactive_event": proactive_reply["event"],
            "usage": {"input_tokens": 0, "output_tokens": 0, "cached_tokens": 0},
        }

    history_before = await conversations.get_ai_history(
        conversation_id=storage_conversation_id,
        limit=12,
    )
    room_person = room_followup_person(
        request.text,
        history_before,
    )

    room_result: dict[str, object] | None = None

    if room_person:
        try:
            fresh_states = await tools.readable_entity_states(refresh=True)
            room_evidence = await vision_engine.person_room_evidence()
            room_result = resolve_person_room(
                room_person,
                fresh_states,
                room_evidence,
            )

            primary = room_result.get("primary_event")
            evidence_events = room_evidence.get("events")
            if isinstance(primary, dict) or isinstance(evidence_events, list):
                vision_payload = {
                    "primary_event": primary,
                    "events": (
                        evidence_events
                        if isinstance(
                            evidence_events,
                            list,
                        )
                        else []
                    ),
                }
        except Exception:
            logger.exception("Person room context lookup failed")
            room_result = {
                "handled": True,
                "response": (
                    f"I can confirm {room_person.title()}'s "
                    "home status, but the cameras could not "
                    "provide a reliable room match."
                ),
            }

    if room_result is not None and bool(room_result.get("handled")):
        response = present_user_response(
            str(room_result.get("response") or "").strip(),
            request_text=request.text,
        )
        await conversations.add_user_message(
            conversation_id=storage_conversation_id,
            content=request.text,
        )
        await conversations.add_assistant_message(
            conversation_id=storage_conversation_id,
            content=response,
        )
        result = {
            "success": True,
            "response": response,
            "model": "person-room-context",
            "intent": "person_room_follow_up",
            "deterministic": True,
            "tool_called": True,
            "tool_rounds": 1,
            "calls": [
                {
                    "tool": "person_room_context",
                    "success": True,
                    "message": response,
                }
            ],
            "memory_used": False,
            "usage": {
                "input_tokens": 0,
                "output_tokens": 0,
                "cached_tokens": 0,
            },
        }
    else:
        improvement_command = await improvement.handle_command(
            text=request.text,
            actor=actor,
            conversation_id=storage_conversation_id,
        )

        if improvement_command.handled:
            presented_improvement = present_user_response(
                improvement_command.response,
                request_text=request.text,
            )
            await conversations.add_user_message(
                conversation_id=storage_conversation_id,
                content=request.text,
            )
            await conversations.add_assistant_message(
                conversation_id=storage_conversation_id,
                content=presented_improvement,
            )
            result = {
                "success": improvement_command.success,
                "response": presented_improvement,
                "model": "self-improvement",
                "intent": improvement_command.intent,
                "deterministic": True,
                "tool_called": False,
                "tool_rounds": 0,
                "calls": [],
                "memory_used": False,
                "conversation_id": storage_conversation_id,
                "usage": {
                    "input_tokens": 0,
                    "output_tokens": 0,
                    "cached_tokens": 0,
                },
            }
            if improvement_command.details is not None:
                result["improvement"] = improvement_command.details
        else:
            await improvement.capture_feedback_before_request(
                conversation_id=storage_conversation_id,
                actor=actor,
                raw_text=request.text,
            )
            if vision_engine.matches_query(request.text):
                try:
                    vision_payload = await vision_engine.context_for_query(request.text)
                except Exception:
                    logger.exception("Vision Intelligence context lookup failed")
                else:
                    prompt = vision_payload.get("prompt")
                    if isinstance(prompt, str) and prompt.strip():
                        trusted_context = dict(trusted_context or {})
                        trusted_context["vision_context"] = prompt

            result = await ai.ask(
                text=request.text,
                conversation_id=storage_conversation_id,
                actor=actor,
                on_text_delta=on_text_delta,
                trusted_context=trusted_context,
                request_id=request.request_id,
            )

    if vision_payload:
        primary = vision_payload.get("primary_event")
        if isinstance(primary, dict):
            result["vision_event"] = primary
        related = vision_payload.get("events")
        if isinstance(related, list):
            result["vision_events"] = related[:8]

    # Home Assistant should keep its own opaque conversation ID. Jarvis uses a
    # user-scoped ID internally so Aaron and Amber can never share history.
    result["response"] = present_user_response(
        str(result.get("response") or ""),
        request_text=request.text,
    )
    result["conversation_id"] = external_conversation_id
    result["message_count"] = await conversations.message_count(storage_conversation_id)
    result["user"] = {
        "key": actor.user_key,
        "name": actor.display_name,
        "is_admin": actor.is_admin,
        "privilege_verified": (actor.privilege_verified),
    }
    timings = result.get("timings")
    if not isinstance(timings, dict):
        timings = {}
    timings["jarvis_request_total_ms"] = round((time.monotonic() - request_started) * 1000)
    result["timings"] = timings
    runtime_metrics.increment("assistant_turns")
    if request.voice_mode:
        if bool(result.get("deterministic")):
            runtime_metrics.increment("voice_local_fast_path_turns")
        else:
            runtime_metrics.increment("voice_model_reasoning_turns")
    runtime_metrics.observe_many(timings)

    try:
        await improvement.observe_interaction(
            conversation_id=storage_conversation_id,
            actor=actor,
            raw_text=request.text,
            result=result,
        )
    except Exception:
        logger.exception("Could not record self-improvement interaction evidence")

    return result


async def _realtime_brain_handler(
    text: str,
    metadata: dict[str, object],
    on_text_delta: Callable[[str], Awaitable[None]],
) -> dict[str, object]:
    """Send one mobile voice turn through the normal Jarvis brain."""

    conversation_id = str(metadata.get("conversation_id") or "").strip() or None

    user_id = str(metadata.get("user_id") or "").strip() or None

    user_name = str(metadata.get("user_name") or "").strip() or None

    device_id = str(metadata.get("device_id") or "").strip() or None

    area_id = str(metadata.get("area_id") or "").strip() or None

    endpoint_kind = str(metadata.get("voice_endpoint_kind") or "android").strip() or "android"

    session_id = str(metadata.get("session_id") or "").strip() or None

    request = TextCommandRequest(
        text=text,
        conversation_id=conversation_id,
        request_id=(
            str(metadata.get("client_turn_id") or metadata.get("request_id") or uuid.uuid4())
        ),
        user_id=user_id,
        user_name=user_name,
        user_is_admin=bool(metadata.get("user_is_admin", False)),
        device_id=device_id,
        area_id=area_id,
        satellite_id=(device_id if endpoint_kind == "voice_pe" else None),
        voice_session_id=session_id,
        voice_endpoint_kind=(
            "voice_pe_realtime" if endpoint_kind == "voice_pe" else "android_realtime"
        ),
        voice_mode=True,
    )

    trusted_context = {
        "timezone": metadata.get("timezone"),
        "local_datetime": metadata.get("local_datetime"),
        "local_date": metadata.get("local_date"),
        "local_time": metadata.get("local_time"),
        "utc_offset_seconds": metadata.get("utc_offset_seconds"),
        "transcription_confidence": metadata.get("transcription_confidence"),
        "speculation_session_id": session_id,
        "speculation_generation": metadata.get("speculation_generation"),
        "speculation_item_id": metadata.get("speculation_item_id"),
    }

    # This handler is reachable only after RealtimeVoiceProxy
    # successfully validates the mobile or Voice PE token. Admin
    # privilege is therefore trusted only when the authenticated
    # realtime identity was also resolved as Aaron/admin.
    realtime_privilege_verified = bool(
        metadata.get(
            "user_is_admin",
            False,
        )
    )

    return await _execute_ai_request(
        request,
        on_text_delta=on_text_delta,
        trusted_context=trusted_context,
        privilege_verified=(realtime_privilege_verified),
    )


@app.get("/api/realtime/voice/status")
async def realtime_voice_status() -> dict[str, object]:
    """Report Android realtime voice availability."""

    status = realtime_voice.status()
    status["speculative_reads"] = speculative_reads.snapshot()
    status["tool_effect_counts"] = speculative_tool_effects.counts()
    return status


@app.websocket("/api/realtime/voice")
async def realtime_voice_websocket(
    websocket: WebSocket,
) -> None:
    """Handle Android realtime voice connections."""

    await realtime_voice.handle(
        websocket,
        _realtime_brain_handler,
    )


@app.post("/api/assistant/ai")
async def assistant_ai(
    request: TextCommandRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> dict[str, object]:
    try:
        return await _execute_ai_request(
            request,
            privilege_verified=(_privileged_admin_token_valid(x_jarvis_admin_token)),
        )
    except AIEngineError as exc:
        raise HTTPException(
            status_code=502,
            detail=str(exc),
        ) from exc


@app.post("/api/assistant/ai/stream")
async def assistant_ai_stream(
    request: TextCommandRequest,
    x_jarvis_admin_token: str | None = Header(default=None),
) -> StreamingResponse:
    """Stream Jarvis text deltas as newline-delimited JSON."""

    privilege_verified = _privileged_admin_token_valid(x_jarvis_admin_token)

    async def stream_events() -> AsyncIterator[str]:
        queue: asyncio.Queue[dict[str, object] | None] = asyncio.Queue(maxsize=256)

        stream_started = time.monotonic()
        first_answer_event = asyncio.Event()
        first_output_ms: int | None = None

        async def on_text_delta(delta: str) -> None:
            nonlocal first_output_ms
            if first_output_ms is None:
                first_output_ms = round((time.monotonic() - stream_started) * 1000)
            first_answer_event.set()
            await queue.put({"type": "delta", "delta": delta})

        async def delayed_progress() -> None:
            nonlocal first_output_ms
            # Spoken progress is only useful for a real voice pipeline. Typed Assist
            # remains clean, and quick deterministic replies complete without filler.
            if not request.voice_mode:
                return
            profile = tone_engine.analyse(request.text)
            if not tone_engine.should_emit_progress(request.text, profile):
                return
            await asyncio.sleep(tone_engine.progress_delay_seconds(request.text, profile))
            if first_answer_event.is_set():
                return
            phrase = tone_engine.progress_phrase(request.text, profile).strip()
            if not phrase:
                return
            if first_output_ms is None:
                first_output_ms = round((time.monotonic() - stream_started) * 1000)
            await queue.put(
                {
                    "type": "progress",
                    "message": phrase,
                    "presentation": "spoken_thinking",
                }
            )

        async def run_request() -> None:
            try:
                result = await _execute_ai_request(
                    request,
                    on_text_delta=on_text_delta,
                    privilege_verified=(privilege_verified),
                )
                first_answer_event.set()
                timings = result.get("timings")
                if not isinstance(timings, dict):
                    timings = {}
                timings["stream_first_output_ms"] = first_output_ms
                timings["stream_total_ms"] = round((time.monotonic() - stream_started) * 1000)
                result["timings"] = timings
                await queue.put({"type": "final", "result": result})
            except AIEngineError as exc:
                first_answer_event.set()
                await queue.put(
                    {
                        "type": "error",
                        "message": str(exc),
                    }
                )
            except Exception:
                first_answer_event.set()
                logger.exception("Unexpected Jarvis streaming failure")
                await queue.put(
                    {
                        "type": "error",
                        "message": "Jarvis encountered an unexpected streaming error.",
                    }
                )
            finally:
                await queue.put(None)

        task = asyncio.create_task(
            run_request(),
            name="jarvis_streaming_response",
        )
        progress_task = asyncio.create_task(
            delayed_progress(),
            name="jarvis_streaming_progress",
        )

        yield (
            json.dumps(
                {"type": "start", "version": CORE_APPLICATION_VERSION, "release": JARVIS_RELEASE},
                separators=(",", ":"),
            )
            + "\n"
        )

        try:
            while True:
                try:
                    async with asyncio.timeout(5):
                        event = await queue.get()
                except TimeoutError:
                    # Keep local proxies and Home Assistant's HTTP client from
                    # treating a quiet model/tool phase as a dead connection.
                    yield '{"type":"ping"}\n'
                    continue

                if event is None:
                    break
                yield (
                    json.dumps(
                        event,
                        ensure_ascii=False,
                        separators=(",", ":"),
                        default=str,
                    )
                    + "\n"
                )
        finally:
            if not progress_task.done():
                progress_task.cancel()
                try:
                    await progress_task
                except asyncio.CancelledError:
                    pass
            if not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    return StreamingResponse(
        stream_events(),
        media_type="application/x-ndjson",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/conversations")
async def list_conversations(
    limit: int = 50,
    user_id: str | None = None,
    user_name: str | None = None,
) -> dict[str, object]:
    actor = UserContext.from_request(
        user_id=user_id,
        user_name=user_name,
        user_is_admin=False,
        device_id=None,
        voice_mode=False,
    )
    prefix = f"usr:{actor.user_key}:"
    stored_items = await conversations.list_conversations(
        limit=limit,
        conversation_id_prefix=prefix,
    )
    items = [
        {
            **item,
            "conversation_id": str(item["conversation_id"])[len(prefix) :],
        }
        for item in stored_items
    ]
    return {
        "count": len(items),
        "conversations": items,
    }


@app.get("/api/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: str,
    limit: int = 100,
    user_id: str | None = None,
    user_name: str | None = None,
) -> dict[str, object]:
    actor = UserContext.from_request(
        user_id=user_id,
        user_name=user_name,
        user_is_admin=False,
        device_id=None,
        voice_mode=False,
    )
    external_conversation_id, storage_conversation_id = scope_conversation_id(
        conversation_id,
        actor.user_key,
    )
    conversation = await conversations.get_conversation(storage_conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    messages = await conversations.get_messages(
        conversation_id=storage_conversation_id,
        limit=limit,
    )
    public_conversation = {
        **conversation,
        "conversation_id": external_conversation_id,
    }
    public_messages = [
        {
            **message,
            "conversation_id": external_conversation_id,
        }
        for message in messages
    ]
    return {
        "conversation": public_conversation,
        "messages": public_messages,
        "message_count": len(public_messages),
    }


@app.delete("/api/conversations/{conversation_id}")
async def delete_conversation(
    conversation_id: str,
    user_id: str | None = None,
    user_name: str | None = None,
) -> dict[str, object]:
    actor = UserContext.from_request(
        user_id=user_id,
        user_name=user_name,
        user_is_admin=False,
        device_id=None,
        voice_mode=False,
    )
    external_conversation_id, storage_conversation_id = scope_conversation_id(
        conversation_id,
        actor.user_key,
    )
    existing = await conversations.get_conversation(storage_conversation_id)
    if existing is None:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )
    cancelled_followups = await followups.cancel_for_conversation(storage_conversation_id)
    deleted = await conversations.delete_conversation(storage_conversation_id)
    await dialogue.delete(storage_conversation_id)
    if not deleted:
        raise HTTPException(
            status_code=404,
            detail="Conversation not found.",
        )

    return {
        "success": True,
        "conversation_id": external_conversation_id,
        "cancelled_followups": cancelled_followups,
    }


@app.get("/api/memory")
async def list_memories(
    limit: int = 100,
    requester_key: str = "aaron",
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    memories = await memory.list_memories(
        limit=limit,
        owner_key=requester_key,
    )
    return {"count": len(memories), "memories": memories}


@app.post("/api/memory")
async def save_memory(
    request: SaveMemoryRequest,
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    saved = await memory.save(
        category=request.category,
        subject=request.subject,
        content=request.content,
        owner_key=request.owner_key,
        subject_key=request.subject_key,
        visibility=request.visibility,
        sensitivity=request.sensitivity,
        source=request.source,
        confidence=request.confidence,
        expires_at=request.expires_at,
    )
    return {"success": True, "memory": saved}


@app.post("/api/memory/search")
async def search_memories(
    request: SearchMemoryRequest,
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    memories = await memory.search(
        query=request.query,
        limit=request.limit,
        owner_key=request.requester_key,
    )
    return {"count": len(memories), "memories": memories}


@app.delete("/api/memory/{memory_id}")
async def delete_memory(
    memory_id: int,
    requester_key: str = "aaron",
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    deleted = await memory.delete_by_id(
        memory_id,
        owner_key=requester_key,
    )
    if not deleted:
        raise HTTPException(status_code=404, detail="Memory not found or not editable.")
    return {"success": True, "deleted_id": memory_id}


@app.get("/api/memory/{memory_id}/history")
async def memory_history(
    memory_id: int,
    requester_key: str = "aaron",
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    revisions = await memory.history(memory_id, owner_key=requester_key)
    return {"memory_id": memory_id, "count": len(revisions), "revisions": revisions}


@app.post("/api/memory/{memory_id}/restore")
async def restore_memory(
    memory_id: int,
    requester_key: str = "aaron",
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    restored = await memory.restore(memory_id, owner_key=requester_key)
    if restored is None:
        raise HTTPException(status_code=404, detail="Retired memory not found or not editable.")
    return {"success": True, "memory": restored}


@app.get("/api/memory/status")
async def memory_status(
    requester_key: str = "aaron",
    x_jarvis_memory_token: str | None = Header(default=None),
) -> dict[str, object]:
    _require_memory_token(x_jarvis_memory_token)
    return await memory.status(owner_key=requester_key)


@app.get("/chat", response_class=FileResponse)
async def chat_page() -> FileResponse:
    return FileResponse(
        "app/static/chat.html",
        media_type="text/html",
    )


@app.get("/", response_class=HTMLResponse)
async def dashboard() -> str:
    status = await connection_test_with_timeout(home_assistant)

    try:
        summary = await registry.summary()
        registry_text = (
            f"{summary['areas']} areas · "
            f"{summary['devices']} devices · "
            f"{summary['entities']} entities"
        )
    except Exception:
        logger.exception("Unable to load dashboard registry summary")
        registry_text = "Registry unavailable"

    ha_class = "online" if status.connected else "offline"
    ha_text = "Home Assistant connected" if status.connected else "Home Assistant disconnected"

    return f"""
    <!doctype html>
    <html lang="en">
    <head>
        <meta charset="utf-8">
        <meta name="viewport"
              content="width=device-width,initial-scale=1">
        <title>{settings.jarvis_name}</title>
        <style>
            body {{
                margin: 0;
                background: #080b0f;
                color: #e9fff5;
                font-family: Arial, sans-serif;
                display: grid;
                place-items: center;
                min-height: 100vh;
            }}
            main {{
                box-sizing: border-box;
                width: min(600px, 90vw);
                padding: 32px;
                background: #10171a;
                border: 1px solid #1a6f52;
                border-radius: 18px;
            }}
            h1 {{ color: #37e69b; }}
            .status {{
                display: inline-block;
                margin: 4px;
                padding: 7px 12px;
                border-radius: 999px;
            }}
            .online {{
                background: #123d2e;
                color: #6fffc0;
            }}
            .offline {{
                background: #4a2020;
                color: #ff9d9d;
            }}
            .registry {{
                margin: 24px 0;
                padding: 18px;
                border-radius: 12px;
                background: #0a1113;
                color: #b9c9c2;
            }}
            a {{
                color: #6fffc0;
                margin-right: 14px;
            }}
        </style>
    </head>
    <body>
        <main>
            <h1>{settings.jarvis_name}</h1>
            <span class="status online">Core online</span>
            <span class="status {ha_class}">{ha_text}</span>

            <div class="registry">
                <strong>Home model</strong>
                <p>{registry_text}</p>
            </div>

            <a href="/api/registry/areas">View rooms</a>
            <a href="/api/registry/summary">View summary</a>
            <a href="/docs">API panel</a>
        </main>
    </body>
    </html>
    """


# Jarvis v19 alpha8 proactive router
from app.proactive_intelligence import (
    engine as proactive_engine,
    router as proactive_router,
)

app.include_router(proactive_router)

home_experience_service = HomeExperienceService(
    snapshot_loader=tools.home_intelligence.snapshot,
    event_loader=lambda principal: proactive_engine.feed(principal, 50),
    incident_loader=lambda: proactive_engine.active_incidents(100),
    occupancy_engine=occupancy_engine,
)
tools.set_home_experience_projector(home_experience_service.project)


@app.get("/api/home")
async def get_home_experience(
    request: Request,
    authorization: str | None = Header(default=None),
) -> Response:
    """Return the authenticated, shared presentation projection for one principal."""

    principal_id = _require_mobile_integration_principal(authorization)
    started = time.monotonic()
    experience = await home_experience_service.get(principal_id)
    payload = experience.as_dict()
    freshness_status = str(experience.source_freshness.get("status") or "UNAVAILABLE")
    etag = f'"{experience.revision}-{freshness_status}"'
    headers = {
        "ETag": etag,
        "Cache-Control": "private, no-cache",
        "Vary": "Authorization",
        "X-Jarvis-Home-Generated-At": experience.generated_at,
    }
    runtime_metrics.observe(
        "home_api_response_ms",
        (time.monotonic() - started) * 1000,
    )
    if request.headers.get("if-none-match", "").strip() == etag:
        return Response(status_code=304, headers=headers)
    return JSONResponse(payload, headers=headers)


async def _execute_frozen_home_action(
    *,
    principal_id: str,
    action_id: str,
    request_id: str,
) -> dict[str, object]:
    action = home_experience_service.resolve_action(principal_id, action_id)
    if action.kind != "TURN_OFF_EXACT_LIGHT_SET":
        raise ValueError("That Home action is not supported.")
    actor = UserContext(
        user_id=principal_id,
        user_key=principal_id,
        display_name=principal_id.title(),
        is_admin=False,
    )
    result = await ai.execute_frozen_home_entity_set(
        entity_ids=action.target_entity_ids,
        action="turn_off",
        conversation_id=f"usr:{principal_id}:home",
        actor=actor,
        request_id=request_id,
        allowed_domains=frozenset({"light"}),
    )
    status = str(result["outcome_status"])
    verified_count = int(result["verified_count"])
    failed_count = int(result["failed_count"])
    unknown_count = int(result["unknown_count"])
    if status == "VERIFIED":
        message = f"{verified_count} {'light' if verified_count == 1 else 'lights'} turned off."
    elif status == "PARTIAL":
        message = (
            f"{verified_count} turned off. "
            f"{failed_count + unknown_count} failed or could not be confirmed."
        )
    elif status == "UNKNOWN":
        message = "The light action could not be confirmed."
    else:
        message = "The displayed lights could not be turned off."
    return {
        "action_id": action.action_id,
        "revision": action.revision,
        "status": status,
        "verified": status == "VERIFIED",
        "requested_count": result["requested_count"],
        "verified_count": verified_count,
        "failed_count": failed_count,
        "unknown_count": unknown_count,
        "outcomes": result["outcomes"],
        "message": message,
    }


@app.post("/api/home/actions/{action_id:path}")
async def execute_home_action(
    action_id: str,
    body: HomeActionRequest,
    authorization: str | None = Header(default=None),
) -> dict[str, object]:
    principal_id = _require_mobile_integration_principal(authorization)
    try:
        return await _execute_frozen_home_action(
            principal_id=principal_id,
            action_id=action_id,
            request_id=body.request_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


# Jarvis v19 alpha9 Core-first vision intelligence
from app.vision_intelligence import engine as vision_engine
from app.vision_intelligence import router as vision_router

app.include_router(vision_router)
