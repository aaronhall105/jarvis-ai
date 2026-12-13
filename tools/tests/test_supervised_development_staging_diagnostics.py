"""No VM, system install, real broker, provider, or administrative operation."""

import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace as NS
import uuid

import pytest

from tools import supervised_development_staging_diagnostics as diag
from tools import supervised_development_staging_deadline as deadline
from tools import supervised_development_staging_probe as probe
from tools import supervised_development_staging_io as wire
from tools import supervised_development_staging_scenarios as driver
from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_prepare as prepare
from tools import supervised_development_staging_launcher as launcher
from tools import supervised_development_staging_campaign as campaign
from tools.tests.test_supervised_development_staging_driver import Realm


def manifest():
    return {
        **diag.contract(),
        "evidence_class": diag.CLASS,
        "harness_source": "f" * 40,
        "media_sha256": "1" * 64,
        "diagnostics": diag.scope("f" * 40, "1" * 64),
        "driver_failure": {"retained": True},
    }


@pytest.mark.parametrize(
    "field",
    [
        "id",
        "schema",
        "seconds",
        "phases",
        "simulated_driver_contracts",
        "external_spend_microusd",
        "production_authority",
        "formal_credit",
        "single_use",
        "base_reboots",
        "automatic_retries",
        "unapproved_command",
    ],
)
def test_scope_mismatch_blocks_before_effect(field):
    app = manifest()
    diag.verify_mode(app, True)
    app.update(scenario=diag.BROKER)
    app["diagnostics"][field] = "modified"
    with pytest.raises(ValueError):
        diag.verify_mode(app, True)
    with pytest.raises(ValueError):
        diag.verify_seed(app)


@pytest.mark.parametrize(
    "key",
    [
        "limits",
        "guest",
        "host",
        "scenarios",
        "production_authority",
        "fixture_transport",
        "paid_provider_calls",
        "qualification",
        "evidence_class",
        "controller_properties",
        "canonical_source",
        "candidate_source",
    ],
)
def test_profile_cannot_expand_authority(key):
    m = manifest()
    m[key] = None
    with pytest.raises(ValueError):
        diag.verify_mode(m, True)


def test_modes_are_disjoint():
    m = manifest()
    assert sum(diag.CAPS.values()) == 3600 and list(diag.CAPS.values()) == [
        900,
        300,
        600,
        600,
        1200,
    ]
    with pytest.raises(ValueError):
        diag.verify_mode(m, False)
    del m["diagnostics"]
    with pytest.raises(ValueError):
        diag.verify_mode(m, True)
    with pytest.raises(ValueError):
        diag.verify_mode(m, False)
    with pytest.raises(ValueError):
        diag.summary([{"scenario": diag.SCENARIOS[0], "status": "PASS"}])
    assert (
        diag.summary([{"scenario": diag.INFRA, "status": "PASS"}])["phases"][0]["status"]
        == "BLOCKED"
    )


def test_intent_exclusive_even_if_vm_and_journal_are_missing(tmp_path, monkeypatch):
    h = NS(ROOT=tmp_path / "root", ROOT_PARENT=tmp_path, EVIDENCE=tmp_path)
    monkeypatch.setattr(deadline, "trusted", lambda p: None)
    monkeypatch.setattr(deadline.shutil, "disk_usage", lambda p: NS(free=400 * 1024**3))
    end = deadline.clock() + 60
    app = manifest()
    deadline.consume(h, app, "a" * 64, end)
    (first,) = tmp_path.iterdir()
    raw = first.read_bytes()
    for _ in range(3):
        with pytest.raises(FileExistsError):
            deadline.consume(h, app, "a" * 64, end)
    assert first.read_bytes() == raw
    h.ROOT.mkdir()
    first.unlink()
    with pytest.raises(RuntimeError, match="already_used"):
        deadline.consume(h, app, "a" * 64, end)


def test_phase_and_absolute_deadline(monkeypatch):
    now = [100.0]
    monkeypatch.setattr(deadline, "clock", lambda: now[0])
    for phase, cap in diag.CAPS.items():
        assert deadline.phase_end(3700, phase) == 100 + cap
        assert deadline.phase_end(125, phase) == 125
    for end in (99, 100, 3701, float("nan")):
        with pytest.raises((ValueError, TimeoutError)):
            deadline.remaining(end)
    with pytest.raises(TimeoutError):
        with deadline.guard(150):
            now[0] = 151


@pytest.mark.parametrize("limit", [0, -1, 2401, True, 1.2, "123"])
def test_manager_deadline_validation(limit):
    with pytest.raises(RuntimeError):
        host.vm_unit(str(uuid.uuid4()), seconds=limit)


def test_bounded_unit_preserves_all_hardening():
    run = str(uuid.uuid4())
    for bound in diag.CAPS.values():
        new = host.vm_unit(run, seconds=bound)
        assert new == host.vm_unit(run).replace("RuntimeMaxSec=2400", f"RuntimeMaxSec={bound}")
        assert "Restart=no" in new and "-nic none" in new


def test_template_pins_only_diagnostic_operation(tmp_path, monkeypatch):
    bundle = tmp_path / "fixture"
    sub = bundle / "media/source/tools"
    sub.mkdir(parents=True)
    template = Path(launcher.__file__)
    shutil.copyfile(template, sub / template.name)
    archive = bundle / "harness-source.tar"
    archive.write_bytes(b"fixture")
    pin = prepare.write_diagnostic_launcher(bundle, "a" * 64)
    target = Path(pin["launcher"])
    assert wire.sha_file(target) == pin["launcher_sha256"]
    code = target.read_text()
    assert str(bundle) in code and wire.sha_file(archive) in code and "a" * 64 in code
    assert "--install-and-qualify" not in code and "--diagnose" in code
    with pytest.raises(FileExistsError):
        prepare.write_diagnostic_launcher(bundle, "a" * 64)
    for args in ([], ["--install-and-qualify"], ["--diagnose", "--shell"]):
        monkeypatch.setattr(launcher.sys, "argv", ["test", *args])
        with pytest.raises(RuntimeError, match="unsupported"):
            launcher.main()


def fixture_output(names):
    return "".join(".DRIVER_RESULT " + json.dumps(name) + "\n" for name in names)


@pytest.mark.parametrize(
    "failure", ["exit", "duplicate", "missing", "reordered", "unknown", "bad_json"]
)
def test_driver_contract_gate(failure):
    names = list(diag.SCENARIOS)
    result = NS(stdout=fixture_output(names), stderr="", returncode=0)
    assert probe.contract_results(result) == names
    if failure == "exit":
        result.returncode = 1
    if failure == "duplicate":
        result.stdout += fixture_output(names[:1])
    if failure == "missing":
        result.stdout = fixture_output(names[1:])
    if failure == "reordered":
        result.stdout = fixture_output(names[::-1])
    if failure == "unknown":
        result.stdout = fixture_output(["unapproved", *names[1:]])
    if failure == "bad_json":
        result.stdout += "DRIVER_RESULT {}x"
    with pytest.raises((RuntimeError, ValueError)):
        probe.contract_results(result)


def test_fixed_runtime_contract_child():
    command = probe.contract_command()
    compile(command[-1], "contract-child", "exec")
    assert "--property=DynamicUser=yes" in command
    assert "--property=NoNewPrivileges=yes" in command
    assert "--property=PrivateNetwork=yes" in command
    assert "--property=RuntimeMaxSec=120" in command
    assert "--property=Restart=no" in command
    assert not any(p in command for p in ("/bin/sh", "/bin/bash"))


@pytest.mark.parametrize("fault", ["output", "timeout", "exception"])
def test_streams_survive_errors_and_timeouts(tmp_path, fault):
    cmd = [
        sys.executable,
        "-I",
        "-B",
        "-c",
        "import os;os.write(1,b'raw\\xff');os.write(2,b'err');raise SystemExit(7)",
    ]
    if fault == "output":
        result = probe.capture(tmp_path, subprocess.run, cmd, capture_output=True, timeout=5)
        assert result.returncode == 7
    else:

        def error(*a, **kwargs):
            if fault == "timeout":
                raise subprocess.TimeoutExpired("fixture", 1, output=b"raw\xff", stderr=b"err")
            raise OSError("fixture")

        with pytest.raises((OSError, subprocess.TimeoutExpired)):
            probe.capture(tmp_path, error, cmd, timeout=1)
    (where,) = tmp_path.iterdir()
    meta = wire.read_json(where / "result.json")
    if fault != "exception":
        assert (where / "stdout").read_bytes() == b"raw\xff" and (
            where / "stderr"
        ).read_bytes() == b"err"
    if fault != "output":
        assert "Traceback" in meta["error"]
    assert wire.sha_file(where / "stdout") == meta["stdout"]["sha256"]


@pytest.fixture
def isolated(tmp_path, monkeypatch):
    tmp_path.chmod(0o700)
    r = Realm(tmp_path, monkeypatch)
    monkeypatch.setattr(probe, "STATE", driver.STATE)
    monkeypatch.setattr(
        probe,
        "snapshot",
        lambda: dict(files=[1], journals=[2], units=[3], kernel="fixture", mounts=[4]),
    )

    def command(args, **kw):
        if args[0] == "/usr/bin/systemd-run":
            assert args == probe.contract_command()
            return NS(returncode=0, stdout=fixture_output(diag.SCENARIOS), stderr="")
        return r.command(args, **kw)

    driver.subprocess.run.side_effect = command
    try:
        yield r
    finally:
        r.controller.close()
        r.admission.close()
        r.operator.close()


def create_driver(r, phase):
    r.manifest.update(manifest(), scenario=phase)
    proof = {
        "run_id": r.manifest["run_id"],
        "source": r.manifest["harness_source"],
        "scenario": phase,
        "production_authority": False,
        "worker": 995,
        "key_id": r.kid,
        "status": "PASS",
        "checks": {k: r.kid for k in wire.READINESS_CHECKS},
    }
    d = probe.DiagnosticDriver(proof)
    if phase == diag.PYTHON:
        sample = {
            "nnp": "1",
            "gid": ["980"] * 4,
            "groups": [],
            "seccomp": "2",
            "capabilities": "0",
            "command": "entry.py development-worker fixture",
            "cgroup": driver.CONTROLLER,
            "executable": str(driver.PYTHON),
            "user_namespace": "a",
            "net_namespace": "b",
            "limits": "Max file size 1048576 1048576 bytes",
        }
        d.samples = [
            sample,
            {
                **sample,
                "command": "verification fixture",
                "user_namespace": "c",
                "net_namespace": "d",
                "limits": "Max file size 2097152 2097152 bytes\nMax open files 128 128 files",
            },
        ]
    return d


def decode(r, events=None):
    binding = {
        "scenario": r.manifest["scenario"],
        "run_id": r.manifest["run_id"],
        "source": r.manifest["harness_source"],
    }
    stream = diag.stream(r.manifest, **binding)
    stream.feed(r.wire if events is None else b"".join(map(wire.frame, events)))
    return stream.result(0)


@pytest.mark.parametrize("phase", diag.OVERLAYS)
def test_individual_probe_contract_with_controlled_substitutes(isolated, phase):
    r = isolated
    d = create_driver(r, phase)
    rc = d.execute()
    outcome = decode(r)
    assert rc == 0, outcome["events"][-1]["error"]
    assert outcome["status"] == diag.COMPLETE and outcome["qualification"] == "NOT_RUN"
    assert not outcome["production_authority"]
    assert len(outcome["events"][-1]["simulated_calls"]) == diag.CALLS[phase]
    assert r.stops >= 1 and driver.capture_root is None
    for name in diag.OPERATIONS[phase]:
        assert (d.directory / (name + ".intent.json")).exists() and (
            d.directory / (name + ".done.json")
        ).exists()
    assert (d.directory / "snapshot_after.json").exists()
    formal = wire.EvidenceStream(
        source=r.manifest["harness_source"], run_id=r.manifest["run_id"], scenario=phase
    )
    formal.feed(r.wire)
    assert formal.result(0)["status"] == "BLOCKED"
    for key, value in (
        ("guardian_stopped", False),
        ("status", "PASS"),
        ("real_spend_microusd", 1),
        ("diagnostic_id", "wrong"),
        ("elapsed_seconds", diag.CAPS[phase] + 1),
    ):
        events = copy.deepcopy(outcome["events"])
        events[-1][key] = value
        assert decode(r, events)["status"] == "BLOCKED"


@pytest.mark.parametrize("phase", diag.OVERLAYS)
def test_partial_probe_stops_without_replay_and_preserves_snapshot(isolated, phase, monkeypatch):
    d = create_driver(isolated, phase)

    def fail(*a, **kwargs):
        raise RuntimeError("injected probe fault")

    monkeypatch.setattr(
        d,
        {
            "probe_infrastructure": "contracts",
            "probe_broker": "negative_signature",
            "probe_mobile": "mobile",
            "probe_python": "python",
        }[phase],
        fail,
    )
    assert d.execute() == 1
    result = decode(isolated)
    assert result["status"] == "BLOCKED" and "injected probe fault" in result["events"][-1]["error"]
    assert len(list(d.directory.glob("*.intent.json"))) == 1
    assert not list(d.directory.glob("*.done.json"))
    assert isolated.stops == 1 and (d.directory / "snapshot_after.json").is_file()
    with pytest.raises(FileExistsError):
        create_driver(isolated, phase)


def test_report_propagates_failure_and_marks_remainder():
    results = [
        {"scenario": diag.INFRA, "status": diag.COMPLETE},
        {"scenario": diag.BROKER, "status": "BLOCKED", "error": "<unsafe>"},
    ]
    report = diag.summary(results)
    assert [r["status"] for r in report["phases"]] == [
        diag.COMPLETE,
        "BLOCKED",
        "NOT_RUN",
        "NOT_RUN",
    ]
    assert report["formal_credits"] == 0 and report["production_authority"] is False
    assert "&lt;unsafe&gt;" in diag.render(results, overall_status="BLOCKED", overall_error="")
    with pytest.raises(ValueError):
        diag.summary(results + [{"scenario": diag.PYTHON, "status": diag.COMPLETE}])


def test_host_rejects_qualification_for_diagnostic_launch(tmp_path):
    app = manifest()
    wire.save_new(
        tmp_path / "report.json",
        {"source": app["harness_source"], "status": "PASS", "scenario": diag.INFRA},
    )
    with pytest.raises(RuntimeError, match="diagnostic_mode_changed"):
        campaign.verify_vm_report(host, app, diag.INFRA, tmp_path, None)


@pytest.mark.parametrize("phase", diag.OVERLAYS)
def test_verified_host_report_bound_to_phase_and_terminal_state(isolated, tmp_path, phase):
    r = isolated
    d = create_driver(r, phase)
    assert d.execute() == 0
    result = decode(r)
    binding = {
        "scenario": phase,
        "source": r.manifest["harness_source"],
        "run_id": r.manifest["run_id"],
    }
    root = tmp_path / phase
    root.mkdir()
    private = root / "guest-state"
    private.mkdir()
    descriptor = {"run_id": binding["run_id"], "source": binding["source"]}
    wire.save_new(root / "runtime-unit.json", descriptor)
    wire.save_new(tmp_path / ("launch-" + phase + ".json"), descriptor)
    wire.save_new(root / "report.json", {**binding, **result})
    wire.save_new(
        private / "staging-owner.json",
        {"evidence": str(root), "scenario": phase, "source": binding["source"]},
    )
    wire.save_new(root / "started-unit.json", {"InvocationID": "fixture"})
    wire.save_new(
        root / "terminal-unit.json",
        {
            "InvocationID": "fixture",
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "MainPID": "0",
            "ExecMainCode": "1",
            "ExecMainStatus": "0",
            "Result": "success",
        },
    )
    (root / "serial.raw").write_bytes(r.wire)
    assert (
        campaign.verify_vm_report(host, r.manifest, phase, root, {"result": descriptor})["status"]
        == diag.COMPLETE
    )
    with (root / "serial.raw").open("ab") as f:
        f.write(b"partial")
    with pytest.raises(RuntimeError, match="serial_report_mismatch"):
        campaign.verify_vm_report(host, r.manifest, phase, root, {"result": descriptor})


@pytest.mark.parametrize("failure", ["start", "stop", "count", "duplicate", "incomplete"])
def test_record_mismatch_never_grants_completion(isolated, failure):
    r = isolated
    d = create_driver(r, diag.PYTHON)
    assert d.execute() == 0
    records = decode(r)["events"]
    if failure == "start":
        a, b = [e for e in records if e.get("name", "").startswith("starting_")]
        a["name"], b["name"] = b["name"], a["name"]
        records[-1]["assertions"] = [e["name"] for e in records if e["event"] == "assertion"]
    if failure == "stop":
        next(e for e in records if e.get("name") == "verified_probe_cleanup")["evidence"][
            "trusted_stop"
        ] = False
    if failure == "count":
        records[-1]["simulated_calls"].pop()
    if failure == "duplicate":
        calls = records[-1]["simulated_calls"]
        calls[1]["call_id"] = calls[0]["call_id"]
    if failure == "incomplete":
        next(e for e in records if e.get("name") == "snapshot_after")["evidence"].pop("journals")
    assert decode(r, records)["status"] == "BLOCKED"


def test_diagnostic_seed_carries_exact_runtime_ceiling(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "ROOT", tmp_path)
    root = tmp_path / "bundle/media/source/tools"
    root.mkdir(parents=True)
    (root / "supervised_development_staging_bootstrap.py").write_text("# fixture")
    value = {**manifest(), "runtime_seconds": 143}
    host.seed(value, str(uuid.uuid4()), diag.INFRA, tmp_path / "seed")
    config = json.loads((tmp_path / "seed/user-data").read_text().split("\n", 1)[1])
    run = json.loads(config["write_files"][0]["content"])
    assert run["diagnostics"] == value["diagnostics"] and run["runtime_seconds"] == 143
    diag.verify_seed(run)


def test_runtime_failure_after_launch_witness_never_reaches_second_vm(tmp_path):
    from tools.supervised_development_staging_journal import Journal

    state = tmp_path / "state"
    state.mkdir()
    unit = tmp_path / "unit"
    phase = diag.INFRA
    run_id = str(uuid.uuid4())
    value = {**manifest(), "diagnostic_end": deadline.clock() + 600}
    calls = []

    def vm(app, name, base, evidence, *, before_launch, known_units):
        assert app["phase_end"] <= deadline.clock() + 300
        evidence.mkdir()
        desc = {
            "run_id": run_id,
            "source": app["harness_source"],
            "runtime_seconds": 180,
            "content": host.vm_unit(run_id, seconds=180),
        }
        import hashlib

        desc["sha256"] = hashlib.sha256(desc["content"].encode()).hexdigest()
        wire.save_new(evidence / "runtime-unit.json", desc)
        before_launch(desc)
        calls.append(name)
        raise RuntimeError("lost VM report")

    h = NS(
        STATE=state,
        RUNTIME_UNIT=unit,
        vm_unit=host.vm_unit,
        run_vm=vm,
        expose_reports=lambda path: None,
        unit_state=lambda: {"ActiveState": "inactive", "MainPID": "0"},
    )
    journal = Journal(
        tmp_path / "journal.sqlite3", {"source": value["harness_source"]}, create=True
    )
    try:
        args = (h, value, journal, tmp_path, phase, Path("mock-base"), "a" * 64)
        with pytest.raises(RuntimeError, match="lost VM report"):
            campaign.run_stage(*args)
        for _ in range(3):
            assert campaign.run_stage(*args)["status"] == "BLOCKED"
        assert calls == [phase]
        assert journal.stage(phase)["event"] == "INTERRUPTED"
    finally:
        journal.close()


@pytest.mark.parametrize("phase", diag.OVERLAYS)
def test_relabelled_diagnostic_cannot_qualify(isolated, phase):
    r = isolated
    assert create_driver(r, phase).execute() == 0
    records = decode(r)["events"]
    records[-1]["status"] = "PASS"
    for event in records:
        event["scenario"] = diag.SCENARIOS[0]
    records[0]["evidence"]["scenario"] = diag.SCENARIOS[0]
    formal = wire.EvidenceStream(
        source=r.manifest["harness_source"], run_id=r.manifest["run_id"], scenario=diag.SCENARIOS[0]
    )
    formal.feed(b"".join(map(wire.frame, records)))
    assert formal.result(0)["status"] == "BLOCKED"


def test_text_decoding_does_not_lose_original_bytes(tmp_path):
    result = probe.capture(
        tmp_path,
        subprocess.run,
        [sys.executable, "-I", "-c", "import os; os.write(1,bytes([255]))"],
        timeout=5,
        capture_output=True,
        text=True,
        errors="replace",
    )
    assert result.stdout == "\ufffd"
    (where,) = tmp_path.iterdir()
    assert (where / "stdout").read_bytes() == b"\xff"


@pytest.mark.parametrize("available", [True, False])
def test_original_bad_fixture_blocks_before_second_grant(isolated, monkeypatch, available):
    d = create_driver(isolated, diag.PYTHON)
    write = driver.write_new

    def old_fixture(path, data, mode):
        if path.parent == driver.FIXTURES:
            payload = json.loads(data)
            fixture = payload["fixture"]
            response = json.loads(fixture["response"])
            (edit,) = response["edits"]
            edit["new_text"] = (
                edit["old_text"] + "\n# Isolated staging qualification; no behaviour change.\n"
            )
            fixture["response"] = json.dumps(response)
            data = driver.encoded(payload)
        write(path, data, mode)

    monkeypatch.setattr(driver, "write_new", old_fixture)
    if not available:

        def unreadable(*args):
            raise PermissionError("private data must not be exported")

        monkeypatch.setattr(driver, "verification_failure", unreadable)
    assert d.execute() == 1
    outcome = decode(isolated)
    assert outcome["status"] == "BLOCKED" and outcome["qualification"] == "NOT_RUN"
    events = outcome["events"]
    (first,) = [e for e in events if e["event"] == "assertion" and not e["passed"]]
    assert first["name"] == "complete_pipeline_ready_for_owner_release"
    final = events[-1]
    (task,) = final["task_records"]
    assert task["state"] == "FAILED" and task["provider_calls"] == 1
    assert d.grants == 1 and len(final["simulated_calls"]) == 1 and isolated.stops == 1
    assert not (d.directory / "reject_defect.intent.json").exists()
    error = final["error"]
    cause = "verification evidence unavailable or inconsistent"
    if available:
        assert first["evidence"]["verification_rejected"] == {
            "check": "ruff_format",
            "returncode": 1,
        }
        cause = "candidate ruff_format returned 1"
    else:
        assert "verification_rejected" not in first["evidence"]
        assert "private data" not in error
    assert error.index(cause) < error.index(
        "diagnostic_accounting_incomplete:trusted_stop=True:calls=1/2:grant_attempts=1/2"
    )


@pytest.mark.parametrize("change", ["task", "approval", "check", "returncode", "calls", "state"])
def test_failure_export_rejects_unbound_or_invalid_evidence(monkeypatch, change):
    signed = dict(request_id="a", task_id="b", profile="python-v1", improvement_id="c")
    work = dict(grant_id="a", task_id="b", profile="python-v1", improvement_id="c", state="failed")
    approval = dict(approval_version=3, request_ref="a", grant=signed)
    rejection = dict(
        reason="worker_validation_failed", check="ruff_format", returncode=1, provider_calls=1
    )
    if change == "task":
        work["task_id"] = "different"
    if change == "approval":
        approval["grant"] = dict(signed, request_id="different")
    if change == "check":
        rejection["check"] = "private, arbitrary log message"
    if change == "returncode":
        rejection["returncode"] = True
    if change == "calls":
        rejection["provider_calls"] = True
    row = dict(
        state="RUNNING" if change == "state" else "FAILED",
        approval=json.dumps(approval),
        evidence=json.dumps({"verification_rejected": rejection}),
        provider_calls=1,
    )
    monkeypatch.setattr(driver, "rows", lambda *args: [row])
    with pytest.raises(RuntimeError, match="failure_"):
        driver.verification_failure(signed, work)


def mobile_scope():
    return diag.scope("f" * 40, "1" * 64, mobile_only=True)


def test_mobile_scope_never_resumes_or_broadens(monkeypatch, tmp_path):
    app = manifest()
    full = app["diagnostics"]
    scope = mobile_scope()
    app["diagnostics"] = scope
    assert scope["id"] != full["id"]
    assert scope["phases"] == [full["phases"][0], full["phases"][-1]]
    assert scope["simulated_driver_contracts"] == []
    diag.verify_mode(app, True)
    assert diag.overlays(app) == (diag.MOBILE,)
    with pytest.raises(ValueError):
        diag.verify_mode(app, False)
    for name in (diag.INFRA, diag.BROKER, diag.PYTHON):
        with pytest.raises(ValueError):
            diag.verify_seed(dict(app, scenario=name))
        with pytest.raises(ValueError):
            diag.stream(app, scenario=name)
        with pytest.raises(RuntimeError, match="outside_scope"):
            campaign.run_stage(host, app, None, tmp_path, name, None, None)
        with pytest.raises(ValueError):
            diag.summary(
                [{"scenario": name, "status": diag.COMPLETE}], inventory=diag.overlays(app)
            )
    h = NS(ROOT=tmp_path / "root", ROOT_PARENT=tmp_path, EVIDENCE=tmp_path)
    monkeypatch.setattr(deadline, "trusted", lambda p: None)
    monkeypatch.setattr(deadline.shutil, "disk_usage", lambda p: NS(free=400 * 1024**3))
    end = deadline.clock() + 60
    deadline.consume(h, app, "a" * 64, end)
    with pytest.raises(FileExistsError):
        deadline.consume(h, app, "a" * 64, end)
    with pytest.raises(ValueError):
        prepare.prepare(tmp_path, tmp_path / "invalid", mobile_only=True)


@pytest.mark.parametrize(
    "mutation",
    ["phase", "contract", "call", "grant", "scope", "authority", "assertion", "deadline"],
)
def test_changed_mobile_diagnostic_rejected(mutation):
    record = mobile_scope()
    app = dict(manifest(), diagnostics=record, scenario=diag.MOBILE)
    phase = record["phases"][-1]
    if mutation == "phase":
        record["phases"].append(manifest()["diagnostics"]["phases"][1])
    elif mutation == "contract":
        record["simulated_driver_contracts"] = [diag.SCENARIOS[0]]
    elif mutation == "call":
        phase["fixture_calls"] = 1
    elif mutation == "grant":
        phase["grants"] = 1
    elif mutation == "scope":
        del record["subset"]
    elif mutation == "authority":
        record["formal_credit"] = True
    elif mutation == "assertion":
        phase["requires"].pop()
    else:
        phase["seconds"] += 1
    with pytest.raises(ValueError):
        diag.verify_mode(app, True)
    with pytest.raises(ValueError):
        diag.verify_seed(app)


def test_mobile_only_handoff_and_fail_closed_reporting(isolated, monkeypatch):
    original = manifest()
    original["diagnostics"] = mobile_scope()
    monkeypatch.setattr(sys.modules[__name__], "manifest", lambda: original)
    d = create_driver(isolated, diag.MOBILE)
    assert d.execute() == 0
    result = decode(isolated)
    assert result["status"] == diag.COMPLETE
    assert result["qualification"] == "NOT_RUN" and result["production_authority"] is False
    assert d.grants == 2 and len(result["events"][-1]["simulated_calls"]) == 2
    inventory = diag.overlays(isolated.manifest)
    result["scenario"] = isolated.manifest["scenario"]  # Host envelope around the serial result.
    rows = diag.summary([result], inventory=inventory)
    assert rows["formal_credits"] == 0 and len(rows["phases"]) == 1
    assert "Mobile only" in diag.render(
        [result], inventory=inventory, overall_status=diag.COMPLETE, overall_error=""
    )
    for field in (
        "state",
        "checks",
        "security",
        "independent_review",
        "binding",
        "swapped_task",
        "swapped_proof",
        "missing_task",
    ):
        records = copy.deepcopy(result["events"])
        first, second = [e for e in records if e["event"] == "mobile_verification"]
        handoff = first["evidence"]
        if field == "swapped_task":
            first["task_id"], second["task_id"] = second["task_id"], first["task_id"]
        elif field == "missing_task":
            del first["task_id"]
        elif field == "swapped_proof":
            first["evidence"], second["evidence"] = second["evidence"], first["evidence"]
        elif field == "state":
            records[-1]["task_records"][0]["state"] = "RECONCILIATION_REQUIRED"
        elif field == "checks":
            handoff["tests"]["checks"].pop()
        elif field == "binding":
            next(e["work"] for e in records if e["event"] == "task_result")["task_id"] = "unrelated"
        else:
            del handoff[field]
        assert decode(isolated, records)["status"] == "BLOCKED"


@pytest.mark.parametrize(
    "field",
    (
        "guest",
        "host",
        "limits",
        "controller_properties",
        "fixture_transport",
        "scenarios",
        "canonical_source",
        "candidate_source",
        "paid_provider_calls",
        "qualification",
        "production_authority",
        "evidence_class",
    ),
)
def test_formal_contract_blocks_drift(field):
    value = diag.contract()
    diag.verify_mode(value, False)
    value[field] = None
    with pytest.raises(ValueError, match="qualification_authority_mismatch"):
        diag.verify_mode(value, False)


def test_formal_launcher_is_pinned_to_one_operation(tmp_path):
    bundle = tmp_path / "fixture"
    sub = bundle / "media/source/tools"
    sub.mkdir(parents=True)
    template = Path(launcher.__file__)
    shutil.copyfile(template, sub / template.name)
    archive = bundle / "harness-source.tar"
    archive.write_bytes(b"unit fixture")
    pin = prepare.write_launcher(bundle, "b" * 64, diagnostic=False)
    path = Path(pin["launcher"])
    code = path.read_text()
    assert wire.sha_file(path) == pin["launcher_sha256"]
    assert "--install-and-qualify" in code and "--diagnose" not in code
    assert "STAGING_REBOOT_QUALIFICATION=" in code and 'summary.get("status") == "PASS"' in code
    assert "b" * 64 in code and wire.sha_file(archive) in code
    with pytest.raises(FileExistsError):
        prepare.write_launcher(bundle, "b" * 64, diagnostic=False)
