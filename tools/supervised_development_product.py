"""Phone product boundaries: signed preparation, separate activation, read-only review.

These are not execution or GitHub capabilities. Production paths are fixed; the
operator's existing durable ledger owns preparation nonces and activation fences.
No caller selects a database, executable, identity, service or model policy.
"""

from __future__ import annotations

import base64
import hashlib
import json
import math
import os
import re
import sqlite3
import stat
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tools.autonomy_broker import Denied, Ledger, Request, canonical, identifier
from tools.supervised_development_controller import (
    CONTROLLER_DATABASE,
    LifecycleError,
    SupervisedDevelopmentController,
    approval_current,
)

OPERATOR_DATABASE = Path("/var/lib/jarvis-autonomy-broker/operator/operations.sqlite3")
ADMISSION_DATABASE = Path(
    "/var/lib/jarvis-autonomy-broker/development-admission/operations.sqlite3"
)
READINESS_RECEIPT = CONTROLLER_DATABASE.parent / "development-readiness.json"


def record_readiness(value: dict[str, Any]) -> None:
    """Root-only, non-secret receipt; never put provider credentials in task DB."""
    if os.geteuid() != 0:
        raise Denied("development_readiness_identity")
    path = READINESS_RECEIPT
    if path.parent.is_symlink() or not path.parent.is_dir():
        raise Denied("development_readiness_path")
    encoded = canonical(value)
    if len(encoded) > 8192:
        raise Denied("development_readiness_size")
    fd, temporary = tempfile.mkstemp(prefix=".readiness-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(directory)
        finally:
            os.close(directory)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def read_readiness() -> dict[str, Any] | None:
    """An autonomy-owned replacement cannot manufacture root preflight proof."""
    if any(path.is_symlink() for path in READINESS_RECEIPT.parents):
        raise Denied("development_readiness_untrusted")
    try:
        # The worker can replace directory entries but cannot create root-owned
        # evidence. Never block on a forged FIFO before validating its type.
        fd = os.open(READINESS_RECEIPT, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    with os.fdopen(fd, "rb") as stream:
        metadata = os.fstat(stream.fileno())
        if (
            not stat.S_ISREG(metadata.st_mode)
            or metadata.st_uid != 0
            or stat.S_IMODE(metadata.st_mode) != 0o600
            or metadata.st_nlink != 1
            or metadata.st_size > 8192
        ):
            raise Denied("development_readiness_untrusted")
        value = json.load(stream)
    if not isinstance(value, dict) or value.get("version") != 1:
        raise Denied("development_readiness_invalid")
    if type(value.get("expires_at")) is not int or value.get("status") not in {"ready", "blocked"}:
        raise Denied("development_readiness_invalid")
    return value


def require_readiness(reader: SupervisedDevelopmentController, task_id: str) -> dict[str, Any]:
    snapshot = reader.snapshot(task_id)
    proof = read_readiness()
    if (
        proof is None
        or proof.get("status") != "ready"
        or proof.get("task_id") != task_id
        or proof.get("request_id") != snapshot["approval"].get("request_ref")
        or proof.get("parameters_sha256") != snapshot["approval"].get("parameters_sha256")
        or proof.get("source_sha") != snapshot["parameters"].get("base_sha")
        or proof.get("parameters_sha256")
        != hashlib.sha256(canonical(snapshot["parameters"])).hexdigest()
        or proof.get("approval_version", 1) != snapshot["approval"].get("approval_version", 1)
        or not approval_current(proof.get("approval_version", 1), proof.get("expires_at"))
    ):
        raise Denied("development_execution_preflight_required")
    return proof


def admission_activation_fence(request: dict[str, Any], state: dict[str, Any]) -> None:
    """Task-bound activation must never admit other previously approved work."""
    if state.get("state") != "ACTIVE" or state.get("trusted") is not True:
        raise Denied("guardian_not_active")
    operator = readonly_ledger(OPERATOR_DATABASE)
    try:
        if not trial_fenced(operator, state):
            return  # Existing separately-authorised legacy activation semantics.
        matches = []
        for (raw,) in operator.execute(
            "SELECT body FROM development_product_requests WHERE action='activate_development'"
        ):
            body = json.loads(raw)
            if body["guardian_generation"] in {
                state.get("generation"),
                state.get("previous_generation"),
            }:
                matches.append(body)
        if len(matches) != 1 or any(
            matches[0].get(name) != request.get(name)
            for name in ("task_id", "approval_id", "source_sha", "parameters_sha256")
        ):
            raise Denied("development_admission_activation_mismatch")
    finally:
        operator.close()


CONTROLLER_UNIT = "jarvis-autonomy-broker-development-controller.service"
PREPARATION_FIELDS = {
    "version",
    "action",
    "key_id",
    "request_id",
    "candidate_id",
    "source_sha",
    "evidence_sha256",
    "candidate_sha256",
    "goal",
    "allowed_paths",
    "provider",
    "model",
    "max_calls",
    "max_cost_usd",
    "deadline_seconds",
    "guardian_generation",
    "expires_at",
    "signature",
}
ACTIVATION_FIELDS = {
    "version",
    "action",
    "key_id",
    "request_id",
    "task_id",
    "approval_id",
    "source_sha",
    "parameters_sha256",
    "guardian_generation",
    "expires_at",
    "signature",
}
DOMAINS = {
    "prepare_development": b"jarvis-development-preparation-v1\n",
    "activate_development": b"jarvis-development-activation-v1\n",
}


def digest(value: Any) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def verify_request(body: dict[str, Any], keys: dict[str, bytes], generation: str) -> None:
    action = body.get("action")
    fields = PREPARATION_FIELDS if action == "prepare_development" else ACTIVATION_FIELDS
    if (
        action not in DOMAINS
        or set(body) != fields
        or type(body["version"]) is not int
        or body["version"] != 1
    ):
        raise Denied("development_product_schema")
    identifier(body["request_id"])
    identifier(body["guardian_generation"])
    if body["guardian_generation"] != generation:
        raise Denied("development_product_stale_generation")
    if (
        type(body["expires_at"]) is not int
        or not time.time() < body["expires_at"] <= time.time() + 300
    ):
        raise Denied("development_product_expired")
    if not isinstance(body["source_sha"], str) or not re.fullmatch(
        r"[0-9a-f]{40}", body["source_sha"]
    ):
        raise Denied("development_product_source")
    try:
        encoded = keys[body["key_id"]]
        if hashlib.sha256(encoded).hexdigest() != body["key_id"]:
            raise Denied("operator_key_integrity")
        public_identity = serialization.load_der_public_key(encoded)
        if not isinstance(public_identity, ec.EllipticCurvePublicKey) or not isinstance(
            public_identity.curve, ec.SECP256R1
        ):
            raise Denied("operator_key_type")
        if not isinstance(body["signature"], str) or len(body["signature"]) > 128:
            raise Denied("operator_signature")
        public_identity.verify(
            base64.b64decode(body["signature"], validate=True),
            DOMAINS[action] + canonical({k: v for k, v in body.items() if k != "signature"}),
            ec.ECDSA(hashes.SHA256()),
        )
    except (KeyError, TypeError, ValueError, InvalidSignature) as exc:
        raise Denied("operator_signature") from exc


def readonly_ledger(path: Path) -> sqlite3.Connection:
    """Read and verify an existing protected ledger without schema/lock writes."""
    for parent in path.parents:
        info = parent.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid != 0 or info.st_mode & 0o022:
            raise Denied("development_product_ledger_untrusted")
    info = path.lstat()
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != 0
        or info.st_nlink != 1
        or info.st_mode & 0o077
    ):
        raise Denied("development_product_ledger_untrusted")
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2)
    db.execute("PRAGMA query_only=ON")
    try:
        audit = Ledger.__new__(Ledger)
        audit.db = db
        audit.verify_audit()
    except BaseException:
        db.close()
        raise
    return db


def candidate_request(
    source: Any,
    candidate_id: int,
    state: dict[str, Any],
    *,
    request_id: str | None = None,
    expires_at: int | None = None,
) -> dict[str, Any]:
    from tools.supervised_development_pipeline import GovernorAdapter
    from tools.supervised_development_runtime import OWNER_ID, _configured_call_limit

    if type(candidate_id) is not int or candidate_id <= 0:
        raise Denied("development_candidate_invalid")
    if state.get("trusted") is not True or state.get("state") != "STOPPED":
        raise Denied("guardian_must_be_stopped")
    candidate = next(
        (
            item
            for item in source.review_queue()
            if item["candidate_id"] == candidate_id and item["eligible"]
        ),
        None,
    )
    if candidate is None:
        raise Denied("development_candidate_ineligible")
    request_id = request_id or str(uuid.uuid4())
    expires_at = expires_at if expires_at is not None else int(time.time()) + 300
    task = GovernorAdapter.from_candidate(
        candidate,
        owner_id=OWNER_ID,
        request_ref=request_id,
        source_sha=candidate["current_source_sha"],
        allowed_paths=tuple(candidate["allowed_paths"]),
        guardian_generation=state["generation"],
        expires_at=expires_at,
        max_calls=_configured_call_limit(),
        model=os.getenv("JARVIS_SUPERVISED_MODEL", "gpt-5.3-codex"),
    )
    evidence = candidate["evidence"]
    return {
        "version": 1,
        "action": "prepare_development",
        "request_id": request_id,
        "candidate_id": candidate_id,
        "source_sha": task.source_sha,
        "evidence_sha256": evidence["evidence_sha256"],
        "candidate_sha256": digest(
            {"candidate_id": candidate_id, "goal": task.objective, "evidence": evidence}
        ),
        "goal": task.objective,
        "allowed_paths": list(task.allowed_paths),
        "provider": task.provider,
        "model": task.model,
        "max_calls": task.max_calls,
        "max_cost_usd": task.max_cost_usd,
        "deadline_seconds": task.deadline_seconds,
        "guardian_generation": state["generation"],
        "expires_at": expires_at,
    }


def approved_task(
    reader: SupervisedDevelopmentController, task_id: str, admission: sqlite3.Connection
) -> dict[str, Any]:
    identifier(task_id)
    pending = reader.pending_owner_task()
    if pending is None or pending.get("task_id") != task_id:
        raise Denied("development_task_not_pending")
    row = admission.execute(
        "SELECT payload,status,fingerprint FROM development_admissions WHERE approval_id=?",
        (pending["request_ref"],),
    ).fetchone()
    if row is None or row[1] != "approved":
        raise Denied("development_owner_approval_required")
    approved = json.loads(row[0])
    from tools.supervised_development_broker import _fingerprint

    if _fingerprint(approved) != row[2]:
        raise Denied("development_owner_approval_mismatch")
    # Display-only goal is not an admission field. Every signed field must match.
    for name, value in pending.items():
        if (
            name not in {"goal", "status"}
            and approved.get("request_id" if name == "request_ref" else name) != value
        ):
            raise Denied("development_owner_approval_mismatch")
    return pending


def activation_request(
    reader: SupervisedDevelopmentController,
    task_id: str,
    state: dict[str, Any],
    admission: sqlite3.Connection,
    *,
    request_id: str | None = None,
    expires_at: int | None = None,
) -> dict[str, Any]:
    pending = approved_task(reader, task_id, admission)
    if (
        state.get("trusted") is not True
        or state.get("state") != "STOPPED"
        or state.get("generation") != pending["guardian_generation"]
    ):
        raise Denied("development_product_stale_generation")
    return {
        "version": 1,
        "action": "activate_development",
        "request_id": request_id or str(uuid.uuid4()),
        "task_id": task_id,
        "approval_id": pending["request_ref"],
        "source_sha": pending["source_sha"],
        "parameters_sha256": pending["parameters_sha256"],
        "guardian_generation": state["generation"],
        "expires_at": (
            int(time.time()) + 300
            if pending["version"] == 2
            else min(pending["expires_at"], int(time.time()) + 300)
        )
        if expires_at is None
        else expires_at,
    }


def retire_stale_approved_task(
    reader: SupervisedDevelopmentController,
    task_id: str,
    state: dict[str, Any],
    admission: sqlite3.Connection,
) -> None:
    """Retire, never renew, a demonstrably unadmitted stale owner-approved task.

    The production caller holds the Guardian lock and requires quiescence.
    A stale generation cannot authorize execution. Preserve signed records,
    parameters, candidate claim, and all admission/activation history.
    """
    identifier(task_id)
    if state.get("trusted") is not True or state.get("state") != "STOPPED":
        raise Denied("development_retirement_guardian_not_stopped")
    generation = state.get("generation")
    identifier(generation)
    reader.db.execute("BEGIN IMMEDIATE")
    try:
        pending = approved_task(reader, task_id, admission)
        if pending["guardian_generation"] == generation:
            raise Denied("development_retirement_generation_current")
        row = reader.db.execute(
            "SELECT state,started_at,provider_calls,evidence FROM tasks WHERE id=?", (task_id,)
        ).fetchone()
        if (
            row is None
            or row["state"] != "APPROVAL_REQUESTED"
            or row["started_at"] is not None
            or row["provider_calls"] != 0
            or row["evidence"] is not None
            or reader.db.execute("SELECT 1 FROM calls WHERE task_id=?", (task_id,)).fetchone()
            is not None
            or reader.db.execute(
                "SELECT 1 FROM tasks WHERE id<>? AND state NOT IN ('FAILED','REVIEW_REQUIRED')",
                (task_id,),
            ).fetchone()
            is not None
        ):
            raise Denied("development_retirement_reconciliation_required")
        # A positive owner approval is not execution admission. Require exactly
        # one matching approval, still unadmitted with no execution receipt.
        matches = []
        for approval_id, payload, status, receipt in admission.execute(
            "SELECT approval_id,payload,status,receipt FROM development_admissions"
        ):
            value = json.loads(payload)
            if value.get("task_id") == task_id:
                matches.append((approval_id, status, receipt))
        if matches != [(pending["request_ref"], "approved", None)]:
            raise Denied("development_retirement_reconciliation_required")
        evidence = canonical(
            {
                "stale_generation_retired": {
                    "approved_generation": pending["guardian_generation"],
                    "observed_generation": generation,
                    "retired_at": int(time.time()),
                    "reason": "owner_retired_unadmitted_stale_task",
                }
            }
        ).decode("ascii")
        reader.db.execute(
            "UPDATE tasks SET state='FAILED',evidence=?,updated_at=? "
            "WHERE id=? AND state='APPROVAL_REQUESTED' AND provider_calls=0 "
            "AND started_at IS NULL AND evidence IS NULL",
            (evidence, int(time.time()), task_id),
        )
        if reader.db.execute("SELECT changes()").fetchone()[0] != 1:
            raise Denied("development_retirement_race")
        reader.db.execute("COMMIT")
    except BaseException:
        if reader.db.in_transaction:
            reader.db.execute("ROLLBACK")
        raise


def close_accounted_attempt(
    reader: SupervisedDevelopmentController,
    task_id: str,
    state: dict[str, Any],
    admission: sqlite3.Connection,
    operator: sqlite3.Connection,
) -> None:
    """Owner abandons a completed one-call v2 attempt with no proposal.

    No call, approval, admission, activation, or generated workspace is changed.
    The production caller holds the Guardian lock and verifies quiescence and
    both protected audit ledgers. This is not a generic reconciliation bypass.
    """
    from tools.supervised_development_broker import APPROVAL_FIELDS, _fingerprint, _validate_limits
    from tools.supervised_development_controller import _validate_admission_response

    identifier(task_id)
    generation = state.get("generation")
    identifier(generation)
    if state.get("trusted") is not True or state.get("state") != "STOPPED":
        raise Denied("development_accounted_close_guardian_not_stopped")
    reader.db.execute("BEGIN IMMEDIATE")
    try:
        row = reader._task(task_id)
        params = json.loads(row["parameters"])
        approval = json.loads(row["approval"] or "{}")
        if (
            row["state"] != "RECONCILIATION_REQUIRED"
            or row["started_at"] is None
            or row["evidence"] is not None
            or row["provider_calls"] != 1
            or params.get("max_calls") != 1
            or approval.get("approval_version") != 2
            or approval.get("expires_at") != 0
            or approval.get("task_id") != task_id
            or approval.get("guardian_generation") == generation
            or reader.db.execute(
                "SELECT 1 FROM tasks WHERE id<>? AND state NOT IN ('FAILED','REVIEW_REQUIRED')",
                (task_id,),
            ).fetchone()
            is not None
        ):
            raise Denied("development_accounted_close_requires_reconciliation")
        identifier(approval["request_ref"])
        identifier(approval["guardian_generation"])
        cost = reader._accounted_cost(row)
        request = {
            "task_id": task_id,
            "approval_id": approval["request_ref"],
            "source_sha": params["base_sha"],
            "parameters_sha256": hashlib.sha256(row["parameters"].encode()).hexdigest(),
            **{
                k: params[k]
                for k in (
                    "allowed_paths",
                    "provider",
                    "model",
                    "max_calls",
                    "max_cost_usd",
                    "deadline_seconds",
                )
            },
        }
        if approval.get("parameters_sha256") != request["parameters_sha256"]:
            raise Denied("development_accounted_close_approval_mismatch")
        matches = []
        for approval_id, raw, fingerprint, status, receipt in admission.execute(
            "SELECT approval_id,payload,fingerprint,status,receipt FROM development_admissions"
        ):
            body = json.loads(raw)
            if body.get("task_id") == task_id:
                matches.append((approval_id, body, fingerprint, status, receipt))
        if len(matches) != 1:
            raise Denied("development_accounted_close_admission_mismatch")
        approval_id, body, fingerprint, status, raw_receipt = matches[0]
        if (
            approval_id != request["approval_id"]
            or status != "admitted"
            or raw_receipt is None
            or set(body) != APPROVAL_FIELDS - {"signature"}
            or _fingerprint(body) != fingerprint
            or body.get("action") != "approve_development"
            or body.get("version") != 2
            or body.get("expires_at") != 0
            or body.get("guardian_generation") != approval["guardian_generation"]
            or any(
                body.get("request_id" if k == "approval_id" else k) != v for k, v in request.items()
            )
        ):
            raise Denied("development_accounted_close_admission_mismatch")
        _validate_limits(body)
        receipt = json.loads(raw_receipt)
        _validate_admission_response(receipt, request, approval_version=2)
        if receipt["guardian_generation"] == generation:
            raise Denied("development_accounted_close_generation_current")
        # The admission receipt is already protected by the activation fence.
        # Independently verify the corresponding persisted activation record.
        activations = []
        for raw, activation_status, activation_fingerprint in operator.execute(
            "SELECT p.body,c.status,c.fingerprint FROM development_product_requests p "
            "JOIN calls c ON p.id=c.id WHERE p.action='activate_development'"
        ):
            value = json.loads(raw)
            if value.get("task_id") == task_id:
                activations.append((value, activation_status, activation_fingerprint))
        if len(activations) != 1:
            raise Denied("development_accounted_close_activation_mismatch")
        activation, activation_status, activation_fingerprint = activations[0]
        recorded = Request(
            {
                "request_id": activation["request_id"],
                "goal_id": activation["request_id"],
                "source_sha": activation["source_sha"],
                "operation": "operator_control",
                "signed_request": activation,
            }
        )
        if (
            activation_status != "completed"
            or recorded.fingerprint != activation_fingerprint
            or set(activation) != ACTIVATION_FIELDS
            or activation.get("action") != "activate_development"
            or activation.get("guardian_generation") != approval["guardian_generation"]
            or any(
                activation.get(k) != request[k]
                for k in ("task_id", "approval_id", "source_sha", "parameters_sha256")
            )
        ):
            raise Denied("development_accounted_close_activation_mismatch")
        call_rows = reader.db.execute(
            "SELECT * FROM calls WHERE task_id=? ORDER BY call_id", (task_id,)
        ).fetchall()
        evidence = canonical(
            {
                "owner_closed_accounted_attempt": {
                    "previous_state": "RECONCILIATION_REQUIRED",
                    "reason": "owner_abandoned_accounted_unverified_attempt",
                    "approval_id": approval_id,
                    "approved_generation": approval["guardian_generation"],
                    "admitted_generation": receipt["guardian_generation"],
                    "observed_generation": generation,
                    "parameters_sha256": request["parameters_sha256"],
                    "admission_sha256": digest(receipt),
                    "activation_sha256": digest(activation),
                    "call_ledger_sha256": digest([dict(call) for call in call_rows]),
                    "provider_calls": row["provider_calls"],
                    "actual_cost_usd": cost,
                    "closed_at": int(time.time()),
                }
            }
        ).decode("ascii")
        reader.db.execute(
            "UPDATE tasks SET state='FAILED',evidence=?,updated_at=? "
            "WHERE id=? AND state='RECONCILIATION_REQUIRED' AND provider_calls=1 "
            "AND started_at IS NOT NULL AND evidence IS NULL",
            (evidence, int(time.time()), task_id),
        )
        if reader.db.execute("SELECT changes()").fetchone()[0] != 1:
            raise Denied("development_accounted_close_race")
        reader.db.execute("COMMIT")
    except BaseException as exc:
        if reader.db.in_transaction:
            reader.db.execute("ROLLBACK")
        if isinstance(exc, LifecycleError):
            raise Denied("development_accounted_close_requires_reconciliation") from exc
        raise


def retire_stale_locally(task_id: str, policy: dict[str, Any]) -> None:
    _maintain_task_locally(task_id, policy, accounted=False)


def close_accounted_locally(task_id: str, policy: dict[str, Any]) -> None:
    _maintain_task_locally(task_id, policy, accounted=True)


def _maintain_task_locally(task_id: str, policy: dict[str, Any], *, accounted: bool) -> None:
    """Explicit local owner maintenance. No provider, execution or renewal."""
    import subprocess

    from tools.autonomy_broker_host import SAFE_ENV
    from tools.autonomy_guardian import Guardian, UNIT

    if (
        os.geteuid() != 0
        or os.getenv("SUDO_USER") != "aaron"
        or os.getenv("SUDO_UID") != str(policy["operator_uid"])
    ):
        raise Denied("local_operator_sudo_required")
    identifier(task_id)
    guardian = Guardian()
    with guardian.lock():
        state = guardian.status()
        if state.get("trusted") is not True or state.get("state") != "STOPPED":
            raise Denied("development_retirement_guardian_not_stopped")
        for unit in (CONTROLLER_UNIT, UNIT):
            result = subprocess.run(
                [
                    "/usr/bin/systemctl",
                    "show",
                    "--no-pager",
                    "-p",
                    "LoadState",
                    "-p",
                    "ActiveState",
                    "-p",
                    "MainPID",
                    "-p",
                    "ControlPID",
                    unit,
                ],
                env=SAFE_ENV,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
            if (
                values.get("LoadState") != "loaded"
                or values.get("ActiveState") not in {"inactive", "failed"}
                or values.get("MainPID") != "0"
                or values.get("ControlPID") != "0"
            ):
                raise Denied("development_retirement_controller_not_quiescent")
        processes = subprocess.run(
            ["/usr/bin/pgrep", "-u", str(policy["autonomy_uid"])],
            env=SAFE_ENV,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=5,
        )
        if processes.returncode != 1 or processes.stdout:
            raise Denied("development_retirement_worker_not_quiescent")
        info = CONTROLLER_DATABASE.lstat()
        if (
            not stat.S_ISREG(info.st_mode)
            or info.st_nlink != 1
            or info.st_uid != policy["autonomy_uid"]
            or info.st_gid != policy["autonomy_gid"]
            or stat.S_IMODE(info.st_mode) != 0o660
            or any(path.is_symlink() for path in CONTROLLER_DATABASE.parents)
        ):
            raise Denied("development_retirement_database_untrusted")
        reader = SupervisedDevelopmentController(CONTROLLER_DATABASE, existing_only=True)
        try:
            admission = readonly_ledger(ADMISSION_DATABASE)
            try:
                if accounted:
                    operator = readonly_ledger(OPERATOR_DATABASE)
                    try:
                        close_accounted_attempt(reader, task_id, state, admission, operator)
                    finally:
                        operator.close()
                else:
                    retire_stale_approved_task(reader, task_id, state, admission)
            finally:
                admission.close()
        finally:
            reader.close()
        if guardian.status() != state:
            raise Denied("development_retirement_outcome_requires_reconciliation")
    print(
        json.dumps(
            {
                "task_id": task_id,
                "status": "accounted_attempt_closed" if accounted else "retired",
                "guardian": "STOPPED",
            }
        )
    )


class ProductOperator:
    """Operator-service adapter. Callbacks are fixed production code, never request fields."""

    def __init__(
        self,
        ledger: Ledger,
        keys: dict[str, bytes],
        guardian: Callable,
        prepare: Callable,
        activate: Callable,
        notify: Callable | None = None,
    ):
        self.ledger, self.keys, self.guardian, self.prepare, self.activate = (
            ledger,
            keys,
            guardian,
            prepare,
            activate,
        )
        self.notify = notify
        self.ledger.db.execute(
            "CREATE TABLE IF NOT EXISTS development_product_requests (id TEXT PRIMARY KEY, action TEXT NOT NULL, body TEXT NOT NULL, created_at INTEGER NOT NULL)"
        )
        self.ledger.db.commit()

    def dispatch(self, body: dict[str, Any], actor: int) -> dict[str, Any]:
        request = Request(
            {
                "request_id": body.get("request_id"),
                "goal_id": body.get("request_id"),
                "source_sha": body.get("source_sha"),
                "operation": "operator_control",
                "signed_request": body,
            }
        )
        prior = self.ledger.completed(request.body, actor)
        if prior is not None:
            if (
                body.get("action") == "prepare_development"
                and self.notify is not None
                and body["expires_at"] > time.time()
            ):
                self.notify()
            return prior
        state = self.guardian()
        if state.get("trusted") is not True or state.get("state") != "STOPPED":
            raise Denied("guardian_must_be_stopped")
        verify_request(body, self.keys, state["generation"])
        self.ledger.reserve(request, actor)
        try:
            with self.ledger.db:
                self.ledger.db.execute(
                    "INSERT INTO development_product_requests VALUES(?,?,?,?)",
                    (
                        body["request_id"],
                        body["action"],
                        canonical(body).decode(),
                        int(time.time()),
                    ),
                )
            result = (
                self.prepare(body)
                if body["action"] == "prepare_development"
                else self.activate(body, actor)
            )
        except BaseException:
            self.ledger.finish(request, actor, None)
            raise
        self.ledger.finish(request, actor, result)
        # Persist before notification. Repeating this fixed, non-executing
        # notification is safe: the controller consumes each request at most
        # once; no signature/nonce or task is regenerated after a failed start.
        if body["action"] == "prepare_development" and self.notify is not None:
            self.notify()
        return result


def queued_preparation(
    controller: SupervisedDevelopmentController, operator: sqlite3.Connection
) -> dict[str, Any] | None:
    """An uncertain dispatch never becomes implicit permission to create another task."""
    used = {
        json.loads(row[0] or "{}").get("request_ref")
        for row in controller.db.execute("SELECT approval FROM tasks")
    }
    tables = {
        row[0] for row in operator.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if "development_product_requests" not in tables:
        return None
    rows = operator.execute(
        "SELECT p.body,c.status,c.fingerprint FROM development_product_requests p JOIN calls c ON c.id=p.id WHERE p.action='prepare_development' ORDER BY p.created_at,p.id"
    ).fetchall()
    candidates = []
    for raw, status, fingerprint in rows:
        body = json.loads(raw)
        recorded = Request(
            {
                "request_id": body["request_id"],
                "goal_id": body["request_id"],
                "source_sha": body["source_sha"],
                "operation": "operator_control",
                "signed_request": body,
            }
        )
        if recorded.fingerprint != fingerprint:
            raise Denied("development_preparation_record_changed")
        if (
            status == "completed"
            and body["request_id"] not in used
            and body["expires_at"] > time.time()
        ):
            candidates.append(body)
    if len(candidates) > 1:
        raise Denied("development_multiple_preparations")
    return candidates[0] if candidates else None


def trial_fenced(operator: sqlite3.Connection, state: dict[str, Any]) -> bool:
    if state.get("state") != "ACTIVE":
        return False
    tables = {
        row[0] for row in operator.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if "development_product_requests" not in tables:
        return False
    for (raw,) in operator.execute(
        "SELECT body FROM development_product_requests WHERE action='activate_development'"
    ):
        body = json.loads(raw)
        if body["guardian_generation"] in {
            state.get("generation"),
            state.get("previous_generation"),
        }:
            return True
    return False


def production_preview(
    body: dict[str, Any], reader: SupervisedDevelopmentController, *, export: bool = False
) -> dict[str, Any]:
    from tools.autonomy_broker_host import CANONICAL
    from tools.autonomy_broker_runtime import guardian_status, installed_policy
    from tools.supervised_development_integration import _git, approval_request, prepare_proposal
    from tools.supervised_development_runtime import WORKTREE_ROOT, GovernorCandidateSource

    view = body.get("view")
    wanted = {"version", "view", "candidate_id" if view == "prepare" else "task_id"}
    if set(body) != wanted or body.get("version") != 3:
        raise Denied("development_product_schema")
    if view == "prepare":
        source = GovernorCandidateSource(source_root=CANONICAL)
        try:
            request = candidate_request(source, body["candidate_id"], guardian_status())
            claimed = {
                json.loads(row[0]).get("candidate_id")
                for row in reader.db.execute("SELECT parameters FROM tasks")
            }
            if body["candidate_id"] in claimed:
                raise Denied("development_candidate_already_claimed")
        finally:
            source.close()
        proof = read_readiness()
        if (
            proof is not None
            and proof.get("status") == "blocked"
            and proof.get("candidate_id") == body["candidate_id"]
            and proof.get("source_sha") == request["source_sha"]
            and proof["expires_at"] > time.time()
        ):
            return {
                "version": 3,
                "status": "blocked",
                "request": None,
                "reason": "development_execution_preflight_failed",
            }
        return {"version": 3, "status": "ready", "request": request}
    if view == "activation":
        require_readiness(reader, body["task_id"])
        admission = readonly_ledger(ADMISSION_DATABASE)
        try:
            request = activation_request(reader, body["task_id"], guardian_status(), admission)
        finally:
            admission.close()
        return {"version": 3, "status": "ready", "request": request}
    if view not in {"proposal", "integration_export"} or (view == "integration_export") != export:
        raise Denied("development_product_view_denied")
    policy = installed_policy()
    proposal = prepare_proposal(
        reader.database, body["task_id"], WORKTREE_ROOT, expected_receipt_uid=policy["autonomy_uid"]
    )
    if export:
        return {"version": 3, "status": "ready", "proposal": proposal}
    snapshot = reader.snapshot(body["task_id"])
    evidence = snapshot["evidence"]
    usage = evidence.get("provider_usage", {})
    cost = usage.get("estimated_cost_usd")
    if (
        type(cost) not in {int, float}
        or not math.isfinite(cost)
        or not 0 <= cost <= snapshot["parameters"]["max_cost_usd"]
        or type(usage.get("actual_provider_calls")) is not int
        or usage["actual_provider_calls"] != snapshot["provider_calls"]
    ):
        raise Denied("development_proposal_usage_invalid")
    diff = _git(
        Path(evidence["worktree"]),
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--binary",
        proposal["base_sha"],
        "--",
    )
    if len(diff) > 200_000 or hashlib.sha256(diff).hexdigest() != proposal["diff_sha256"]:
        raise Denied("development_proposal_display_limit")
    request = approval_request(proposal, key_id="0" * 64, expires_at=int(time.time()) + 300)
    request.pop("key_id")
    displayed = {
        key: proposal[key]
        for key in (
            "task_id",
            "base_sha",
            "parameters_sha256",
            "evidence_sha256",
            "diff_sha256",
            "proposal_sha256",
            "allowed_paths",
        )
    }
    displayed.update(
        changed_files=[item["path"] for item in proposal["files"]],
        diff=diff.decode("utf-8", "strict"),
        checks=evidence["tests"]["checks"],
        provider_calls=snapshot["provider_calls"],
        cost_usd=cost,
        risk="owner_review_required",
    )
    return {
        "version": 3,
        "status": "ready",
        "request": request,
        "proposal": displayed,
        "handoff": None,
    }


def production_operator(ledger: Ledger, keys: dict[str, bytes], guardian: Any) -> ProductOperator:
    import subprocess

    from tools.autonomy_broker_host import CANONICAL, SAFE_ENV
    from tools.autonomy_guardian import UNIT, fixed_systemctl
    from tools.supervised_development_runtime import GovernorCandidateSource, _trusted_source_git

    def prepare(body: dict[str, Any]) -> dict[str, Any]:
        source = GovernorCandidateSource(source_root=CANONICAL)
        reader = SupervisedDevelopmentController(CONTROLLER_DATABASE, read_only=True)
        try:
            expected = candidate_request(
                source,
                body["candidate_id"],
                guardian.status(),
                request_id=body["request_id"],
                expires_at=body["expires_at"],
            )
            if expected != {k: v for k, v in body.items() if k not in {"key_id", "signature"}}:
                raise Denied("development_preparation_changed")
            if reader.db.execute(
                "SELECT 1 FROM tasks WHERE state NOT IN ('FAILED','REVIEW_REQUIRED') LIMIT 1"
            ).fetchone():
                raise Denied("development_task_already_active")
            if any(
                json.loads(row[0]).get("candidate_id") == body["candidate_id"]
                for row in reader.db.execute("SELECT parameters FROM tasks")
            ):
                raise Denied("development_candidate_already_claimed")
        finally:
            reader.close()
            source.close()
        return {"status": "preparation_requested", "request_id": body["request_id"]}

    def activate(body: dict[str, Any], actor: int) -> dict[str, Any]:
        reader = SupervisedDevelopmentController(CONTROLLER_DATABASE, read_only=True)
        admission = readonly_ledger(ADMISSION_DATABASE)
        try:
            require_readiness(reader, body["task_id"])
            expected = activation_request(
                reader,
                body["task_id"],
                guardian.status(),
                admission,
                request_id=body["request_id"],
                expires_at=body["expires_at"],
            )
            pending = reader.pending_owner_task()
            if (
                expected != {k: v for k, v in body.items() if k not in {"key_id", "signature"}}
                or pending is None
                or (pending["version"] == 1 and body["expires_at"] > pending["expires_at"])
            ):
                raise Denied("development_activation_changed")
            if _trusted_source_git(CANONICAL, "rev-parse", "HEAD") != body[
                "source_sha"
            ] or _trusted_source_git(CANONICAL, "status", "--porcelain"):
                raise Denied("development_source_drift")

            def ready() -> bool:
                active = subprocess.run(
                    ["/usr/bin/systemctl", "is-active", UNIT],
                    env=SAFE_ENV,
                    capture_output=True,
                    timeout=5,
                )
                enabled = subprocess.run(
                    ["/usr/bin/systemctl", "is-enabled", UNIT],
                    env=SAFE_ENV,
                    capture_output=True,
                    timeout=5,
                )
                return (
                    active.stdout.strip() == b"inactive"
                    and enabled.stdout.strip() in {b"disabled", b"masked", b"static"}
                    and fixed_systemctl("is-active", "--quiet", CONTROLLER_UNIT)
                )

            try:
                guardian.resume(
                    0,
                    actor,
                    ready,
                    lambda: fixed_systemctl("is-active", "--quiet", CONTROLLER_UNIT),
                    expected_generation=body["guardian_generation"],
                )
                after = guardian.status()
                if (
                    after.get("trusted") is not True
                    or after.get("state") != "ACTIVE"
                    or after.get("previous_generation") != body["guardian_generation"]
                ):
                    raise Denied("development_activation_unconfirmed")
            except BaseException:
                guardian.stop(actor)
                after = guardian.status()
                if after.get("trusted") is not True or after.get("state") != "STOPPED":
                    raise Denied("critical_guardian_stop_unconfirmed") from None
                raise
            return {
                "status": "active",
                "task_id": body["task_id"],
                "request_id": body["request_id"],
            }
        finally:
            admission.close()
            reader.close()

    def notify() -> None:
        state = guardian.status()
        if state.get("trusted") is not True or state.get("state") != "STOPPED":
            raise Denied("guardian_must_be_stopped")
        if not fixed_systemctl("start", "--no-block", CONTROLLER_UNIT):
            raise Denied("development_controller_start_failed")

    return ProductOperator(ledger, keys, guardian.status, prepare, activate, notify)
