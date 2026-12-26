"""Isolated conversational memory integration regression test."""

import __future__
import ast
import asyncio
import importlib
import secrets
import sys
import tempfile
import uuid

from pathlib import Path
from types import SimpleNamespace as NS

import httpx
from fastapi import FastAPI

from app.memory_engine import MemoryEngine
from app.personal_memory_service import PersonalMemoryService
from app.personal_memory_api import create_personal_memory_router
from app.personal_request_auth import (
    PersonalRequestVerifier,
    sign_request,
)
from app.personal_replay_store import PersonalReplayStore
from app.identity_policy import Permission

ROOT = Path("/development")
BASE = ROOT / ("home_assistant/custom_components/jarvis_intelligence")

sys.path.insert(0, str(BASE))

auth = importlib.import_module("memory_authorisation")
pending = importlib.import_module("pending_memory")
metadata = importlib.import_module("memory_metadata")
candidates = importlib.import_module("memory_candidates")
equivalence = importlib.import_module("memory_equivalence")
context_registry = importlib.import_module("context_registry")
memory_context = importlib.import_module("memory_context")


class ContextVariable:
    def __init__(self):
        self.value = None

    def get(self):
        return self.value


class UserContent:
    role = "user"

    def __init__(self, content):
        self.content = content


class AssistantContent:
    role = "assistant"
    tool_calls = None

    def __init__(self, content):
        self.content = content


class ToolResultContent:
    def __init__(self, name, result):
        self.tool_name = name
        self.result = result


class ToolResult:
    def __init__(self, data, error=False):
        self.data = data
        self.error = error


class Session:
    def __init__(self, account):
        self.user_id = account
        self.conversation_id = uuid.uuid4().hex
        self.in_use = 1
        self.callbacks = []

    def async_on_cleanup(self, callback):
        self.callbacks.append(callback)


class PersonalMemoryError(Exception):
    pass


class Client:
    """Test transport using the real signed backend API."""

    def __init__(self, http, secret, bindings):
        self.http = http
        self.secret = secret
        self.bindings = bindings

    def account_allowed(self, account):
        return account in self.bindings

    async def call(self, account, operation, payload):
        if account not in self.bindings:
            raise PersonalMemoryError("Unknown account")

        envelope = sign_request(
            self.secret,
            self.bindings[account],
            "memory." + operation,
            payload,
        )

        response = await self.http.post(
            "/api/personal/v1/memory/" + operation,
            json=envelope,
        )

        if response.status_code != 200:
            raise PersonalMemoryError(str(response.status_code))

        return response.json()

    @staticmethod
    def _validate_record(record):
        assert type(record["id"]) is int
        assert record["updated_at"]
        return record

    async def search(self, account, query, limit=5):
        return await self.call(
            account,
            "search",
            {"query": query, "limit": limit},
        )

    async def contextual_search(self, account, query):
        return await self.call(account, "context", {"query": query})

    async def list_memories(self, account, limit=20, before_id=None):
        payload = {"limit": limit}

        if before_id is not None:
            payload["before_id"] = before_id

        return await self.call(account, "list", payload)

    async def find_exact(self, account, subject, category=None):
        payload = {"subject": subject}

        if category is not None:
            payload["category"] = category

        return await self.call(account, "exact", payload)

    async def save(self, account, category, subject, content):
        return await self.call(
            account,
            "save",
            {
                "category": category,
                "subject": subject,
                "content": content,
            },
        )

    async def update(
        self,
        account,
        memory_id,
        expected_updated_at,
        content,
    ):
        return await self.call(
            account,
            "update",
            {
                "memory_id": memory_id,
                "expected_updated_at": expected_updated_at,
                "content": content,
            },
        )

    async def retire(
        self,
        account,
        memory_id,
        expected_updated_at,
    ):
        return await self.call(
            account,
            "retire",
            {
                "memory_id": memory_id,
                "expected_updated_at": expected_updated_at,
            },
        )


async def main():
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        secret = secrets.token_bytes(32)

        account = "1" * 32
        other = "2" * 32

        subject = "a" * 32
        other_subject = "b" * 32

        verifier = PersonalRequestVerifier(
            secret,
            {
                subject: "aaron",
                other_subject: "amber",
            },
            {
                subject: frozenset(
                    {
                        Permission.MEMORY_READ,
                        Permission.MEMORY_WRITE,
                    }
                ),
                other_subject: frozenset(
                    {
                        Permission.MEMORY_READ,
                    }
                ),
            },
            replay_store=PersonalReplayStore(root / "replay.db"),
        )

        engine = MemoryEngine(root / "memory.db")

        app = FastAPI()

        app.include_router(
            create_personal_memory_router(
                PersonalMemoryService(engine),
                verifier,
            )
        )

        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://isolated",
        ) as http:
            client = Client(
                http,
                secret,
                {
                    account: subject,
                    other: other_subject,
                },
            )

            session = Session(account)

            current_session = ContextVariable()
            current_session.value = session

            current_chat_log = ContextVariable()

            async def get_user(user_id):
                return NS(
                    id=user_id,
                    is_active=True,
                    system_generated=False,
                )

            hass = NS(
                auth=NS(async_get_user=get_user),
                data={
                    "jarvis_intelligence": {
                        "memory_client": client,
                        "memory_write_enabled": True,
                        "context_registry": context_registry.ContextRetrievalRegistry(),
                    },
                    "chat_session": {
                        session.conversation_id: session,
                    },
                },
            )

            namespace = {
                "llm": NS(
                    Tool=object,
                    ToolResult=ToolResult,
                    ToolAnnotations=lambda **kw: NS(**kw),
                ),
                "probatio": NS(Schema=lambda value: value),
                "DOMAIN": "jarvis_intelligence",
                "DATA_CHAT_SESSION": "chat_session",
                "current_session": current_session,
                "current_chat_log": current_chat_log,
                "UserContent": UserContent,
                "AssistantContent": AssistantContent,
                "ToolResultContent": ToolResultContent,
                "PersonalMemoryError": PersonalMemoryError,
                "PendingMemoryRegistry": pending.PendingMemoryRegistry,
                "extract_memory_candidate": candidates.extract_memory_candidate,
                "equivalent_memory": equivalence.equivalent_memory,
                "normalise_memory_metadata": metadata.normalise_memory_metadata,
            }

            for name in (
                "get_current_user_request",
                "get_current_memory_request",
                "MemoryWriteRegistry",
                "memory_confirmation_prompt",
                "verify_natural_confirmation",
                "classify_memory_confirmation",
            ):
                namespace[name] = getattr(auth, name)

            tree = ast.parse((BASE / "llm_api.py").read_text())

            namespace["plan_context_retrieval"] = memory_context.plan_context_retrieval

            for node in ast.walk(tree):
                if isinstance(node, ast.AsyncFunctionDef):
                    node.body = [
                        item
                        for item in node.body
                        if not (
                            isinstance(item, ast.ImportFrom)
                            and item.module == "memory_context"
                            and item.level == 1
                        )
                    ]

            names = {
                "authorised_memory_account",
                "prepare_memory_mutation",
                "PersonalMemoryRememberTool",
                "PersonalMemorySuggestTool",
                "PersonalMemoryConfirmTool",
                "PersonalMemoryCancelTool",
                "PersonalMemoryListTool",
                "PersonalMemoryUpdateTool",
                "PersonalMemoryRetireTool",
                "PersonalMemoryContextTool",
            }

            nodes = [node for node in tree.body if getattr(node, "name", None) in names]

            assert len(nodes) == len(names)

            exec(
                compile(
                    ast.Module(
                        body=nodes,
                        type_ignores=[],
                    ),
                    "<native-tools>",
                    "exec",
                    flags=__future__.annotations.compiler_flag,
                    dont_inherit=True,
                ),
                namespace,
            )

            log = NS(
                conversation_id=session.conversation_id,
                turn_active=True,
                content=[NS(role="system")],
            )

            current_chat_log.value = log

            def turn(text):
                context = NS(
                    platform="openai_conversation",
                    context=NS(
                        id=uuid.uuid4().hex,
                        user_id=account,
                        parent_id=None,
                    ),
                )

                log.turn_start = len(log.content)
                log.content.append(UserContent(text))
                log.llm_input_provided_index = len(log.content)
                log.llm_api = NS(llm_context=context)

                return context

            async def invoke(name, args, context):
                tool = namespace[name]()

                return await tool.async_call(
                    hass,
                    NS(tool_args=args),
                    context,
                )

            def present(tool_name, proposal):
                assert not proposal.error, proposal.data
                assert proposal.data["saved"] is False

                log.content.extend(
                    [
                        ToolResultContent(tool_name, proposal),
                        AssistantContent(proposal.data["confirmation_prompt"]),
                    ]
                )

            proposal = await invoke(
                "PersonalMemoryRememberTool",
                {
                    "category": "preference",
                    "subject": "Favourite colour",
                },
                turn("Rember my favourite colour is purple"),
            )

            present(
                "jarvis_personal_memory_remember",
                proposal,
            )

            assert (await client.list_memories(account))["count"] == 0

            print("PASS: Proposal does not save prematurely")

            result = await invoke(
                "PersonalMemoryConfirmTool",
                {},
                turn("Yes"),
            )

            assert not result.error, result.data
            assert result.data["saved"] is True

            memory_id = result.data["memory"]["id"]

            print("PASS: Misspelling and simple Yes confirmation")

            proposal = await invoke(
                "PersonalMemoryUpdateTool",
                {"memory_id": memory_id},
                turn("Change my favourite colour to green"),
            )

            present(
                "jarvis_personal_memory_update",
                proposal,
            )

            result = await invoke(
                "PersonalMemoryConfirmTool",
                {},
                turn("Go ahead"),
            )

            assert not result.error, result.data
            assert result.data["updated"] is True
            assert result.data["memory"]["id"] == memory_id

            print("PASS: Conversational correction")

            result = await invoke(
                "PersonalMemoryListTool",
                {},
                turn("What do you remember about me?"),
            )

            assert not result.error, result.data
            assert result.data["count"] == 1
            assert result.data["memories"][0]["content"] == "green"

            print("PASS: Conversational memory listing")

            proposal = await invoke(
                "PersonalMemoryRetireTool",
                {"memory_id": memory_id},
                turn("Forget my favourite colour"),
            )

            present(
                "jarvis_personal_memory_retire",
                proposal,
            )

            result = await invoke(
                "PersonalMemoryCancelTool",
                {},
                turn("No"),
            )

            assert result.data["cancelled"] is True
            assert (await client.list_memories(account))["count"] == 1

            print("PASS: Natural cancellation preserves memory")

            proposal = await invoke(
                "PersonalMemoryRetireTool",
                {"memory_id": memory_id},
                turn("Forget my favourite colour"),
            )

            present(
                "jarvis_personal_memory_retire",
                proposal,
            )

            confirmation = turn("Yes")

            results = await asyncio.gather(
                *[
                    invoke(
                        "PersonalMemoryConfirmTool",
                        {},
                        confirmation,
                    )
                    for _ in range(20)
                ]
            )

            assert sum(result.data.get("retired") is True for result in results) == 1

            print("PASS: Exactly one concurrent retirement")

            assert (await client.list_memories(account))["count"] == 0

            assert not (await client.search(account, "favourite colour"))["memories"]

            print("PASS: Retired memory excluded from recall")

            assert (await client.list_memories(other))["count"] == 0

            print("PASS: Account isolation preserved")

            history = await engine.history(memory_id, owner_key="aaron")

            assert len(history) >= 2

            print("PASS: Revision history retained")

            proposal = await invoke(
                "PersonalMemorySuggestTool",
                {},
                turn("My favourite food is pizza"),
            )

            present(
                "jarvis_personal_memory_suggest",
                proposal,
            )

            assert (await client.list_memories(account))["count"] == 0

            print("PASS: Automatic suggestion requires consent")

            result = await invoke(
                "PersonalMemoryConfirmTool",
                {},
                turn("Yes"),
            )

            assert not result.error, result.data
            assert result.data["saved"] is True

            print("PASS: Confirmed automatic memory saved")

            result = await invoke(
                "PersonalMemorySuggestTool",
                {},
                turn("My favourite food is pizza"),
            )

            assert not result.error, result.data
            assert result.data["already_known"] is True

            print("PASS: Duplicate suggestion suppressed")

            for wording in (
                "Pizza is my favourite food",
                "My favorite food is pizza",
                "Pizza is my favorite food",
            ):
                result = await invoke(
                    "PersonalMemorySuggestTool",
                    {},
                    turn(wording),
                )

                assert not result.error, result.data
                assert result.data["already_known"] is True
                assert result.data["saved"] is False

            print("PASS: Equivalent wording suppressed")

            proposal = await invoke(
                "PersonalMemorySuggestTool",
                {},
                turn("My favourite food is pasta"),
            )

            present(
                "jarvis_personal_memory_suggest",
                proposal,
            )

            assert proposal.data["operation"] == "update"

            rows = await client.list_memories(account)

            assert rows["memories"][0]["content"] == ("My favourite food is pizza")

            print("PASS: Conflicting information requires consent")

            result = await invoke(
                "PersonalMemoryConfirmTool",
                {},
                turn("Yes"),
            )

            assert not result.error, result.data
            assert result.data["updated"] is True

            rows = await client.list_memories(account)

            assert rows["count"] == 1
            assert rows["memories"][0]["content"] == ("My favourite food is pasta")

            print("PASS: Confirmed automatic memory correction")

            result = await invoke(
                "PersonalMemorySuggestTool",
                {},
                turn("I am tired today"),
            )

            assert not result.error, result.data
            assert result.data["suggested"] is False

            print("PASS: Temporary information not suggested")

            # Expand the isolated database beyond the old limit.
            initial = await client.list_memories(account)

            assert initial["count"] == 1

            expected_ids = {row["id"] for row in initial["memories"]}

            for index in range(64):
                result = await client.save(
                    account,
                    "general",
                    f"Pagination test {index}",
                    f"Synthetic memory number {index}",
                )

                assert result["success"] is True
                expected_ids.add(result["memory"]["id"])

            assert len(expected_ids) == 65

            print("PASS: Created 65-record test collection")

            received = []
            sizes = []
            cursor = 0

            for _ in range(10):
                result = await invoke(
                    "PersonalMemoryListTool",
                    {"before_id": cursor},
                    turn("Review my saved memories"),
                )

                assert not result.error, result.data

                page = result.data
                rows = page["memories"]

                sizes.append(len(rows))
                received.extend(row["id"] for row in rows)

                if not page["has_more"]:
                    assert page["next_cursor"] is None
                    break

                next_cursor = page["next_cursor"]

                assert next_cursor == rows[-1]["id"]
                assert cursor == 0 or next_cursor < cursor

                cursor = next_cursor
            else:
                raise AssertionError("Pagination did not terminate")

            assert sizes == [20, 20, 20, 5], sizes
            assert len(received) == 65
            assert set(received) == expected_ids
            assert received == sorted(expected_ids, reverse=True)

            print("PASS: Conversational pagination retrieves 65/65")

            result = await invoke(
                "PersonalMemorySuggestTool",
                {},
                turn("Pasta is my favorite food"),
            )

            assert not result.error, result.data
            assert result.data["already_known"] is True

            print("PASS: Duplicate detected beyond first page")

            proposal = await invoke(
                "PersonalMemorySuggestTool",
                {},
                turn("My favourite food is curry"),
            )

            assert not proposal.error, proposal.data
            assert proposal.data["operation"] == "update"
            assert proposal.data["saved"] is False

            present(
                "jarvis_personal_memory_suggest",
                proposal,
            )

            result = await invoke(
                "PersonalMemoryConfirmTool",
                {},
                turn("Yes"),
            )

            assert not result.error, result.data
            assert result.data["updated"] is True

            matches = await client.find_exact(
                account,
                "Favourite food",
                category="preference",
            )

            assert matches["count"] == 1
            assert matches["memories"][0]["content"] == ("My favourite food is curry")

            print("PASS: Correction beyond first page")

            for invalid in (-1, True, "20", 2**63):
                result = await invoke(
                    "PersonalMemoryListTool",
                    {"before_id": invalid},
                    turn("Review my memories"),
                )

                assert result.error

            print("PASS: Invalid conversational cursors rejected")

            other_page = await client.list_memories(other)

            assert not ({row["id"] for row in other_page["memories"]} & expected_ids)

            print("PASS: Large collection account isolation")

            print("ALL V0.6.1 INTEGRATION TESTS PASSED")

            hardware = await client.save(
                account,
                "general",
                "Server hardware",
                "Intel processor and 32 GB RAM",
            )

            hardware_id = hardware["memory"]["id"]

            context = turn("How can I improve my server?")

            result = await invoke("PersonalMemoryContextTool", {}, context)

            assert not result.error, result.data

            assert hardware_id in {row["id"] for row in result.data["memories"]}

            print("PASS: Native contextual hardware retrieval")

            result = await invoke("PersonalMemoryContextTool", {}, context)

            assert not result.error
            assert result.data["count"] == 0
            assert result.data["already_retrieved"] is True

            print("PASS: Repeated contextual retrieval suppressed")

            result = await invoke(
                "PersonalMemoryContextTool",
                {},
                turn("Recommend something for dinner"),
            )

            assert not result.error, result.data

            assert any(
                row["content"] == "My favourite food is curry" for row in result.data["memories"]
            )

            assert hardware_id not in {row["id"] for row in result.data["memories"]}

            print("PASS: Relevant food context selected")

            result = await invoke(
                "PersonalMemoryContextTool",
                {},
                turn("What is the capital of France?"),
            )

            assert not result.error
            assert result.data["count"] == 0

            print("PASS: General knowledge context suppressed")

            result = await invoke(
                "PersonalMemoryContextTool",
                {"query": "server hardware"},
                turn("What is the capital of France?"),
            )

            assert result.error

            print("PASS: Model-supplied query rejected")

            result = await invoke(
                "PersonalMemoryContextTool",
                {"owner": other},
                turn("How can I improve my server?"),
            )

            assert result.error

            print("PASS: Model-supplied account rejected")

            result = await invoke(
                "PersonalMemoryContextTool",
                {},
                turn("What is my server password?"),
            )

            assert not result.error
            assert result.data["count"] == 0

            print("PASS: Credential request suppressed")

            result = await client.contextual_search(
                other,
                "How can I improve my server?",
            )

            assert hardware_id not in {row["id"] for row in result["memories"]}

            print("PASS: Signed endpoint account isolation")

            context = turn("How can I improve my server?")

            log.content.append(UserContent("Injected additional request"))

            result = await invoke("PersonalMemoryContextTool", {}, context)

            assert result.error

            print("PASS: Injected user message rejected")

            context = turn("How can I improve my server?")
            context.context.parent_id = "synthetic-parent"

            result = await invoke("PersonalMemoryContextTool", {}, context)

            assert result.error

            print("PASS: Delegated context rejected")

            print("ALL 10 NATIVE CONTEXTUAL TESTS PASSED")

            original_search = client.contextual_search
            original_get_user = hass.auth.async_get_user

            async def revoked_user(user_id):
                return NS(
                    id=user_id,
                    is_active=False,
                    system_generated=False,
                )

            async def revoke_during_search(account_id, query):
                result = await original_search(account_id, query)
                hass.auth.async_get_user = revoked_user
                return result

            client.contextual_search = revoke_during_search

            try:
                result = await invoke(
                    "PersonalMemoryContextTool",
                    {},
                    turn("How can I improve my server?"),
                )

                assert result.error
                assert not result.data.get("memories")

                print("PASS: Account revocation during retrieval")

            finally:
                client.contextual_search = original_search
                hass.auth.async_get_user = original_get_user

            async def end_session_during_search(account_id, query):
                result = await original_search(account_id, query)
                session.in_use = 0
                return result

            client.contextual_search = end_session_during_search

            try:
                result = await invoke(
                    "PersonalMemoryContextTool",
                    {},
                    turn("How can I improve my server?"),
                )

                assert result.error
                assert not result.data.get("memories")

                print("PASS: Session termination during retrieval")

            finally:
                client.contextual_search = original_search
                session.in_use = 1

            async def unavailable(account_id, query):
                raise PersonalMemoryError("Synthetic service outage")

            client.contextual_search = unavailable

            try:
                result = await invoke(
                    "PersonalMemoryContextTool",
                    {},
                    turn("How can I improve my server?"),
                )

                assert result.error
                assert not result.data.get("memories")

                print("PASS: Backend outage handled safely")

            finally:
                client.contextual_search = original_search

            print("ALL 3 CONTEXTUAL AUTHORISATION TESTS PASSED")


if __name__ == "__main__":
    asyncio.run(main())
