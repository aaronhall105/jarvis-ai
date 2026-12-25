"""Temporary personal memory proposals."""

import secrets
import threading
import time

from dataclasses import dataclass


@dataclass(frozen=True)
class PendingMemory:
    proposal_id: str
    account: str
    conversation_id: str
    turn_id: str
    category: str
    subject: str
    content: str
    expires_at: float
    operation: str = "save"
    memory_id: int | None = None
    expected_updated_at: str | None = None
    previous_content: str | None = None


class PendingMemoryRegistry:

    def __init__(self, ttl=120, capacity=100):
        self._ttl = ttl
        self._capacity = capacity
        self._lock = threading.Lock()
        self._pending = {}

    def _cleanup(self, now):
        expired = [
            key
            for key, value in self._pending.items()
            if value.expires_at <= now
        ]

        for key in expired:
            del self._pending[key]

    def create(
        self,
        account,
        conversation_id,
        turn_id,
        category,
        subject,
        content,
        *,
        operation="save",
        memory_id=None,
        expected_updated_at=None,
        previous_content=None,
    ):
        if operation not in {"save", "update", "retire"}:
            raise ValueError("Invalid memory operation")

        if operation == "save":
            if any(
                value is not None
                for value in (
                    memory_id,
                    expected_updated_at,
                    previous_content,
                )
            ):
                raise ValueError("Unexpected mutation target")
        else:
            if type(memory_id) is not int or memory_id <= 0:
                raise ValueError("Invalid memory identifier")

            if (
                not isinstance(expected_updated_at, str)
                or not expected_updated_at.strip()
                or len(expected_updated_at) > 64
            ):
                raise ValueError("Invalid memory revision")

            if (
                not isinstance(previous_content, str)
                or not previous_content.strip()
                or len(previous_content) > 2000
            ):
                raise ValueError("Invalid previous memory")

            if operation == "retire" and content != previous_content:
                raise ValueError("Retirement content mismatch")

        if not all(
            isinstance(value, str) and value.strip()
            for value in (
                account,
                conversation_id,
                turn_id,
                category,
                subject,
                content,
            )
        ):
            raise ValueError("Invalid memory proposal")

        if (
            len(category) > 50
            or len(subject) > 150
            or len(content) > 2000
        ):
            raise ValueError("Memory proposal exceeds limits")

        with self._lock:
            now = time.monotonic()
            self._cleanup(now)

            key = (account, conversation_id)

            if key in self._pending:
                raise ValueError(
                    "An existing memory proposal must "
                    "be confirmed or cancelled first"
                )

            if (
                key not in self._pending
                and len(self._pending) >= self._capacity
            ):
                raise ValueError("Memory proposal capacity reached")

            proposal = PendingMemory(
                proposal_id=secrets.token_hex(16),
                account=account,
                conversation_id=conversation_id,
                turn_id=turn_id,
                category=category,
                subject=subject,
                content=content,
                expires_at=now + self._ttl,
                operation=operation,
                memory_id=memory_id,
                expected_updated_at=expected_updated_at,
                previous_content=previous_content,
            )

            self._pending[key] = proposal

            return proposal

    def get(self, account, conversation_id):
        with self._lock:
            self._cleanup(time.monotonic())

            return self._pending.get(
                (account, conversation_id)
            )

    def consume(
        self,
        account,
        conversation_id,
        proposal_id,
        confirmation_turn,
    ):
        with self._lock:
            self._cleanup(time.monotonic())

            key = (account, conversation_id)
            proposal = self._pending.get(key)

            if proposal is None:
                return None

            if proposal.proposal_id != proposal_id:
                return None

            if (
                not confirmation_turn
                or confirmation_turn == proposal.turn_id
            ):
                return None

            del self._pending[key]

            return proposal

    def cancel(self, account, conversation_id):
        with self._lock:
            return self._pending.pop(
                (account, conversation_id),
                None,
            ) is not None
