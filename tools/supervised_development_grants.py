"""Bounded improvement grants in the existing protected broker journal.

This protocol is intentionally not registered on any production socket yet.
It cannot start a worker, activate Guardian, call a provider or publish a result.
The legacy protocols remain unchanged. Production adoption requires a reviewed
Guardian revocation epoch and task-lease adapter, sealed profile verifiers, and
independent result admission; absent those prerequisites this fails closed.
"""

from __future__ import annotations

import base64
import hashlib
import json
import re
import time
from typing import Any, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tools.autonomy_broker import Denied, Ledger, canonical, identifier, source_sha
from tools.supervised_development_profiles import CHECKS, profile_paths

DOMAIN = b"jarvis-bounded-improvement-grant-v1\n"
OPERATIONS = ["prepare", "code", "test", "independent_verify", "prepare_result"]
FIELDS = {
    "version",
    "action",
    "key_id",
    "request_id",
    "task_id",
    "improvement_id",
    "revision",
    "offer_sha256",
    "source_sha",
    "allowed_paths",
    "profile",
    "provider",
    "model",
    "max_calls",
    "max_input_tokens",
    "max_output_tokens",
    "max_cost_microusd",
    "deadline_seconds",
    "policy_sha256",
    "revocation_epoch",
    "expires_at",
    "operations",
    "destination",
    "signature",
}


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def verify_grant(body: dict[str, Any], keys: dict[str, bytes], *, now: int) -> dict[str, Any]:
    """Real enrolled-owner signature; never accept a legacy domain or UI flag."""
    if (
        not isinstance(body, dict)
        or set(body) != FIELDS
        or type(body.get("version")) is not int
        or body["version"] != 1
        or body.get("action") != "implement_improvement"
    ):
        raise Denied("improvement_grant_schema")
    for field in ("request_id", "task_id", "revocation_epoch"):
        identifier(body[field])
    source_sha(body["source_sha"])
    for field in ("offer_sha256", "policy_sha256", "key_id", "improvement_id"):
        if not isinstance(body[field], str) or not re.fullmatch(r"[0-9a-f]{64}", body[field]):
            raise Denied("improvement_grant_digest")
    limits = {
        "revision": (1, 1_000_000),
        "max_calls": (1, 4),
        "max_input_tokens": (1, 32768),
        "max_output_tokens": (1, 8192),
        "max_cost_microusd": (1, 1_000_000),
        "deadline_seconds": (1, 120),
        "expires_at": (now + 1, now + 86400),
    }
    if any(
        type(body[k]) is not int or not low <= body[k] <= high for k, (low, high) in limits.items()
    ):
        raise Denied("improvement_grant_limits")
    if (
        not profile_paths(body["profile"], body["allowed_paths"])
        or body["operations"] != OPERATIONS
        or body["destination"] != "protected_local_result"
        or body["provider"] != "openai"
        or not isinstance(body["model"], str)
        or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}", body["model"])
    ):
        raise Denied("improvement_grant_scope")
    encoded = keys.get(body["key_id"])
    if encoded is None or hashlib.sha256(encoded).hexdigest() != body["key_id"]:
        raise Denied("improvement_grant_key")
    signed = {k: v for k, v in body.items() if k != "signature"}
    try:
        verifier = serialization.load_der_public_key(encoded)
        if not isinstance(verifier, ec.EllipticCurvePublicKey) or not isinstance(
            verifier.curve, ec.SECP256R1
        ):
            raise ValueError
        if not isinstance(body["signature"], str) or len(body["signature"]) > 128:
            raise ValueError
        verifier.verify(
            base64.b64decode(body["signature"], validate=True),
            DOMAIN + canonical(signed),
            ec.ECDSA(hashes.SHA256()),
        )
    except (ValueError, TypeError, InvalidSignature):
        raise Denied("improvement_grant_signature") from None
    return signed


class ImprovementGrants:
    """Durable bounded authorization queue; never an execution engine.

    All adapters are supplied by trusted installation code, never request JSON.
    `offer` returns the exact unsigned reviewed grant (except owner key), after
    source, scope, pricing, budget, verifier and independent-review preflight.
    No offer means no actionable approval. Costs use integer micro-dollars;
    uncertain executions retain their full reservation, including after restart.
    """

    def __init__(
        self,
        ledger: Ledger,
        *,
        keys: dict[str, bytes],
        relay_uid: int,
        worker_uid: int,
        guardian: Callable[[], dict[str, Any]],
        offer: Callable[[str, int], dict[str, Any] | None],
        policy_sha256: str,
        budget_microusd: int,
        clock: Callable[[], float] = time.time,
    ):
        if (
            type(relay_uid) is not int
            or relay_uid < 1000
            or type(worker_uid) is not int
            or worker_uid < 1000
            or relay_uid == worker_uid
        ):
            raise Denied("improvement_identity_policy")
        if type(budget_microusd) is not int or not 0 <= budget_microusd <= 1_000_000:
            raise Denied("improvement_budget_policy")
        if not isinstance(policy_sha256, str) or not re.fullmatch(r"[0-9a-f]{64}", policy_sha256):
            raise Denied("improvement_policy")
        self.ledger, self.keys = ledger, dict(keys)
        self.relay_uid, self.worker_uid = relay_uid, worker_uid
        self.guardian, self.offer, self.clock = guardian, offer, clock
        self.policy, self.budget = policy_sha256, budget_microusd
        with ledger.db:
            ledger.db.execute("""CREATE TABLE IF NOT EXISTS improvement_grants (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE,
                improvement_id TEXT NOT NULL, revision INTEGER NOT NULL,
                body TEXT NOT NULL, fingerprint TEXT NOT NULL, state TEXT NOT NULL,
                reserved INTEGER NOT NULL, created INTEGER NOT NULL,
                UNIQUE(improvement_id, revision))""")

    def _state(self) -> dict[str, Any]:
        state = self.guardian()
        if (
            not isinstance(state, dict)
            or state.get("trusted") is not True
            or state.get("state") not in {"ACTIVE", "STOPPED"}
        ):
            raise Denied("improvement_guardian_untrusted")
        # Never infer an epoch from a legacy generation or mint one in relay code.
        identifier(state.get("revocation_epoch"))
        identifier(state.get("generation"))
        return state

    def approve(self, body: dict[str, Any], actor: int) -> dict[str, Any]:
        if actor != self.relay_uid or actor == self.worker_uid:
            raise Denied("improvement_grant_peer")
        signed = verify_grant(body, self.keys, now=int(self.clock()))
        fingerprint = digest(body)
        with self.ledger.db:
            self.ledger.db.execute("BEGIN IMMEDIATE")
            prior = self.ledger.db.execute(
                "SELECT fingerprint,state FROM improvement_grants WHERE id=?",
                (signed["request_id"],),
            ).fetchone()
            if prior:
                if prior[0] != fingerprint:
                    raise Denied("improvement_grant_replay_conflict")
                return {
                    "grant_id": signed["request_id"],
                    "state": self._effective_state(body, prior[1], self._state()),
                }
            state = self._state()
            if (
                signed["policy_sha256"] != self.policy
                or signed["revocation_epoch"] != state["revocation_epoch"]
            ):
                raise Denied("improvement_grant_revoked")
            expected = self.offer(signed["improvement_id"], signed["revision"])
            if expected is None or expected != {k: v for k, v in signed.items() if k != "key_id"}:
                raise Denied("improvement_offer_changed_or_unready")
            if self.ledger.db.execute(
                "SELECT 1 FROM improvement_grants WHERE task_id=? OR (improvement_id=? AND revision=?)",
                (signed["task_id"], signed["improvement_id"], signed["revision"]),
            ).fetchone():
                raise Denied("improvement_already_authorized")
            used = self.ledger.db.execute(
                "SELECT coalesce(sum(reserved),0) FROM improvement_grants"
            ).fetchone()[0]
            if used + signed["max_cost_microusd"] > self.budget:
                raise Denied("improvement_budget_exhausted")
            # Recheck after preflight; runtime lease admission rechecks again.
            if self._state()["revocation_epoch"] != signed["revocation_epoch"]:
                raise Denied("improvement_grant_revoked")
            self.ledger.db.execute(
                "INSERT INTO improvement_grants VALUES(?,?,?,?,?,?,'queued',?,?)",
                (
                    signed["request_id"],
                    signed["task_id"],
                    signed["improvement_id"],
                    signed["revision"],
                    canonical(body).decode(),
                    fingerprint,
                    signed["max_cost_microusd"],
                    int(self.clock()),
                ),
            )
            self.ledger.event(
                "accepted",
                signed["request_id"],
                actor,
                signed["task_id"],
                "implement_improvement",
                signed["source_sha"],
                fingerprint,
            )
        return {"grant_id": signed["request_id"], "state": "queued"}

    def _effective_state(self, body: dict[str, Any], status: str, state: dict[str, Any]) -> str:
        if (
            body["revocation_epoch"] != state["revocation_epoch"]
            or body["policy_sha256"] != self.policy
            or body["key_id"] not in self.keys
        ):
            return "revoked"
        if body["expires_at"] <= int(self.clock()):
            return "expired"
        return status

    def pending(self, *, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        """All proposals remain visible; no single pending item hides others."""
        if (
            type(limit) is not int
            or not 1 <= limit <= 100
            or type(offset) is not int
            or not 0 <= offset <= 100000
        ):
            raise Denied("improvement_page_limit")
        rows = self.ledger.db.execute(
            "SELECT body,state,fingerprint FROM improvement_grants ORDER BY created,id LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        state = self._state()
        items = []
        for raw, status, fingerprint in rows:
            body = json.loads(raw)
            if digest(body) != fingerprint:
                raise Denied("improvement_journal_integrity")
            status = self._effective_state(body, status, state)
            items.append(
                {
                    "grant_id": body["request_id"],
                    "task_id": body["task_id"],
                    "state": status,
                    "improvement_id": body["improvement_id"],
                    "revision": body["revision"],
                    "profile": body["profile"],
                    "required_checks": list(CHECKS[body["profile"]]),
                }
            )
        return items
