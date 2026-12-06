"""Trusted offer preparation and read model in the existing broker journal.

Findings remain evidence, not authority. Only a fixed protected scope/readiness
adapter can turn a finding or Core candidate into a feasible bounded offer.
GET/status never creates tasks, reserves spending, calls models or refreshes offers.
"""

from __future__ import annotations

import json
import re
import time
import uuid
from typing import Any, Callable

from tools.autonomy_broker import Denied, Ledger, canonical
from tools.supervised_development_grants import (
    ImprovementGrants,
    OPERATIONS,
    digest,
    validate_terms,
)
from tools.supervised_development_profiles import profile_paths


class ImprovementOffers:
    def __init__(
        self,
        ledger: Ledger,
        *,
        guardian: Callable,
        policy_sha256: str,
        prepare: Callable[[dict[str, Any]], dict[str, Any] | None],
        clock: Callable = time.time,
    ):
        self.ledger, self.guardian, self.policy = ledger, guardian, policy_sha256
        self.prepare, self.clock = prepare, clock
        with ledger.db:
            ledger.db.execute("""CREATE TABLE IF NOT EXISTS improvement_offers (
                id TEXT NOT NULL, revision INTEGER NOT NULL, detail TEXT NOT NULL,
                request TEXT, status TEXT NOT NULL, reason TEXT NOT NULL,
                created INTEGER NOT NULL, PRIMARY KEY(id,revision))""")

    def refresh(self, candidates: list[dict[str, Any]]) -> None:
        """Scheduled bounded preparation, independent of pending/running approvals."""
        for candidate in candidates[:50]:
            identifier, revision = candidate.get("id"), candidate.get("revision")
            if (
                not isinstance(identifier, str)
                or not re.fullmatch(r"[0-9a-f]{64}", identifier)
                or type(revision) is not int
                or not 1 <= revision <= 1_000_000
            ):
                continue
            existing = self.ledger.db.execute(
                "SELECT request FROM improvement_offers WHERE id=? AND revision=?",
                (identifier, revision),
            ).fetchone()
            if existing and existing[0] and self.request(identifier, revision) is not None:
                continue
            # Never replace an approved offer even if it later becomes stale.
            if (
                self.ledger.db.execute(
                    "SELECT 1 FROM sqlite_master WHERE name='improvement_grants'"
                ).fetchone()
                and self.ledger.db.execute(
                    "SELECT 1 FROM improvement_grants WHERE improvement_id=? AND revision=?",
                    (identifier, revision),
                ).fetchone()
            ):
                continue
            try:
                prepared = self.prepare(candidate)
                if prepared is None:
                    continue  # Remains visible in discovery; no fake executable suggestion.
                detail, limits = prepared["detail"], prepared["limits"]
                if (
                    not isinstance(detail, dict)
                    or set(detail) != {"title", "benefit", "goal", "acceptance"}
                    or any(
                        not isinstance(detail[k], str) or not 3 <= len(detail[k]) <= 2000
                        for k in ("title", "benefit", "goal")
                    )
                    or not isinstance(detail["acceptance"], list)
                    or not 1 <= len(detail["acceptance"]) <= 8
                    or any(
                        not isinstance(c, str) or not 3 <= len(c) <= 400
                        for c in detail["acceptance"]
                    )
                    or not profile_paths(prepared["profile"], prepared["allowed_paths"])
                    or not re.fullmatch(r"[0-9a-f]{40}", prepared["source_sha"])
                ):
                    raise Denied("improvement_offer_invalid")
                if (
                    set(limits)
                    != {
                        "provider",
                        "model",
                        "max_calls",
                        "max_input_tokens",
                        "max_output_tokens",
                        "max_cost_microusd",
                        "deadline_seconds",
                    }
                    | ({"verification_seconds"} if "verification_seconds" in limits else set())
                    or limits["provider"] != "openai"
                    or prepared.get("ready") is not True
                ):
                    raise Denied("improvement_offer_not_ready")
                state = self.guardian()
                epoch = state.get("revocation_epoch")
                if state.get("trusted") is not True or str(uuid.UUID(epoch)) != epoch:
                    raise Denied("improvement_guardian_unready")
                request = {
                    "version": 2 if "verification_seconds" in limits else 1,
                    "action": "implement_improvement",
                    "request_id": str(uuid.uuid4()),
                    "task_id": str(uuid.uuid4()),
                    "improvement_id": identifier,
                    "revision": revision,
                    "offer_sha256": digest(detail),
                    "source_sha": prepared["source_sha"],
                    "allowed_paths": sorted(prepared["allowed_paths"]),
                    "profile": prepared["profile"],
                    **limits,
                    "policy_sha256": self.policy,
                    "revocation_epoch": epoch,
                    "expires_at": int(self.clock()) + 86400,
                    "operations": list(OPERATIONS),
                    "destination": "protected_local_result",
                }
                validate_terms(request, now=int(self.clock()))
                with self.ledger.db:
                    self.ledger.db.execute(
                        "INSERT INTO improvement_offers VALUES(?,?,?,?,'ready','',?) ON CONFLICT(id,revision) DO UPDATE SET detail=excluded.detail,request=excluded.request,status=excluded.status,reason='',created=excluded.created",
                        (
                            identifier,
                            revision,
                            canonical(detail).decode(),
                            canonical(request).decode(),
                            int(self.clock()),
                        ),
                    )
            except (Denied, ValueError, TypeError, KeyError, OSError):
                # One bad or unsupported candidate cannot block unrelated preparation.
                continue

    def request(self, identifier: str, revision: int) -> dict[str, Any] | None:
        row = self.ledger.db.execute(
            "SELECT request FROM improvement_offers WHERE id=? AND revision=? AND status='ready'",
            (identifier, revision),
        ).fetchone()
        if row is None or row[0] is None:
            return None
        request = json.loads(row[0])
        state = self.guardian()
        if (
            state.get("trusted") is not True
            or request["revocation_epoch"] != state.get("revocation_epoch")
            or request["policy_sha256"] != self.policy
            or request["expires_at"] <= int(self.clock())
        ):
            return None
        return request

    def proposal(self, identifier: str, revision: int) -> dict[str, Any] | None:
        row = self.ledger.db.execute(
            "SELECT detail FROM improvement_offers WHERE id=? AND revision=?",
            (identifier, revision),
        ).fetchone()
        return json.loads(row[0]) if row else None

    def page(self, *, limit: int, offset: int) -> list[dict[str, Any]]:
        if (
            type(limit) is not int
            or not 1 <= limit <= 50
            or type(offset) is not int
            or not 0 <= offset <= 100000
        ):
            raise Denied("improvement_page_invalid")
        rows = self.ledger.db.execute(
            "SELECT id,revision,detail FROM improvement_offers ORDER BY created,rowid LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        items = []
        for identifier, revision, detail in rows:
            approved = self.ledger.db.execute(
                "SELECT id,state FROM improvement_grants WHERE improvement_id=? AND revision=?",
                (identifier, revision),
            ).fetchone()
            request = self.request(identifier, revision) if not approved else None
            items.append(
                {
                    "id": identifier,
                    "revision": revision,
                    "detail": json.loads(detail),
                    "request": request,
                    "state": approved[1] if approved else ("available" if request else "blocked"),
                    "grant_id": approved[0] if approved else None,
                }
            )
        return items


class ImprovementProduct:
    """Shared existing operator endpoint: genuine signatures or strictly read-only queries."""

    def __init__(
        self, grants: ImprovementGrants, offers: ImprovementOffers, notify: Callable | None = None
    ):
        self.grants, self.offers, self.notify = grants, offers, notify

    def dispatch(self, body: dict[str, Any], actor: int) -> dict[str, Any]:
        if actor != self.grants.relay_uid or actor == self.grants.worker_uid:
            raise Denied("improvement_product_peer")
        if body.get("action") == "implement_improvement":
            result = self.grants.approve(body, actor)
            if self.notify and result["state"] == "queued":
                try:
                    self.notify()
                except Exception:
                    pass  # Durable queue is retried by the existing controller timer.
            return result
        if (
            set(body) != {"version", "action", "limit", "offset"}
            or type(body["version"]) is not int
            or body["version"] != 1
            or body["action"] != "improvement_status"
        ):
            raise Denied("improvement_product_schema")
        return {
            "version": 1,
            "protocol": "bounded-improvement-v1",
            "offers": self.offers.page(limit=body["limit"], offset=body["offset"]),
            "work": self.grants.pending(limit=body["limit"], offset=body["offset"]),
        }
