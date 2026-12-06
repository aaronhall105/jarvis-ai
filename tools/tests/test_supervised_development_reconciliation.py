"""Disposable signed evidence only; never use production keys, journals or services."""

import base64
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from types import SimpleNamespace
import uuid

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from tools import supervised_development_reconciliation as recovery
from tools.autonomy_broker import Denied, Ledger, Request, canonical
from tools.supervised_development_product import DOMAINS
from tools.supervised_development_broker import DevelopmentAdmissionBroker, DOMAIN

NOW = 1800000000


@pytest.fixture
def evidence(tmp_path, monkeypatch):
    private = ec.generate_private_key(ec.SECP256R1())
    public = private.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    key_id = hashlib.sha256(public).hexdigest()
    state = {"trusted": True, "state": "STOPPED", "generation": str(uuid.uuid4())}
    old = str(uuid.uuid4())
    ledgers = []
    for name in ("operator", "admission"):
        directory = tmp_path / name
        directory.mkdir(mode=0o700)
        ledgers.append(Ledger(directory / "operations.sqlite3", owner_uid=os.getuid()))
    op, adm = ledgers
    op.db.execute(
        "CREATE TABLE development_product_requests(id TEXT PRIMARY KEY,action TEXT,body TEXT,created_at INTEGER)"
    )
    adm.db.execute(
        "CREATE TABLE development_admissions(approval_id TEXT PRIMARY KEY,fingerprint TEXT,payload TEXT,status TEXT,receipt TEXT)"
    )
    ctrl = sqlite3.connect(tmp_path / "controller.sqlite3")
    ctrl.executescript("""CREATE TABLE tasks(id TEXT PRIMARY KEY,state TEXT,parameters TEXT,approval TEXT,evidence TEXT,provider_calls INTEGER,started_at INTEGER);
    CREATE TABLE calls(task_id TEXT,call_id TEXT,outcome TEXT,reserved_cost_usd REAL,actual_cost_usd REAL);""")
    cases = {}
    bodies = {}
    requests = {}

    def add(body):
        body.update(key_id=key_id)
        body["signature"] = base64.b64encode(
            private.sign(DOMAINS[body["action"]] + canonical(body), ec.ECDSA(hashes.SHA256()))
        ).decode()
        request = Request(
            {
                "request_id": body["request_id"],
                "goal_id": body["request_id"],
                "source_sha": recovery.SOURCE,
                "operation": "operator_control",
                "signed_request": body,
            }
        )
        with monkeypatch.context() as clock:
            clock.setattr("time.time", lambda: NOW - 600)
            op.reserve(request, 1000)
            op.db.execute(
                "INSERT INTO development_product_requests VALUES(?,?,?,?)",
                (body["request_id"], body["action"], canonical(body).decode(), NOW - 600),
            )
            op.db.commit()
            op.finish(request, 1000, None)
        cases[body["request_id"]] = hashlib.sha256(canonical(body)).hexdigest()
        bodies[body["request_id"]] = body
        requests[body["request_id"]] = request

    for _ in range(3):
        add(
            {
                "version": 1,
                "action": "prepare_development",
                "request_id": str(uuid.uuid4()),
                "candidate_id": 80,
                "source_sha": recovery.SOURCE,
                "evidence_sha256": "a" * 64,
                "candidate_sha256": "b" * 64,
                "goal": "Review bounded voice behavior",
                "allowed_paths": ["bridge/app/realtime_voice.py"],
                "provider": "openai",
                "model": "fixture-model",
                "max_calls": 1,
                "max_cost_usd": 1.0,
                "deadline_seconds": 120,
                "guardian_generation": old,
                "expires_at": NOW - 300,
            }
        )
    task_id, approval_id = str(uuid.uuid4()), str(uuid.uuid4())
    params = {
        "base_sha": recovery.SOURCE,
        "allowed_paths": ["bridge/app/realtime_voice.py"],
        "provider": "openai",
        "model": "fixture-model",
        "max_calls": 1,
        "max_cost_usd": 1.0,
        "deadline_seconds": 120,
    }
    raw = canonical(params).decode()
    ph = hashlib.sha256(raw.encode()).hexdigest()
    approval = {
        "request_ref": approval_id,
        "task_id": task_id,
        "parameters_sha256": ph,
        "guardian_generation": old,
        "expires_at": NOW - 300,
    }
    payload = {
        "action": "approve_development",
        "version": 1,
        "key_id": key_id,
        "request_id": approval_id,
        "task_id": task_id,
        "source_sha": recovery.SOURCE,
        "parameters_sha256": ph,
        "guardian_generation": old,
        "expires_at": NOW - 300,
        **{k: v for k, v in params.items() if k != "base_sha"},
    }
    ctrl.execute(
        "INSERT INTO tasks VALUES(?,?,?,?,?,0,NULL)",
        (task_id, "FAILED", raw, canonical(approval).decode(), '{"failure":"expired"}'),
    )
    ctrl.commit()
    # Use the real admission writer with a disposable owner signature. This
    # preserves the production distinction: operator peer 1000, root relay 0.
    signed_approval = {
        **payload,
        "signature": base64.b64encode(
            private.sign(DOMAIN + canonical(payload), ec.ECDSA(hashes.SHA256()))
        ).decode(),
    }
    broker = DevelopmentAdmissionBroker(
        adm, relay_uid=0, worker_uid=995, public_keys={key_id: public}, guardian=lambda: state
    )
    with monkeypatch.context() as clock:
        clock.setattr("time.time", lambda: NOW - 600)
        assert broker.approve(canonical(signed_approval), 0) == {
            "status": "approved",
            "approval_id": approval_id,
        }
    add(
        {
            "version": 1,
            "action": "activate_development",
            "request_id": str(uuid.uuid4()),
            "task_id": task_id,
            "approval_id": approval_id,
            "source_sha": recovery.SOURCE,
            "parameters_sha256": ph,
            "guardian_generation": old,
            "expires_at": NOW - 300,
        }
    )
    monkeypatch.setattr(recovery, "CASES", cases)
    value = SimpleNamespace(
        op=op,
        adm=adm,
        ctrl=ctrl,
        state=state,
        keys={key_id: public},
        task_id=task_id,
        approval_id=approval_id,
        bodies=bodies,
        requests=requests,
    )
    yield value
    ctrl.close()
    for ledger in ledgers:
        ledger.close()


def check(e):
    return recovery.proofs(e.op.db, e.adm.db, e.ctrl, e.state, e.keys, 1000, NOW)


def test_actual_historical_admission_entry_matches_broker_writer(tmp_path, monkeypatch):
    captured = json.loads(
        (Path(__file__).parent / "fixtures/historical_admission_audit.json").read_text()
    )
    row = captured["row"]
    event = row["entry"]
    assert row["hash"] == row["entry_sha256"] == hashlib.sha256(canonical(event)).hexdigest()
    root = tmp_path / "admission"
    root.mkdir(mode=0o700)
    ledger = Ledger(root / "operations.sqlite3", owner_uid=os.getuid())
    try:
        monkeypatch.setattr("time.time", lambda: event["at"])
        ledger.event(
            "accepted",
            event["request_id"],
            0,
            event["goal_id"],
            "approve_development",
            captured["historical_source"],
        )
        ledger.db.commit()
        raw, digest = ledger.db.execute("SELECT entry,hash FROM audit").fetchone()
        assert raw == canonical(event).decode() and digest == row["hash"]
        recovery.audit(ledger.db)
        recovery.verify_admission_audit(ledger.db, event["request_id"], event["goal_id"])
        # The original rejection was specifically the mistaken owner-peer check.
        assert event["actor_uid"] == 0 and event["actor_uid"] != 1000
    finally:
        ledger.close()


@pytest.mark.parametrize(
    "field,value",
    [
        ("actor_uid", 1000),
        ("actor_uid", 995),
        ("actor_uid", 1001),
        ("actor_uid", False),
        ("actor_uid", "0"),
        ("category", "completed"),
        ("category", "uncertain"),
        ("operation", "operator_control"),
        ("request_id", "unrelated"),
        ("goal_id", "unrelated-task"),
        ("source_sha", "0" * 40),
        ("result_hash", "a" * 64),
    ],
)
def test_admission_identity_rejects_even_rehashed_wrong_event(evidence, field, value):
    e = evidence
    event = json.loads(e.adm.db.execute("SELECT entry FROM audit").fetchone()[0])
    event[field] = value
    raw = canonical(event)
    e.adm.db.execute(
        "UPDATE audit SET entry=?,hash=?", (raw.decode(), hashlib.sha256(raw).hexdigest())
    )
    e.adm.db.commit()
    recovery.audit(e.adm.db)  # A valid hash chain is necessary, not sufficient.
    with pytest.raises(Denied, match="admission_audit"):
        check(e)


def test_duplicate_valid_admission_audit_is_not_ignored(evidence):
    e = evidence
    e.adm.event("accepted", e.approval_id, 0, e.task_id, "approve_development", recovery.SOURCE)
    e.adm.db.commit()
    recovery.audit(e.adm.db)
    with pytest.raises(Denied, match="admission_audit"):
        check(e)


@pytest.mark.parametrize("owner_uid", [0, 995, 1001])
def test_root_relay_does_not_replace_genuine_owner_identity(evidence, owner_uid):
    e = evidence
    with pytest.raises(Denied, match="call_binding"):
        recovery.proofs(e.op.db, e.adm.db, e.ctrl, e.state, e.keys, owner_uid, NOW)


def original(e):
    return [
        recovery.rows(db, "SELECT * FROM " + table + " ORDER BY rowid")
        for db, table in (
            (e.op.db, "calls"),
            (e.op.db, "audit"),
            (e.op.db, "development_product_requests"),
            (e.adm.db, "audit"),
            (e.adm.db, "development_admissions"),
            (e.ctrl, "tasks"),
            (e.ctrl, "calls"),
        )
    ]


def append(e):
    proof = check(e)
    recovery.append_receipts(
        e.op.db, proof, e.state, recovery.history(e.op.db, e.adm.db, e.ctrl), NOW
    )
    recovery.verify_receipts(e.op.db, check(e))


def test_append_preserves_all_original_evidence_and_spend_and_blocks_replay(evidence):
    e = evidence
    before = original(e)
    e.ctrl.execute(
        "INSERT INTO tasks VALUES(?,?,?,?,?,1,?)",
        ("unrelated", "REVIEW_REQUIRED", "{}", "{}", "{}", NOW - 100),
    )
    e.ctrl.execute(
        "INSERT INTO calls VALUES(?,?,?,?,?)", ("unrelated", "paid", "completed", 0.882, 0.0209195)
    )
    e.ctrl.commit()
    before = original(e)
    append(e)
    assert original(e) == before
    for request in e.requests.values():
        with pytest.raises(Denied, match="reconciliation_required"):
            e.op.completed(request.body, 1000)
        with pytest.raises(Denied, match="reconciliation_required"):
            e.op.reserve(request, 1000)
    assert all(
        p["successful"] is False and p["replay_permitted"] is False for p in check(e).values()
    )
    stored = recovery.rows(e.op.db, "SELECT * FROM " + recovery.TABLE)
    append(e)
    assert recovery.rows(e.op.db, "SELECT * FROM " + recovery.TABLE) == stored


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE calls SET status='completed'",
        "UPDATE calls SET status='running'",
        "UPDATE calls SET result='{}'",
        "UPDATE calls SET actor=1001",
        "UPDATE calls SET fingerprint='wrong'",
        "UPDATE development_product_requests SET body='{}'",
        "UPDATE audit SET hash='bad'",
        "DELETE FROM development_product_requests",
    ],
)
def test_changed_operator_evidence_blocks(evidence, mutation):
    evidence.op.db.execute(mutation)
    evidence.op.db.commit()
    with pytest.raises((Denied, ValueError, KeyError)):
        check(evidence)


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE tasks SET state='APPROVAL_REQUESTED'",
        "UPDATE tasks SET state='RUNNING'",
        "UPDATE tasks SET started_at=123",
        "UPDATE tasks SET provider_calls=1",
        "UPDATE tasks SET approval='{}'",
        "UPDATE tasks SET parameters='{}'",
        "DELETE FROM tasks",
    ],
)
def test_changed_task_evidence_blocks(evidence, mutation):
    evidence.ctrl.execute(mutation)
    evidence.ctrl.commit()
    with pytest.raises((Denied, KeyError)):
        check(evidence)


@pytest.mark.parametrize(
    "mutation",
    [
        "UPDATE development_admissions SET status='admitted'",
        "UPDATE development_admissions SET receipt='{}'",
        "UPDATE development_admissions SET fingerprint='bad'",
        "UPDATE development_admissions SET payload='{}'",
        "DELETE FROM development_admissions",
        "DELETE FROM audit",
        "UPDATE audit SET hash='bad'",
    ],
)
def test_changed_admission_evidence_blocks(evidence, mutation):
    evidence.adm.db.execute(mutation)
    evidence.adm.db.commit()
    with pytest.raises((Denied, KeyError)):
        check(evidence)


@pytest.mark.parametrize(
    "state", [{"trusted": False, "state": "STOPPED"}, {"trusted": True, "state": "ACTIVE"}]
)
def test_guardian_not_stopped_blocks(evidence, state):
    evidence.state.update(state)
    with pytest.raises(Denied, match="guardian"):
        check(evidence)


def test_current_generation_or_expiry_blocks(evidence):
    e = evidence
    with pytest.raises(Denied, match="not_expired"):
        recovery.proofs(e.op.db, e.adm.db, e.ctrl, e.state, e.keys, 1000, NOW - 500)
    e.state["generation"] = next(iter(e.bodies.values()))["guardian_generation"]
    with pytest.raises(Denied, match="not_revoked"):
        check(e)


def test_wrong_key_blocks(evidence):
    evidence.keys = {}
    with pytest.raises(Denied, match="signature"):
        check(evidence)


def test_missing_receipts_block_activation(evidence):
    with pytest.raises(Denied, match="receipt_missing"):
        recovery.verify_receipts(evidence.op.db, check(evidence))


def test_changed_receipt_and_partial_set_block(evidence):
    e = evidence
    append(e)
    e.op.db.execute("UPDATE " + recovery.TABLE + " SET sha256='bad'")
    e.op.db.commit()
    with pytest.raises(Denied, match="receipt_changed"):
        recovery.verify_receipts(e.op.db, check(e))
    e.op.db.execute(
        "DELETE FROM " + recovery.TABLE + " WHERE request_id=?", (next(iter(e.bodies)),)
    )
    e.op.db.commit()
    with pytest.raises(Denied, match="receipt_set"):
        append(e)


def test_changed_evidence_after_reconciliation_blocks(evidence):
    append(evidence)
    evidence.ctrl.execute("UPDATE tasks SET started_at=123")
    evidence.ctrl.commit()
    with pytest.raises(Denied):
        check(evidence)


def test_interrupt_rolls_back_entire_append(evidence):
    e = evidence
    e.op.db.execute(
        "CREATE TABLE "
        + recovery.TABLE
        + " (request_id TEXT PRIMARY KEY,evidence TEXT,sha256 TEXT)"
    )
    e.op.db.execute(
        "CREATE TRIGGER fail_receipt BEFORE INSERT ON "
        + recovery.TABLE
        + " WHEN (SELECT count(*) FROM "
        + recovery.TABLE
        + ")=1 BEGIN SELECT RAISE(ABORT,'injected interruption'); END;"
    )
    with pytest.raises(sqlite3.IntegrityError):
        append(e)
    assert e.op.db.execute("SELECT count(*) FROM " + recovery.TABLE).fetchone()[0] == 0
    e.op.db.execute("DROP TRIGGER fail_receipt")
    append(e)


def test_extra_unresolved_operation_blocks(evidence):
    e = evidence
    e.op.db.execute(
        "INSERT INTO calls VALUES('new','f',1000,'new','operator_control',?,'uncertain',NULL)",
        (recovery.SOURCE,),
    )
    e.op.db.commit()
    with pytest.raises(Denied, match="unexpected_unresolved_set"):
        check(e)


def test_unknown_spend_blocks(evidence):
    e = evidence
    e.ctrl.execute(
        "INSERT INTO calls VALUES(?,?,?,?,?)", (e.task_id, "unknown", "uncertain", 0.25, None)
    )
    e.ctrl.commit()
    with pytest.raises(Denied, match="spending_unknown"):
        check(e)


def test_local_owner_required(monkeypatch):
    monkeypatch.setattr(os, "geteuid", lambda: 1000)
    with pytest.raises(Denied, match="local_owner_required"):
        recovery.local({"operator_uid": 1000})


@pytest.fixture
def local_environment(evidence, monkeypatch):
    from contextlib import nullcontext
    from tools import autonomy_guardian as guardian
    import fcntl
    import subprocess

    e = evidence
    root = e.op.db.execute("PRAGMA database_list").fetchone()[2]
    from pathlib import Path

    base = Path(root).parent.parent
    # Disposable fixture paths are relocated into the production-shaped hierarchy.
    (base / "work").mkdir()
    controller = base / "work/supervised-development.sqlite3"
    with sqlite3.connect(controller) as target:
        e.ctrl.backup(target)
    controller.chmod(0o660)
    (base / "development-admission").mkdir()
    with sqlite3.connect(base / "development-admission/operations.sqlite3") as target:
        e.adm.db.backup(target)
    (base / "development-admission/operations.lock").touch(mode=0o600)
    fcntl.flock(e.op.lock_fd, fcntl.LOCK_UN)
    monkeypatch.setattr(recovery, "BASE", base)
    monkeypatch.setattr(os, "geteuid", lambda: 0)
    monkeypatch.setenv("SUDO_USER", "aaron")
    monkeypatch.setenv("SUDO_UID", "1000")
    monkeypatch.setattr(
        guardian,
        "Guardian",
        lambda: SimpleNamespace(lock=nullcontext, status=lambda: dict(e.state)),
    )
    monkeypatch.setattr(guardian, "trusted", lambda path: None)
    monkeypatch.setattr(guardian, "trusted_parents", lambda path: None)

    def read(path):
        db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)
        db.execute("PRAGMA query_only=ON")
        return db

    monkeypatch.setattr(recovery, "readonly_ledger", read)
    commands = []

    def run(args, **kwargs):
        commands.append(args)
        if args[0] == "/usr/bin/pgrep":
            return subprocess.CompletedProcess(args, 1, b"", b"")
        return subprocess.CompletedProcess(
            args, 0, "ActiveState=inactive\nMainPID=0\nControlPID=0\n", ""
        )

    monkeypatch.setattr(subprocess, "run", run)
    monkeypatch.setattr(recovery.time, "time", lambda: NOW)
    policy = {
        "operator_uid": 1000,
        "autonomy_uid": os.getuid(),
        "autonomy_gid": os.getgid(),
        "operator_public_keys": {
            key: base64.b64encode(value).decode() for key, value in e.keys.items()
        },
    }
    return e, policy, commands, base


def test_local_adapter_append_and_read_only_check(local_environment):
    e, policy, commands, base = local_environment
    before = original(e)
    with pytest.raises(Denied, match="receipt_missing"):
        recovery.local(policy)
    result = recovery.local(policy, append=True)
    assert result["original_outcomes_unchanged"] and result["replay_permitted"] is False
    assert original(e) == before
    data = (base / "operator/operations.sqlite3").read_bytes()
    assert recovery.local(policy) == result
    assert (base / "operator/operations.sqlite3").read_bytes() == data
    assert all(
        c[0] == "/usr/bin/pgrep" or c[:2] == ["/usr/bin/systemctl", "show"] for c in commands
    )


@pytest.mark.parametrize("active", ["service", "socket", "timer", "worker"])
def test_local_adapter_rejects_nonquiescence(local_environment, monkeypatch, active):
    import subprocess

    e, policy, commands, base = local_environment
    real = subprocess.run

    def run(args, **kwargs):
        if active == "worker" and args[0] == "/usr/bin/pgrep":
            return subprocess.CompletedProcess(args, 0, b"42", b"")
        if args[0] == "/usr/bin/systemctl" and args[2].endswith("." + active):
            return subprocess.CompletedProcess(
                args, 0, "ActiveState=active\nMainPID=42\nControlPID=0\n", ""
            )
        return real(args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run)
    with pytest.raises(Denied):
        recovery.local(policy, append=True)
    assert not e.op.db.execute(
        "SELECT 1 FROM sqlite_master WHERE name=?", (recovery.TABLE,)
    ).fetchone()


def test_local_adapter_refuses_wrong_controller_owner(local_environment, monkeypatch):
    e, policy, _, base = local_environment
    policy["autonomy_uid"] += 1
    with pytest.raises(Denied, match="controller_identity"):
        recovery.local(policy, append=True)


def test_local_adapter_refuses_symlink_controller(local_environment):
    e, policy, _, base = local_environment
    path = base / "work/supervised-development.sqlite3"
    path.rename(base / "moved.sqlite3")
    path.symlink_to(base / "moved.sqlite3")
    with pytest.raises(Denied, match="controller_identity"):
        recovery.local(policy, append=True)


def test_receipt_trigger_cannot_modify_original_history(evidence):
    e = evidence
    before = original(e)
    e.op.db.execute(
        "CREATE TABLE "
        + recovery.TABLE
        + " (request_id TEXT PRIMARY KEY,evidence TEXT,sha256 TEXT)"
    )
    e.op.db.execute(
        "CREATE TRIGGER change_history AFTER INSERT ON "
        + recovery.TABLE
        + " BEGIN UPDATE calls SET status='completed'; END;"
    )
    with pytest.raises(Denied, match="original_history_changed"):
        append(e)
    assert original(e) == before
    assert e.op.db.execute("SELECT count(*) FROM " + recovery.TABLE).fetchone()[0] == 0


def test_forged_proof_with_recomputed_checksum_is_rejected(evidence):
    e = evidence
    append(e)
    row = e.op.db.execute(
        "SELECT request_id,evidence FROM " + recovery.TABLE + " LIMIT 1"
    ).fetchone()
    value = json.loads(row[1])
    value["proof"]["successful"] = True
    e.op.db.execute(
        "UPDATE " + recovery.TABLE + " SET evidence=?,sha256=? WHERE request_id=?",
        (canonical(value).decode(), recovery.digest(value), row[0]),
    )
    e.op.db.commit()
    with pytest.raises(Denied, match="receipt_changed"):
        recovery.verify_receipts(e.op.db, check(e))


def test_invalid_signature_is_rejected_even_with_matching_fixture_pin(evidence, monkeypatch):
    e = evidence
    key = next(iter(e.bodies))
    body = dict(e.bodies[key])
    body["signature"] = "aW52YWxpZA=="
    raw = canonical(body).decode()
    e.op.db.execute("UPDATE development_product_requests SET body=? WHERE id=?", (raw, key))
    e.op.db.commit()
    monkeypatch.setitem(recovery.CASES, key, hashlib.sha256(raw.encode()).hexdigest())
    with pytest.raises(Denied, match="signature"):
        check(e)


def test_service_restart_retains_uncertain_outcomes_and_rejects_replay(evidence, tmp_path):
    import shutil

    e = evidence
    append(e)
    directory = tmp_path / "restart"
    directory.mkdir(mode=0o700)
    path = directory / "operations.sqlite3"
    source = e.op.db.execute("PRAGMA database_list").fetchone()[2]
    shutil.copyfile(source, path)
    path.chmod(0o600)
    restarted = Ledger(path, owner_uid=os.getuid())
    try:
        recovery.verify_receipts(restarted.db, check(e))
        for request in e.requests.values():
            with pytest.raises(Denied, match="reconciliation_required"):
                restarted.reserve(request, 1000)
        assert {r[0] for r in restarted.db.execute("SELECT status FROM calls")} == {"uncertain"}
    finally:
        restarted.close()


def test_worker_scope_cannot_edit_recovery_or_history_gate():
    from tools.supervised_development_scope import editable_path

    assert not editable_path("tools/supervised_development_reconciliation.py")
    assert not editable_path("tools/autonomy_broker_runtime.py")
