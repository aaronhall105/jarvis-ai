"""Bounded improvement grants in the existing protected broker journal.

The legacy protocols remain unchanged. Production use requires explicitly
provisioned Guardian task leases and trusted profile verifiers. Signature
verification and durable authority remain outside the coding worker.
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
MOBILE_DOMAIN = b"jarvis-bounded-improvement-grant-v2\n"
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


def validate_terms(body: dict[str, Any], *, now: int) -> None:
    """Shared unsigned offer validation; it grants no authority."""
    if (
        not isinstance(body, dict)
        or set(body)
        != (FIELDS - {"key_id", "signature"})
        | ({"verification_seconds"} if body.get("version") == 2 else set())
        or type(body.get("version")) is not int
        or body["version"] not in {1, 2}
        or body.get("action") != "implement_improvement"
    ):
        raise Denied("improvement_grant_schema")
    if body["version"] == 2:
        from tools.supervised_development_profiles import (
            MOBILE_PATHS,
            MAX_MOBILE_VERIFICATION_SECONDS,
        )

        if (
            not isinstance(body.get("profile"), str)
            or body["profile"] not in MOBILE_PATHS
            or type(body.get("verification_seconds")) is not int
            or not 1 <= body["verification_seconds"] <= MAX_MOBILE_VERIFICATION_SECONDS
        ):
            raise Denied("improvement_verification_allowance")
    for field in ("request_id", "task_id", "revocation_epoch"):
        identifier(body[field])
    source_sha(body["source_sha"])
    for field in ("offer_sha256", "policy_sha256", "improvement_id"):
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


def verify_grant(body: dict[str, Any], keys: dict[str, bytes], *, now: int) -> dict[str, Any]:
    """Real enrolled-owner signature; never accept a legacy domain or UI flag."""
    if not isinstance(body, dict) or set(body) != FIELDS | (
        {"verification_seconds"} if body.get("version") == 2 else set()
    ):
        raise Denied("improvement_grant_schema")
    validate_terms({k: v for k, v in body.items() if k not in {"key_id", "signature"}}, now=now)
    if not isinstance(body["key_id"], str) or not re.fullmatch(r"[0-9a-f]{64}", body["key_id"]):
        raise Denied("improvement_grant_key")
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
            (MOBILE_DOMAIN if body["version"] == 2 else DOMAIN) + canonical(signed),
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
        proposal: Callable[[str, int], dict[str, Any] | None] | None = None,
        initialize: bool = True,
    ):
        if (
            type(relay_uid) is not int
            or relay_uid < 1000
            or type(worker_uid) is not int
            # Guardian provisions a non-login system account, not an owner UID.
            # The installed adapter binds this value to that validated identity.
            or not 0 < worker_uid < 1000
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
        self.proposal = proposal
        self.policy, self.budget = policy_sha256, budget_microusd
        if not initialize:
            return  # Read-only admission view of the existing root-owned journal.
        with ledger.db:
            ledger.db.execute("""CREATE TABLE IF NOT EXISTS improvement_grants (
                id TEXT PRIMARY KEY, task_id TEXT NOT NULL UNIQUE,
                improvement_id TEXT NOT NULL, revision INTEGER NOT NULL,
                body TEXT NOT NULL, fingerprint TEXT NOT NULL, state TEXT NOT NULL,
                reserved INTEGER NOT NULL, created INTEGER NOT NULL,
                UNIQUE(improvement_id, revision))""")
            columns = {row[1] for row in ledger.db.execute("PRAGMA table_info(improvement_grants)")}
            if "next_attempt" not in columns:
                ledger.db.execute(
                    "ALTER TABLE improvement_grants ADD COLUMN next_attempt INTEGER NOT NULL DEFAULT 0"
                )
            for column in ("parameters", "lease", "result", "reason"):
                if column not in columns:
                    ledger.db.execute(f"ALTER TABLE improvement_grants ADD COLUMN {column} TEXT")

    def get_proposal(self, identifier: str, revision: int) -> dict[str, Any] | None:
        return self.proposal(identifier, revision) if self.proposal else None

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
                "INSERT INTO improvement_grants(id,task_id,improvement_id,revision,body,fingerprint,state,reserved,created) VALUES(?,?,?,?,?,?,'queued',?,?)",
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

    def original(self, grant_id: str) -> dict[str, Any]:
        identifier(grant_id)
        row = self.ledger.db.execute(
            "SELECT body,fingerprint FROM improvement_grants WHERE id=?", (grant_id,)
        ).fetchone()
        if row is None or digest(json.loads(row[0])) != row[1]:
            raise Denied("improvement_grant_missing_or_corrupt")
        body = json.loads(row[0])
        verify_grant(body, self.keys, now=int(self.clock()))
        if self._effective_state(body, "current", self._state()) != "current":
            raise Denied("improvement_grant_revoked")
        return body

    def next_queued(self) -> dict[str, Any] | None:
        """Failed/blocked proposals do not consume a slot; uncertain work is never replayed."""
        if self._state()["state"] != "STOPPED":
            return None
        if self.ledger.db.execute(
            "SELECT 1 FROM improvement_grants WHERE state IN ('preparing','running','verifying')"
        ).fetchone():
            return None
        for grant_id, state in self.ledger.db.execute(
            "SELECT id,state FROM improvement_grants WHERE state='queued' OR (state='blocked' AND parameters IS NULL AND next_attempt<=?) ORDER BY created,rowid LIMIT 100",
            (int(self.clock()),),
        ).fetchall():
            try:
                body = self.original(grant_id)
                if state == "blocked":
                    with self.ledger.db:
                        self.ledger.db.execute("BEGIN IMMEDIATE")
                        used = self.ledger.db.execute(
                            "SELECT COALESCE(SUM(reserved),0) FROM improvement_grants"
                        ).fetchone()[0]
                        if used + body["max_cost_microusd"] > self.budget:
                            continue
                        self.ledger.db.execute(
                            "UPDATE improvement_grants SET state='queued',reserved=? WHERE id=? AND state='blocked' AND parameters IS NULL",
                            (body["max_cost_microusd"], grant_id),
                        )
                return body
            except Denied:
                with self.ledger.db:
                    self.ledger.db.execute(
                        "UPDATE improvement_grants SET state='revoked' WHERE id=?", (grant_id,)
                    )
        return None

    def claim(self, grant_id: str, parameters: dict[str, Any], *, actor: int) -> dict[str, Any]:
        """Protected coordinator only; claiming is not yet worker admission."""
        if actor != 0:
            raise Denied("improvement_coordinator_peer")
        with self.ledger.db:
            self.ledger.db.execute("BEGIN IMMEDIATE")
            body = self.original(grant_id)
            row = self.ledger.db.execute(
                "SELECT state FROM improvement_grants WHERE id=?", (grant_id,)
            ).fetchone()
            if row[0] != "queued" or self._state()["state"] != "STOPPED":
                raise Denied("improvement_not_queued")
            if self.ledger.db.execute(
                "SELECT 1 FROM improvement_grants WHERE state IN ('preparing','running','verifying')"
            ).fetchone():
                raise Denied("improvement_worker_busy")
            validate_parameters(body, parameters)
            detail = (
                self.proposal(body["improvement_id"], body["revision"]) if self.proposal else None
            )
            if (
                not isinstance(detail, dict)
                or digest(detail) != body["offer_sha256"]
                or detail.get("goal") != parameters["goal"]
            ):
                raise Denied("improvement_goal_mismatch")
            expected = self.offer(body["improvement_id"], body["revision"])
            if expected != {k: v for k, v in body.items() if k not in {"key_id", "signature"}}:
                raise Denied("improvement_readiness_changed")
            self.ledger.db.execute(
                "UPDATE improvement_grants SET state='preparing',parameters=? WHERE id=?",
                (canonical(parameters).decode(), grant_id),
            )
        return body

    def bind_lease(self, grant_id: str, lease: dict[str, Any], *, actor: int) -> None:
        if actor != 0:
            raise Denied("improvement_coordinator_peer")
        with self.ledger.db:
            body = self.original(grant_id)
            expected = {"task_id": body["task_id"], "grant_sha256": digest(body)}
            if (
                lease != self._state()
                or lease.get("state") != "ACTIVE"
                or any(lease.get("task_lease", {}).get(k) != v for k, v in expected.items())
            ):
                raise Denied("improvement_lease_mismatch")
            changed = self.ledger.db.execute(
                "UPDATE improvement_grants SET state='running',lease=? WHERE id=? AND state='preparing'",
                (canonical(lease).decode(), grant_id),
            ).rowcount
            if changed != 1:
                raise Denied("improvement_lease_replay")

    def admit(self, request: dict[str, Any], *, actor: int) -> dict[str, Any]:
        if actor != self.worker_uid or actor == 0:
            raise Denied("improvement_worker_peer")
        approval_id = request.get("approval_id")
        if not isinstance(approval_id, str):
            raise Denied("improvement_admission_identity")
        body = self.original(approval_id)
        row = self.ledger.db.execute(
            "SELECT state,parameters,lease FROM improvement_grants WHERE id=?",
            (body["request_id"],),
        ).fetchone()
        if row[0] != "running" or row[2] is None:
            raise Denied("improvement_not_running")
        parameters, lease = json.loads(row[1]), json.loads(row[2])
        if lease != self._state() or lease["state"] != "ACTIVE":
            raise Denied("improvement_lease_revoked")
        expected = admission_request(body, parameters)
        if request != expected:
            raise Denied("improvement_admission_mismatch")
        return {
            **expected,
            "authority": "jarvis-autonomy-broker",
            "status": "approved",
            "approval_version": 3,
            "expires_at": min(body["expires_at"], lease["task_lease"]["expires_at"]),
            "guardian_generation": lease["generation"],
        }

    def finish(
        self, grant_id: str, *, actor: int, state: str, result: dict[str, Any] | None = None
    ) -> None:
        """Only after the task is proven stopped. Full spend remains reserved."""
        if actor != 0 or state not in {
            "failed",
            "blocked",
            "reconciliation_required",
            "ready_for_release",
        }:
            raise Denied("improvement_completion_policy")
        current = self._state()
        if current["state"] != "STOPPED":
            raise Denied("improvement_completion_not_stopped")
        with self.ledger.db:
            row = self.ledger.db.execute(
                "SELECT state,body FROM improvement_grants WHERE id=?", (grant_id,)
            ).fetchone()
            if row is None or row[0] not in {"queued", "preparing", "running", "verifying"}:
                raise Denied("improvement_completion_replay")
            body = json.loads(row[1])
            if state == "ready_for_release":
                if (
                    body["revocation_epoch"] != current["revocation_epoch"]
                    or not isinstance(result, dict)
                    or result.get("state") != "REVIEW_REQUIRED"
                    or result.get("id") != body["task_id"]
                    or result.get("evidence", {}).get("independent_review", {}).get("verified")
                    is not True
                ):
                    raise Denied("improvement_result_unverified")
            self.ledger.db.execute(
                "UPDATE improvement_grants SET state=?,result=? WHERE id=?",
                (state, canonical(result).decode() if result else None, grant_id),
            )
            if state == "blocked" and row[0] == "queued":
                # No claim, lease or admission ever existed. Release only this
                # provably unspent reservation; uncertain attempts retain theirs.
                self.ledger.db.execute(
                    "UPDATE improvement_grants SET reserved=0,next_attempt=? WHERE id=?",
                    (int(self.clock()) + 300, grant_id),
                )
            self.ledger.event(
                "completed" if state == "ready_for_release" else "uncertain",
                grant_id,
                actor,
                body["task_id"],
                "improvement_result",
                body["source_sha"],
                digest(result),
            )

    def recover(self, *, actor: int, quiescent: bool) -> None:
        """Proven stopped processes free the slot; uncertain effects/spend stay reserved."""
        if actor != 0 or quiescent is not True or self._state()["state"] != "STOPPED":
            raise Denied("improvement_recovery_not_quiescent")
        with self.ledger.db:
            self.ledger.db.execute(
                "UPDATE improvement_grants SET state='reconciliation_required' WHERE state IN ('preparing','running','verifying')"
            )

    def _effective_state(self, body: dict[str, Any], status: str, state: dict[str, Any]) -> str:
        if status in {"ready_for_release", "failed"}:
            return status  # Historical results confer no continuing execution authority.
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
            "SELECT body,state,fingerprint FROM improvement_grants ORDER BY created,rowid LIMIT ? OFFSET ?",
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
                    "title": (
                        self.get_proposal(body["improvement_id"], body["revision"]) or {}
                    ).get("title", "Improvement"),
                }
            )
        return items


def validate_parameters(body: dict[str, Any], parameters: dict[str, Any]) -> None:
    expected = {
        "base_sha": body["source_sha"],
        "allowed_paths": sorted(body["allowed_paths"]),
        "provider": body["provider"],
        "model": body["model"],
        "max_calls": body["max_calls"],
        "max_cost_usd": body["max_cost_microusd"] / 1_000_000,
        "deadline_seconds": body["deadline_seconds"],
        "profile": body["profile"],
        "grant_sha256": digest(body),
        "max_input_tokens": body["max_input_tokens"],
        "max_output_tokens": body["max_output_tokens"],
    }
    if body.get("version") == 2:
        expected["verification_seconds"] = body["verification_seconds"]
    if (
        set(parameters) != set(expected) | {"goal"}
        or any(parameters[k] != v for k, v in expected.items())
        or not isinstance(parameters["goal"], str)
        or not 3 <= len(parameters["goal"]) <= 2000
    ):
        raise Denied("improvement_parameters_mismatch")


def admission_request(body: dict[str, Any], parameters: dict[str, Any]) -> dict[str, Any]:
    validate_parameters(body, parameters)
    return {
        "task_id": body["task_id"],
        "approval_id": body["request_id"],
        "source_sha": body["source_sha"],
        "parameters_sha256": digest(parameters),
        **{k: v for k, v in parameters.items() if k not in {"base_sha", "goal"}},
    }
