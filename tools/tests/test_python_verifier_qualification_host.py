"""No sudo or services in these tests; validate the authenticated procedure's bounds."""

import copy
import io
import json
from pathlib import Path
import tarfile

import pytest

from tools import supervised_development_qualification_host as host


def archive(files, *, kind=tarfile.REGTYPE):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w") as stream:
        for name, raw in files.items():
            entry = tarfile.TarInfo(name)
            entry.type = kind
            entry.size = len(raw) if kind == tarfile.REGTYPE else 0
            entry.linkname = "/etc/passwd" if kind != tarfile.REGTYPE else ""
            stream.addfile(entry, io.BytesIO(raw) if entry.size else None)
    return output.getvalue()


def inputs():
    return {
        "source.bundle": b"bundle fixture",
        "retained.json": b"{}",
        "reviewed/tools/supervised_development_qualification.py": b"# fixture",
    }


def test_unpack_preserves_exact_bytes_and_read_only_inputs(tmp_path):
    files = inputs()
    host.unpack(archive(files), {"files": {k: host.digest(v) for k, v in files.items()}}, tmp_path)
    for name, raw in files.items():
        assert (tmp_path / name).read_bytes() == raw
        assert (tmp_path / name).stat().st_mode & 0o222 == 0


@pytest.mark.parametrize(
    "attack", ["parent", "absolute", "symlink", "hardlink", "digest", "extra", "missing"]
)
def test_archive_rejects_untrusted_inputs(tmp_path, attack):
    files = inputs()
    expected = {k: host.digest(v) for k, v in files.items()}
    kind = tarfile.REGTYPE
    if attack in ("parent", "absolute"):
        name = "../escaped" if attack == "parent" else "/escaped"
        files[name] = b"no"
        expected[name] = host.digest(b"no")
    elif attack == "symlink":
        kind = tarfile.SYMTYPE
    elif attack == "hardlink":
        kind = tarfile.LNKTYPE
    elif attack == "digest":
        files["retained.json"] = b"changed"
    elif attack == "extra":
        files["extra"] = b"extra"
    else:
        files.pop("retained.json")
    with pytest.raises(RuntimeError):
        host.unpack(archive(files, kind=kind), {"files": expected}, tmp_path)


def test_transient_unit_copies_production_restrictions_without_live_authority():
    args = host.unit_arguments(
        Path("/run/jarvis-pr169-qualification-test"), 995, 980, Path("/opt/sealed/bin/python")
    )
    properties = [args[i + 1] for i, arg in enumerate(args) if arg == "--property"]
    values = dict(value.split("=", 1) for value in properties)
    for name, expected in host.EXPECTED.items():
        if name != "CPUQuotaPerSecUSec":
            assert values[name] == expected
    assert values["CPUQuota"] == "400%"
    assert values["RuntimeMaxSec"] == "420"
    assert values["PrivateNetwork"] == "yes"
    assert values["ReadWritePaths"] == "/run/jarvis-pr169-qualification-test/output"
    assert "-/etc/jarvis-supervised-provider" in values["InaccessiblePaths"]
    assert "-/run/jarvis-autonomy-broker" in values["InaccessiblePaths"]
    assert "EnvironmentFile" not in values and "User" not in values
    assert "os.setgroups([]); os.setgid(gid); os.setuid(uid)" in host.DROP_CODE
    assert "execve" in host.DROP_CODE


@pytest.mark.parametrize("active", ["active", "inactive", "failed", "unknown"])
@pytest.mark.parametrize("reviewed", [False, True])
def test_execution_boundary_never_exempts_worker_from_guardian(monkeypatch, active, reviewed):
    from types import SimpleNamespace

    raw = b"fixture of reviewed Guardian"
    monkeypatch.setattr(host, "GUARDIAN_SOURCE_SHA", host.digest(raw))
    monkeypatch.setattr(host, "read_regular", lambda path: raw if reviewed else b"changed")
    monkeypatch.setattr(host.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=995))
    monkeypatch.setattr(host, "properties", lambda *args: {"ActiveState": active, "MainPID": "123"})
    value = host.execution_boundary()
    assert value["supported"] is False
    assert value["worker_host_uid"] == 995
    assert value["reviewed_uid_fence"] == reviewed
    assert value["reason"] == (
        "guardian_stopped_fences_worker_host_uid"
        if reviewed and active == "active"
        else "no_reviewed_safe_actual_worker_qualification_boundary"
    )


def test_reviewed_guardian_fences_host_uid_without_diagnostic_exception(monkeypatch):
    from tools import autonomy_guardian as guardian
    from unittest.mock import Mock

    systemctl, process = Mock(), Mock()
    monkeypatch.setattr(guardian, "fixed_systemctl", systemctl)
    monkeypatch.setattr(guardian, "identity", lambda: 995)
    monkeypatch.setattr(guardian.subprocess, "run", process)
    guardian.terminate_autonomy()
    assert process.call_args.args[0] == ["/usr/bin/pkill", "-KILL", "-u", "995"]
    assert systemctl.call_count == 2


def preservation_fixture(monkeypatch):
    state = {
        "guardian": {"state": "STOPPED"},
        "protected_files": {"config": "sha"},
        "reconciliation_receipts": {"receipts": "sha"},
        "guardian_audit": {"entries": 1, "tip_sha256": "tip"},
    }
    records = {
        "journal": {
            name: {"schema": "schema", "columns": ["body"], "records": [(1, "original")]}
            for name in ("audit", "calls", "development_reconciliations")
        },
        "absent": None,
    }
    monkeypatch.setattr(
        host, "read_regular", lambda *a, **k: json.dumps({"hash": "tip"}).encode() + b"\n"
    )
    return state, records


def test_legitimate_audit_append_preserves_all_original_evidence(monkeypatch):
    before, old = preservation_fixture(monkeypatch)
    current = copy.deepcopy(old)
    current["journal"]["audit"]["records"].append((2, "new audit"))
    result = host.preserved(before, before, old, current)
    assert result == {
        "original_records_preserved": True,
        "new_verified_audit_rows": {"journal:audit": 1},
    }


@pytest.mark.parametrize(
    "attack", ["edit", "delete", "spend", "receipt", "schema", "absent", "guardian", "config"]
)
def test_preservation_rejects_historical_or_authority_changes(monkeypatch, attack):
    before, old = preservation_fixture(monkeypatch)
    after, current = copy.deepcopy(before), copy.deepcopy(old)
    if attack == "edit":
        current["journal"]["audit"]["records"][0] = (1, "changed")
    elif attack == "delete":
        current["journal"]["calls"]["records"].clear()
    elif attack == "spend":
        current["journal"]["calls"]["records"].append((2, "new call"))
    elif attack == "receipt":
        current["journal"]["development_reconciliations"]["records"][0] = (1, "changed")
    elif attack == "schema":
        current["journal"]["audit"]["schema"] = "other"
    elif attack == "absent":
        current["absent"] = {}
    elif attack == "guardian":
        after["guardian"]["state"] = "ACTIVE"
    else:
        after["protected_files"]["config"] = "changed"
    with pytest.raises(RuntimeError):
        host.preserved(before, after, old, current)


@pytest.mark.parametrize("coordinator", [0, 1000])
def test_status_client_uses_owner_identity_without_changing_guardian_policy(
    monkeypatch, coordinator
):
    from types import SimpleNamespace
    import subprocess

    status = {
        "state": "STOPPED",
        "trusted": True,
        "generation": "aee59735-0fe0-4404-b227-f2f578cec6ce",
    }
    monkeypatch.setattr(host.os, "geteuid", lambda: coordinator)
    monkeypatch.setattr(
        host.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=1000, pw_gid=1000)
    )
    calls = []

    def run(command, **kwargs):
        calls.append((command, kwargs))
        assert command == ["/usr/bin/python3", "-I", "-B", "-c", host.GUARDIAN_PROBE]
        assert set(kwargs["env"]) == {"PATH", "HOME", "LANG"}
        assert kwargs["stdin"] == subprocess.DEVNULL and kwargs["timeout"] == 5
        if coordinator == 0:
            assert (
                kwargs["user"] == 1000 and kwargs["group"] == 1000 and kwargs["extra_groups"] == []
            )
        else:
            assert not {"user", "group", "extra_groups"} & kwargs.keys()
        return SimpleNamespace(
            returncode=0, stdout=json.dumps({"requester_uid": 1000, "guardian": status}), stderr=""
        )

    monkeypatch.setattr(host.subprocess, "run", run)
    assert host.guardian() == status
    assert len(calls) == 1


@pytest.mark.parametrize(
    "failure", ["wrong_actor", "untrusted", "active", "probe_error", "worker_caller"]
)
def test_status_probe_cannot_turn_denial_into_readiness(monkeypatch, failure):
    from types import SimpleNamespace

    monkeypatch.setattr(host.os, "geteuid", lambda: 995 if failure == "worker_caller" else 0)
    monkeypatch.setattr(
        host.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=1000, pw_gid=1000)
    )
    value = {
        "requester_uid": 0 if failure == "wrong_actor" else 1000,
        "guardian": {
            "state": "ACTIVE" if failure == "active" else "STOPPED",
            "trusted": failure != "untrusted",
            "generation": "aee59735-0fe0-4404-b227-f2f578cec6ce",
        },
    }

    def run(*args, **kwargs):
        assert failure != "worker_caller", "Worker caller must not obtain owner proxy"
        return SimpleNamespace(
            returncode=1 if failure == "probe_error" else 0,
            stdout=json.dumps(value),
            stderr="fixed diagnostic failure",
        )

    monkeypatch.setattr(host.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        host.guardian()


def snapshot_fixture(monkeypatch):
    from types import SimpleNamespace

    paths = [Path("/journal-" + str(i)) for i in range(6)]
    journals = {
        p: None
        if i in (3, 4)
        else {"calls": {"schema": "schema", "columns": ["body"], "records": [(1, "original")]}}
        for i, p in enumerate(paths)
    }
    journals[paths[0]]["development_reconciliations"] = {
        "schema": "schema",
        "columns": ["body"],
        "records": [(i, "receipt") for i in range(1, 5)],
    }
    original = {"sections": {}}
    for i, p in enumerate(paths):
        original["sections"]["journal_" + str(i)] = {
            "ok": i not in (3, 4),
            "evidence": {"calls": {"matching_rows": [{"rowid": 1, "body": "original"}]}},
        }
    helper = SimpleNamespace(
        DATABASES=paths,
        PROTECTED_PINS={"/configuration": "oldpin"},
        _COPY_ROOTS=[],
        journal_records=lambda p: copy.deepcopy(journals[p]),
        record_fingerprints=lambda v: (
            None if v is None else {"digest": host.digest(json.dumps(v, sort_keys=True).encode())}
        ),
        broker_audit_chains=lambda: {"valid": True},
        guardian_audit=lambda: {"entries": 1, "tip_sha256": "tip"},
    )
    monkeypatch.setattr(host, "read_regular", lambda p: b"protected fixture")
    monkeypatch.setattr(
        host, "guardian", lambda: {"state": "STOPPED", "trusted": True, "generation": "fixture"}
    )
    return helper, original, journals


def test_partial_snapshot_retains_journals_and_collects_other_failures(monkeypatch):
    helper, original, _ = snapshot_fixture(monkeypatch)

    def status_failure():
        raise RuntimeError("owner status probe rejected")

    def audit_failure():
        raise RuntimeError("broker audit rejected")

    monkeypatch.setattr(host, "guardian", status_failure)
    helper.broker_audit_chains = audit_failure
    evidence = {}
    checkpoints = []
    with pytest.raises(RuntimeError, match="guardian, broker_audits"):
        host.snapshot(
            helper, original, evidence, lambda: checkpoints.append(copy.deepcopy(evidence))
        )
    assert evidence["original_task_and_spending_rows_preserved"] is True
    assert len(evidence["journals"]) == 6
    assert evidence["reconciliation_receipts"]
    assert evidence["protected_files"]["/configuration"]
    assert evidence["checks"]["guardian"]["ok"] is False
    assert evidence["checks"]["broker_audits"]["ok"] is False
    assert evidence["checks"]["guardian_audit"]["ok"] is True
    assert any(
        "journal_0" in p.get("checks", {}) and "journal_1" not in p["checks"] for p in checkpoints
    )


def test_snapshot_identifies_changed_historical_row_and_continues_independent_checks(monkeypatch):
    helper, original, journals = snapshot_fixture(monkeypatch)
    journals[helper.DATABASES[1]]["calls"]["records"] = [(1, "altered")]
    evidence = {}
    with pytest.raises(RuntimeError, match="journal_1"):
        host.snapshot(helper, original, evidence, lambda: None)
    assert "calls#1" in evidence["checks"]["journal_1"]["error"]["message"]
    assert evidence["original_task_and_spending_rows_preserved"] is False
    assert evidence["checks"]["journal_5"]["ok"] is True
    assert evidence["checks"]["guardian_audit"]["ok"] is True


def test_complete_snapshot_preserves_records_for_comparison(monkeypatch):
    helper, original, journals = snapshot_fixture(monkeypatch)
    evidence = {}
    assert host.snapshot(helper, original, evidence, lambda: None) == {
        str(k): v for k, v in journals.items()
    }
    assert all(check["ok"] for check in evidence["checks"].values())


@pytest.mark.parametrize(
    "attack", ["none", "wrong_peer", "stale", "duplicate", "oversized", "unknown", "bad_generation"]
)
def test_probe_program_enforces_kernel_peer_challenge_and_bounded_unique_json(
    monkeypatch, capsys, attack
):
    import socket
    from developer_gateway.tests.test_guardian_status_client import Connection, STOPPED, UNKNOWN

    values = {}
    if attack == "wrong_peer":
        values["peer"] = (2, 0, 0)
    elif attack == "stale":
        values["stale"] = True
    elif attack == "duplicate":
        values["raw"] = (
            b'{"state":"ACTIVE","state":"STOPPED","trusted":true,"generation":"00000000-0000-0000-0000-000000000001"}'
        )
    elif attack == "oversized":
        values["raw"] = b"x" * 257
    elif attack == "unknown":
        values["result"] = UNKNOWN
    elif attack == "bad_generation":
        values["result"] = {**STOPPED, "generation": "invalid"}
    connection = Connection(**values)
    monkeypatch.setattr(socket, "socket", lambda *a: connection)
    if attack == "none":
        exec(compile(host.GUARDIAN_PROBE, "fixed_probe", "exec"), {})
        assert json.loads(capsys.readouterr().out)["guardian"] == STOPPED
    else:
        with pytest.raises((RuntimeError, ValueError)):
            exec(compile(host.GUARDIAN_PROBE, "fixed_probe", "exec"), {})
        assert capsys.readouterr().out == ""


@pytest.mark.parametrize("preflight_failure", [False, True])
@pytest.mark.parametrize("boundary_failure", [False, True])
def test_complete_host_procedure_is_gated_and_retains_each_prerequisite(
    tmp_path, monkeypatch, capsys, preflight_failure, boundary_failure
):
    from types import SimpleNamespace
    from tools import supervised_development_environment as environment

    helper, original, _ = snapshot_fixture(monkeypatch)
    limits = {
        "budget_microusd": 1000000,
        "max_cost_microusd": 250000,
        "max_calls": 1,
        "deadline_seconds": 120,
        "mobile_verification_seconds": 300,
    }
    original.update(task_id="fixed-offline-task")
    original["sections"].update(
        owner_approval={"ok": True, "evidence": {"current_limits": limits}},
        retained_workspaces={"ok": True, "evidence": []},
    )
    original_raw = json.dumps(original).encode()
    original_path = tmp_path / "original.json"
    original_path.write_bytes(original_raw)
    replay = {
        "task_id": original["task_id"],
        "sections": {
            "owner_approval": {
                "ok": True,
                "evidence": {"signed_terms": {"source_sha": host.CANONICAL}},
            },
            "retained_workspaces": original["sections"]["retained_workspaces"],
        },
    }
    files = inputs()
    files["retained.json"] = json.dumps(replay).encode()
    raw = archive(files)
    ap = tmp_path / "inputs.tar"
    ap.write_bytes(raw)
    manifest = {
        "review_sha": "a" * 40,
        "canonical_sha": host.CANONICAL,
        "original_report": str(original_path),
        "files": {k: host.digest(v) for k, v in files.items()},
    }
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps(manifest))
    monkeypatch.setattr(host, "EVIDENCE_SHA", host.digest(original_raw))
    monkeypatch.setattr(
        host.sys,
        "argv",
        [
            "qualification",
            "--archive",
            str(ap),
            "--archive-sha",
            host.digest(raw),
            "--manifest",
            str(mp),
            "--manifest-sha",
            host.digest(mp.read_bytes()),
        ],
    )
    monkeypatch.setenv("SUDO_USER", "aaron")
    monkeypatch.setenv("SUDO_UID", "1000")
    monkeypatch.setattr(host.os, "geteuid", lambda: 0)
    monkeypatch.setattr(host.os, "umask", lambda value: 0o077)
    monkeypatch.setattr(host.os, "chown", lambda *a, **k: None)
    monkeypatch.setattr(
        host.pwd,
        "getpwnam",
        lambda name: SimpleNamespace(
            pw_uid=1000 if name == "aaron" else 995, pw_gid=1000 if name == "aaron" else 980
        ),
    )
    created = []

    def temporary(*, prefix, dir):
        path = tmp_path / (prefix + str(len(created)))
        path.mkdir()
        created.append(path)
        return str(path)

    monkeypatch.setattr(host.tempfile, "mkdtemp", temporary)
    policy = {
        "autonomy_uid": 995,
        "autonomy_gid": 980,
        "operator_uid": 1000,
        "bounded_improvements": limits,
    }

    def read(path, bound=0):
        if str(path) == "/etc/jarvis-autonomy/broker.json":
            return json.dumps(policy).encode()
        if str(path) == "/var/lib/jarvis-autonomy-guardian/audit/events.jsonl":
            return b'{"hash":"tip"}\n'
        if str(path) == "/configuration":
            return b"protected fixture"
        return path.read_bytes()

    monkeypatch.setattr(host, "read_regular", read)
    monkeypatch.setattr(host, "installed_reader", lambda: helper)
    monkeypatch.setattr(
        host,
        "properties",
        lambda *a: {**host.EXPECTED, **({"MemoryMax": "1"} if preflight_failure else {})},
    )

    def sealed():
        if preflight_failure:
            raise RuntimeError("sealed environment fixture failure")
        return Path("/opt/sealed/bin/python3.14")

    monkeypatch.setattr(environment, "verify_worker_environment", sealed)
    # A supported boundary exists only in this control-flow fixture. Production
    # has no STOPPED-worker exception; this test is not a qualification.
    monkeypatch.setattr(
        host,
        "execution_boundary",
        lambda: {
            "supported": not boundary_failure,
            "reason": "guardian_stopped_fences_worker_host_uid",
        },
    )
    if preflight_failure:

        def unavailable():
            raise RuntimeError("Guardian owner probe fixture failure")

        monkeypatch.setattr(host, "guardian", unavailable)
    calls = []

    def execute(args, **kwargs):
        assert not (preflight_failure or boundary_failure), "Failed preflight must prevent launch"
        assert args[0] == "/usr/bin/systemd-run"
        calls.append(args)
        stage = created[1]
        proof = stage / "output/qualification/qualification.json"
        proof.parent.mkdir()
        proof.write_text('{"environment_qualified":true}')
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(host.subprocess, "run", execute)
    result = host.main()
    report = json.loads((created[0] / "report.json").read_text())
    assert report["before"]["original_task_and_spending_rows_preserved"] is True
    assert len(report["before"]["journals"]) == 6
    assert report["before"]["checks"]["guardian_audit"]["ok"] is True
    assert report["checks"]["identity_and_limits"]["ok"] is True
    blocked = preflight_failure or boundary_failure
    assert report["qualification_launch_attempted"] == (not blocked)
    assert len(calls) == (0 if blocked else 1)
    if blocked:
        assert result == 1 and report["status"] == "BLOCKED"
        expected = (
            {"snapshot_before", "production_resources", "sealed_environment"}
            if preflight_failure
            else set()
        )
        if boundary_failure:
            expected.add("execution_boundary")
        assert {k for k, v in report["checks"].items() if not v["ok"]} == expected
        assert report["phase"] == "read_only_preflight"
        assert report["after"]["checks"]["guardian_audit"]["ok"] is True
    else:
        assert result == 0 and report["status"] == "PASS"
        assert report["steps"]["protected_evidence_preserved"] == "PASS"
    assert original_path.read_bytes() == original_raw
    assert "ALPHA52_PR169_QUALIFICATION=" + report["status"] in capsys.readouterr().out
