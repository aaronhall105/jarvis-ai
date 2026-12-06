"""Local, append-only recovery for four reviewed Alpha52 predecessor requests.

No effect is retried and no historical outcome is rewritten. Reconciliation is
proof of expired, revoked, unexecuted development authority, never success.
The worker and HTTP/socket protocols cannot invoke this maintenance operation.
"""

from __future__ import annotations

import base64
from contextlib import ExitStack
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import sqlite3
import stat
import subprocess
import time

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tools.autonomy_broker import Denied, Ledger, Request, canonical
from tools.supervised_development_product import (
    ACTIVATION_FIELDS,
    PREPARATION_FIELDS,
    DOMAINS,
    readonly_ledger,
)

# Exact historical signed-body hashes from the independent read-only inspection.
# This is not a generic allowance for future uncertain operations.
CASES = {
    "5a7f8491-e6dd-4a73-a873-0f77a0583bc9": "6fa4f2a446fdf97ef2e80e8e2e2f8327257561d9fe0485d7c59f84bc376f016f",
    "a5c5a1c9-f6c4-45d6-8cdd-e74e8c68a8e1": "23d500a3559f9aaf569c0e4356b63d02d497abcb7063e1aba11615b46e11d0d4",
    "7e636b13-dc6b-4eff-ba8b-8be2a8bd9266": "383749316a75479fc766d1cf62d48a4d28f2ce10e0b4a2506302643f438a7f9b",
    "7b91151d-bee4-478b-bef6-2f660057596c": "72633be4af32c38b755f5f55367a0d0ec9a7460234f6176799270053739c951c",
}
SOURCE = "3022a3be65af7c508410a08e580cb39d234a09f9"
TABLE = "development_reconciliations"
BASE = Path("/var/lib/jarvis-autonomy-broker")


def require(value, reason):
    if not value:
        raise Denied("historical_reconciliation_" + reason)


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def rows(db, sql, args=()):
    cursor = db.execute(sql, args)
    names = [column[0] for column in cursor.description]
    values = cursor.fetchmany(10001)
    require(len(values) <= 10000, "diagnostic_bound")
    return [dict(zip(names, row)) for row in values]


def audit(db):
    verifier = Ledger.__new__(Ledger)
    verifier.db = db
    verifier.verify_audit()  # No Ledger constructor, schema write or restart recovery.


def history(operator, admission, controller):
    """Cross-ledger accounting and quiescent task checks, without mutations."""
    for db in (operator, admission, controller):
        require(db.execute("PRAGMA quick_check").fetchone()[0] == "ok", "integrity")
    audit(operator)
    audit(admission)
    tasks = rows(controller, "SELECT * FROM tasks ORDER BY id")
    calls = rows(controller, "SELECT * FROM calls ORDER BY task_id,call_id")
    require(all(t["state"] in {"FAILED", "REVIEW_REQUIRED"} for t in tasks), "pending_task")
    require(
        not admission.execute("SELECT 1 FROM calls WHERE status!='completed'").fetchone(),
        "admission_effect",
    )
    require(
        not operator.execute("SELECT 1 FROM calls WHERE status='running'").fetchone(), "running"
    )
    for call in calls:
        require(call["task_id"] in {t["id"] for t in tasks}, "orphan_spend")
        for key in ("actual_cost_usd", "reserved_cost_usd"):
            value = call[key]
            require(
                type(value) in (int, float) and math.isfinite(value) and value >= 0,
                "spending_unknown",
            )
        require(call["outcome"] in {"completed", "failed"}, "spending_unknown")
        require(call["actual_cost_usd"] <= call["reserved_cost_usd"], "spending_over_reservation")
    for task in tasks:
        require(
            task["provider_calls"] == sum(c["task_id"] == task["id"] for c in calls), "call_count"
        )
    return {"tasks_sha256": digest(tasks), "spending_sha256": digest(calls)}


def verify_signature(body, keys):
    try:
        key_bytes = keys[body["key_id"]]
        require(hashlib.sha256(key_bytes).hexdigest() == body["key_id"], "key_identity")
        key = serialization.load_der_public_key(key_bytes)
        require(
            isinstance(key, ec.EllipticCurvePublicKey) and isinstance(key.curve, ec.SECP256R1),
            "key_type",
        )
        key.verify(
            base64.b64decode(body["signature"], validate=True),
            DOMAINS[body["action"]]
            + canonical({k: v for k, v in body.items() if k != "signature"}),
            ec.ECDSA(hashes.SHA256()),
        )
    except (KeyError, ValueError, TypeError, InvalidSignature) as error:
        raise Denied("historical_reconciliation_signature") from error


def verify_admission_audit(admission, approval_id, task_id):
    """Bind the single accepted event to the fixed root admission relay."""
    accepted_admission = [
        json.loads(r["entry"])
        for r in rows(admission, "SELECT entry FROM audit")
        if json.loads(r["entry"]).get("request_id") == approval_id
    ]
    require(
        len(accepted_admission) == 1
        and accepted_admission[0]["category"] == "accepted"
        and accepted_admission[0]["operation"] == "approve_development"
        and accepted_admission[0]["goal_id"] == task_id
        and accepted_admission[0]["source_sha"] == SOURCE
        # The admission socket authenticates the root broker relay, not
        # the owner-facing operator peer. Both the historical and current
        # runtime fix DevelopmentAdmissionBroker.relay_uid at 0. The
        # separate signed operator request must still bind the owner UID.
        and type(accepted_admission[0]["actor_uid"]) is int
        and accepted_admission[0]["actor_uid"] == 0
        and accepted_admission[0]["result_hash"] is None,
        "admission_audit",
    )


def evaluate(operator, admission, controller, request_id, state, keys, owner_uid, now):
    """Independent evidence evaluation; output is NOT an execution capability."""
    require(state.get("trusted") is True and state.get("state") == "STOPPED", "guardian")
    require(request_id in CASES, "unreviewed_request")
    found = rows(operator, "SELECT * FROM calls WHERE id=?", (request_id,))
    products = rows(
        operator, "SELECT * FROM development_product_requests WHERE id=?", (request_id,)
    )
    require(len(found) == len(products) == 1, "missing_request")
    call, product = found[0], products[0]
    require(call["status"] == "uncertain" and call["result"] is None, "original_outcome")
    raw = product["body"]
    require(hashlib.sha256(raw.encode()).hexdigest() == CASES[request_id], "reviewed_body")
    body = json.loads(raw)
    action = body.get("action")
    require(action in DOMAINS and product["action"] == action, "action")
    require(
        set(body) == (PREPARATION_FIELDS if action == "prepare_development" else ACTIVATION_FIELDS),
        "schema",
    )
    require(type(body["version"]) is int and body["version"] == 1, "version")
    require(body["request_id"] == request_id and body["source_sha"] == SOURCE, "source_identity")
    require(type(body["expires_at"]) is int and body["expires_at"] < now, "not_expired")
    require(
        body["guardian_generation"]
        not in {state.get("generation"), state.get("previous_generation")},
        "not_revoked",
    )
    verify_signature(body, keys)
    request = Request(
        {
            "request_id": request_id,
            "goal_id": request_id,
            "source_sha": SOURCE,
            "operation": "operator_control",
            "signed_request": body,
        }
    )
    require(
        call["fingerprint"] == request.fingerprint
        and call["actor"] == owner_uid
        and call["goal"] == request_id
        and call["source_sha"] == SOURCE
        and call["operation"] == "operator_control",
        "call_binding",
    )
    events = [
        r
        for r in rows(operator, "SELECT * FROM audit ORDER BY seq")
        if json.loads(r["entry"]).get("request_id") == request_id
    ]
    require(
        [json.loads(r["entry"])["category"] for r in events] == ["accepted", "uncertain"],
        "audit_outcome",
    )
    for event in events:
        item = json.loads(event["entry"])
        require(
            item["actor_uid"] == owner_uid
            and item["goal_id"] == request_id
            and item["operation"] == "operator_control"
            and item["source_sha"] == SOURCE
            and item["result_hash"] is None,
            "audit_binding",
        )
    accepted, ended = [json.loads(r["entry"])["at"] for r in events]
    require(
        product["created_at"] == accepted <= ended < body["expires_at"] <= accepted + 300,
        "audit_time",
    )
    tasks = rows(controller, "SELECT * FROM tasks ORDER BY id")
    admissions = rows(admission, "SELECT * FROM development_admissions ORDER BY approval_id")
    linked = [
        t
        for t in tasks
        if json.loads(t["approval"] or "{}").get("request_ref") == request_id
        or t["id"] == body.get("task_id")
    ]
    related = [
        a
        for a in admissions
        if a["approval_id"] in {request_id, body.get("approval_id")}
        or json.loads(a["payload"]).get("task_id") == body.get("task_id")
    ]
    if action == "prepare_development":
        require(not linked and not related, "preparation_has_effect")
        # An activation referencing this preparation is evidence of a possible effect.
        for row in rows(
            operator,
            "SELECT body FROM development_product_requests WHERE action='activate_development'",
        ):
            require(
                json.loads(row["body"]).get("approval_id") != request_id,
                "preparation_has_activation",
            )
    else:
        require(len(linked) == len(related) == 1, "activation_links")
        task, adm = linked[0], related[0]
        params, approval, payload = [
            json.loads(x) for x in (task["parameters"], task["approval"], adm["payload"])
        ]
        require(
            task["id"] == body["task_id"]
            and task["state"] == "FAILED"
            and task["started_at"] is None
            and task["provider_calls"] == 0,
            "task_executed",
        )
        require(
            not controller.execute("SELECT 1 FROM calls WHERE task_id=?", (task["id"],)).fetchone(),
            "task_spend",
        )
        require(adm["status"] == "approved" and adm["receipt"] is None, "admitted")
        require(adm["fingerprint"] == digest(payload), "admission_fingerprint")
        require(
            adm["approval_id"]
            == body["approval_id"]
            == approval["request_ref"]
            == payload["request_id"],
            "approval_identity",
        )
        require(
            payload["action"] == "approve_development" and payload["version"] == 1,
            "approval_version",
        )
        expected = {
            "task_id": task["id"],
            "source_sha": params["base_sha"],
            "parameters_sha256": hashlib.sha256(task["parameters"].encode()).hexdigest(),
            "guardian_generation": body["guardian_generation"],
            "expires_at": body["expires_at"],
        }
        for name, value in expected.items():
            require(
                payload.get(name) == value
                and (name == "source_sha" or approval.get(name) == value),
                "approval_binding",
            )
        require(
            expected["source_sha"] == SOURCE
            and expected["parameters_sha256"] == body["parameters_sha256"],
            "task_binding",
        )
        for name in (
            "allowed_paths",
            "provider",
            "model",
            "max_calls",
            "max_cost_usd",
            "deadline_seconds",
        ):
            require(payload.get(name) == params.get(name), "admission_limits")
        verify_admission_audit(admission, body["approval_id"], task["id"])
    return {
        "version": 1,
        "request_id": request_id,
        "disposition": "expired_unexecuted_authority",
        "original_status": "uncertain",
        "successful": False,
        "replay_permitted": False,
        "call_sha256": digest(call),
        "signed_body_sha256": CASES[request_id],
        "request_audit_hashes": [e["hash"] for e in events],
        "tasks_sha256": digest(linked),
        "admissions_sha256": digest(related),
        "provider_calls": 0,
    }


def proofs(operator, admission, controller, state, keys, owner_uid, now):
    history(operator, admission, controller)
    unresolved = [
        r[0] for r in operator.execute("SELECT id FROM calls WHERE status!='completed' ORDER BY id")
    ]
    require(set(unresolved) == set(CASES), "unexpected_unresolved_set")
    return {
        key: evaluate(operator, admission, controller, key, state, keys, owner_uid, now)
        for key in unresolved
    }


def verify_receipts(operator, expected):
    require(
        operator.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (TABLE,)
        ).fetchone(),
        "receipt_missing",
    )
    stored = rows(operator, "SELECT * FROM " + TABLE + " ORDER BY request_id")
    require({r["request_id"] for r in stored} == set(expected), "receipt_set")
    for row in stored:
        payload = json.loads(row["evidence"])
        require(
            digest(payload) == row["sha256"]
            and payload.get("proof") == expected[row["request_id"]],
            "receipt_changed",
        )
        require(
            payload.get("version") == 1
            and payload.get("kind") == "owner_historical_reconciliation",
            "receipt_kind",
        )


def original_tables(db):
    result = {}
    for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        if name == TABLE or name.startswith("sqlite_"):
            continue
        require(name.replace("_", "").isalnum(), "table_name")
        result[name] = digest(rows(db, 'SELECT * FROM "' + name + '" ORDER BY rowid'))
    return result


def append_receipts(operator, expected, state, observed_history, now):
    """One atomic append. Requires caller-held exclusive protected maintenance locks."""
    require(not operator.in_transaction, "transaction_active")
    operator.execute("BEGIN IMMEDIATE")
    try:
        before = original_tables(operator)
        operator.execute(
            "CREATE TABLE IF NOT EXISTS "
            + TABLE
            + " (request_id TEXT PRIMARY KEY, evidence TEXT NOT NULL, sha256 TEXT NOT NULL)"
        )
        existing = operator.execute("SELECT count(*) FROM " + TABLE).fetchone()[0]
        if existing:
            verify_receipts(
                operator, expected
            )  # Retry verifies only; no row or timestamp replacement.
        else:
            for key, proof in expected.items():
                payload = {
                    "version": 1,
                    "kind": "owner_historical_reconciliation",
                    "proof": proof,
                    "observed_guardian_generation": state["generation"],
                    "observed_history": observed_history,
                    "recorded_at": now,
                }
                operator.execute(
                    "INSERT INTO " + TABLE + " VALUES(?,?,?)",
                    (key, canonical(payload).decode(), digest(payload)),
                )
            verify_receipts(operator, expected)
        require(original_tables(operator) == before, "original_history_changed")
        operator.commit()
    except BaseException:
        operator.rollback()
        raise


def local(policy, *, append=False):
    """Fixed-path root owner ceremony. No service start/stop, provider or resume."""
    from tools.autonomy_guardian import Guardian, trusted, trusted_parents
    from tools.autonomy_broker_host import SAFE_ENV

    require(
        os.geteuid() == 0
        and os.getenv("SUDO_USER") == "aaron"
        and os.getenv("SUDO_UID") == str(policy["operator_uid"]),
        "local_owner_required",
    )
    guardian = Guardian()
    with guardian.lock(), ExitStack() as stack:
        state = guardian.status()
        require(state.get("trusted") is True and state.get("state") == "STOPPED", "guardian")
        units = [
            "jarvis-autonomy.service",
            "jarvis-autonomy-broker-development-controller.service",
            "jarvis-autonomy-broker-development-controller.timer",
        ]
        if append:
            units += [
                "jarvis-autonomy-broker-" + role + "." + suffix
                for role in (
                    "operator",
                    "worker",
                    "development-admission",
                    "development-publication",
                )
                for suffix in ("service", "socket")
            ]
        for unit in units:
            result = subprocess.run(
                ["/usr/bin/systemctl", "show", unit, "--property=ActiveState,MainPID,ControlPID"],
                env=SAFE_ENV,
                capture_output=True,
                text=True,
                check=True,
                timeout=5,
            )
            values = dict(line.split("=", 1) for line in result.stdout.splitlines() if "=" in line)
            require(
                values.get("ActiveState") in {"inactive", "failed"}
                and all(values.get(k, "0") == "0" for k in ("MainPID", "ControlPID")),
                "service_active",
            )
        process = subprocess.run(
            ["/usr/bin/pgrep", "-u", str(policy["autonomy_uid"])],
            env=SAFE_ENV,
            capture_output=True,
            timeout=5,
        )
        require(process.returncode == 1 and not process.stdout, "worker_active")
        # Writes require all broker sockets/services stopped and existing exclusive locks.
        # Read-only preflight may inspect running brokers under consistent DB snapshots.
        for role in ("operator", "development-admission") if append else ():
            path = BASE / role / "operations.lock"
            trusted(path)
            trusted_parents(path)
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
            stack.callback(os.close, fd)
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        operator_path = BASE / "operator/operations.sqlite3"
        operator = readonly_ledger(operator_path)
        stack.callback(operator.close)
        admission = readonly_ledger(BASE / "development-admission/operations.sqlite3")
        stack.callback(admission.close)
        path = BASE / "work/supervised-development.sqlite3"
        for parent in path.parents:
            require(not parent.is_symlink(), "controller_path")
        info = path.lstat()
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and info.st_uid == policy["autonomy_uid"]
            and info.st_gid == policy["autonomy_gid"]
            and stat.S_IMODE(info.st_mode) == 0o660,
            "controller_identity",
        )
        controller = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)
        stack.callback(controller.close)
        controller.setlimit(sqlite3.SQLITE_LIMIT_LENGTH, 1_000_000)
        controller.execute("PRAGMA query_only=ON")
        controller.execute("PRAGMA trusted_schema=OFF")
        # Any legacy worker effect stays a blocker, even if these four are reconciled.
        worker = BASE / "worker/operations.sqlite3"
        if worker.exists():
            db = readonly_ledger(worker)
            stack.callback(db.close)
            require(
                not db.execute("SELECT 1 FROM calls WHERE status!='completed'").fetchone(),
                "worker_effect",
            )
        keys = {
            key: base64.b64decode(value, validate=True)
            for key, value in policy["operator_public_keys"].items()
        }
        for db in (operator, admission, controller):
            db.execute("BEGIN")
        now = int(time.time())
        expected = proofs(operator, admission, controller, state, keys, policy["operator_uid"], now)
        if append:
            observed_history = history(operator, admission, controller)
            operator.rollback()
            writable = sqlite3.connect(operator_path.as_uri() + "?mode=rw", uri=True, timeout=5)
            stack.callback(writable.close)
            writable.execute("PRAGMA synchronous=FULL")
            writable.execute("PRAGMA trusted_schema=OFF")
            append_receipts(writable, expected, state, observed_history, now)
        require(
            proofs(operator, admission, controller, state, keys, policy["operator_uid"], now)
            == expected,
            "evidence_changed",
        )
        verify_receipts(operator, expected)
        require(guardian.status() == state, "guardian_changed")
        return {
            "status": "reconciled_unexecuted_authority",
            "requests": sorted(expected),
            "original_outcomes_unchanged": True,
            "replay_permitted": False,
            "guardian": "STOPPED",
        }
