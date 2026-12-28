"""Lifecycle/recovery tests; real user-manager probes are explicit and VM-free."""

import copy
import hashlib
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import termios
from types import SimpleNamespace
import uuid

import pytest

from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_io as io
from tools import supervised_development_staging_bootstrap as bootstrap
from tools import supervised_development_staging_recovery as recovery
from tools import supervised_development_staging_report as reporting
from tools.supervised_development_staging import SCENARIOS


def state(active="inactive", load="loaded", **changes):
    value = {
        "LoadState": load,
        "ActiveState": active,
        "SubState": "dead",
        "Result": "success",
        "ExecMainCode": "0",
        "ExecMainStatus": "0",
        "InvocationID": "",
        "MainPID": "0",
        "ExecMainStartTimestampMonotonic": "0",
    }
    value.update(changes)
    return value


def reply(value):
    return "".join(k + "=" + v + "\n" for k, v in value.items())


@pytest.mark.parametrize("load", ["not-found", "loaded"])
def test_absent_inactive_and_collected_units_do_not_reset(monkeypatch, load):
    commands = []

    def command(args, **kwargs):
        commands.append(args)
        return reply(state(load=load))

    monkeypatch.setattr(host, "command", command)
    assert host.prepare_unit()["ActiveState"] == "inactive"
    assert host.stop_unit()["MainPID"] == "0"
    assert all("show" in command for command in commands)


def test_failed_unit_is_reset_only_after_observation(monkeypatch):
    responses = iter(
        [reply(state("failed", Result="exit-code")), "", reply(state(load="not-found"))]
    )
    commands = []

    def command(args, **kwargs):
        commands.append(args)
        return next(responses)

    monkeypatch.setattr(host, "command", command)
    assert host.prepare_unit()["ActiveState"] == "inactive"
    assert [a[1] for a in commands] == ["show", "reset-failed", "show"]


@pytest.mark.parametrize("active", ["active", "activating", "deactivating"])
def test_running_service_is_not_reset_replaced_or_stopped_by_preparation(monkeypatch, active):
    commands = []

    def command(args, **kwargs):
        commands.append(args)
        return reply(state(active, MainPID="123"))

    monkeypatch.setattr(host, "command", command)
    with pytest.raises(RuntimeError, match="already_running"):
        host.prepare_unit()
    assert len(commands) == 1 and "show" in commands[0]


@pytest.mark.parametrize(
    "error",
    [
        RuntimeError("Access denied"),
        RuntimeError("Failed to connect to bus"),
        subprocess.TimeoutExpired("systemctl", 1),
    ],
)
def test_genuine_systemd_errors_never_become_absence(monkeypatch, error):
    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr(host, "command", fail)
    with pytest.raises(type(error)):
        host.prepare_unit()


@pytest.mark.parametrize(
    "value",
    [
        "",
        "LoadState=not-found\n",
        reply(state(load="masked")),
        reply(state(load="error")),
        reply(state()) + "MainPID=0\n",
        reply(state(MainPID="unknown")),
    ],
)
def test_malformed_incomplete_and_masked_unit_properties_block(monkeypatch, value):
    monkeypatch.setattr(host, "command", lambda *a, **k: value)
    with pytest.raises(RuntimeError):
        host.unit_state()


def test_reset_failure_and_failed_cleanup_remain_errors(monkeypatch):
    def command(args, **kwargs):
        if "show" in args:
            return reply(state("failed"))
        raise RuntimeError("authorization denied")

    monkeypatch.setattr(host, "command", command)
    with pytest.raises(RuntimeError, match="authorization denied"):
        host.prepare_unit()
    monkeypatch.setattr(host, "unit_state", lambda *a, **k: state("active", MainPID="17"))
    with pytest.raises(RuntimeError, match="authorization denied"):
        host.stop_unit()


def test_retained_exit_and_auto_unload_are_distinct():
    good = state("active", SubState="exited", ExecMainCode="1", InvocationID="identity")
    assert host.successful_exit(good, "identity")
    for change in (
        {"InvocationID": ""},
        {"InvocationID": "old"},
        {"Result": "timeout"},
        {"ExecMainStatus": "1"},
        {"ExecMainCode": "2"},
        {"MainPID": "123"},
        {"LoadState": "not-found"},
    ):
        assert not host.successful_exit({**good, **change}, "identity")
    assert not host.successful_exit(state(load="not-found"), "identity")
    unit = host.vm_unit(str(uuid.uuid4()))
    assert "Type=exec\nRemainAfterExit=yes" in unit
    assert "RuntimeMaxSec=2400" in unit and "Restart=no" in unit


@pytest.mark.parametrize("writer", ["bootstrap", "driver"])
def test_real_serial_terminal_does_not_rewrite_frames(writer):
    master, slave = pty.openpty()
    try:
        attrs = termios.tcgetattr(slave)
        attrs[1] |= termios.OPOST | termios.ONLCR
        termios.tcsetattr(slave, termios.TCSANOW, attrs)
        message = {
            "run_id": "run",
            "source": "source",
            "scenario": "scenario",
            "sequence": 0,
            "event": "progress",
        }
        expected = io.frame(message)
        if writer == "bootstrap":
            bootstrap.write_serial(expected, os.ttyname(slave))
        else:
            io.write_serial_frame(message, os.ttyname(slave))
        ready = select.poll()
        ready.register(master, select.POLLIN)
        assert ready.poll(2000)
        raw = os.read(master, 4096)
        assert raw == expected
        collector = io.EvidenceStream(run_id="run", source="source", scenario="scenario")
        collector.feed(raw)
        assert collector.events == [message]
    finally:
        os.close(slave)
        os.close(master)


def test_early_setup_failure_saves_phase_and_diagnostics_without_stopping_other_unit(
    monkeypatch, tmp_path
):
    monkeypatch.setattr(
        host,
        "host_preflight",
        lambda *a, **k: (_ for _ in ()).throw(RuntimeError("memory unavailable")),
    )
    calls = []
    monkeypatch.setattr(host, "stop_unit", lambda *a, **k: calls.append("stop"))
    monkeypatch.setattr(host, "collect_diagnostics", lambda path: [])
    result = host.run_vm(
        {"harness_source": "source"},
        "image_preparation",
        tmp_path / "absent",
        tmp_path / "evidence",
    )
    assert result["status"] == "BLOCKED" and result["phase"] == "preflight"
    assert result["owns_work"] is False and calls == []
    assert "memory unavailable" in io.read_json(tmp_path / "evidence/report.json")["error"]


def test_image_helpers_have_unique_names_and_manager_deadlines(monkeypatch, tmp_path):
    commands, stopped = [], []
    monkeypatch.setattr(host, "command", lambda args, **k: commands.append((args, k)))
    monkeypatch.setattr(host, "stop_unit", lambda name: stopped.append(name))
    host.image_tool(["info", "file"], tmp_path / "one.log")
    host.image_tool(["info", "file"], tmp_path / "two.log")
    assert len(set(stopped)) == 2
    for args, kwargs in commands:
        assert "--property=RuntimeMaxSec=300" in args and "--property=MemoryMax=2G" in args
        assert "--property=MemorySwapMax=0" in args and kwargs["timeout"] == 330
    assert all("--unit=" + name in args for name, (args, _) in zip(stopped, commands, strict=True))


def test_readable_report_contains_escaped_infrastructure_failure():
    result = reporting.render([], overall_status="BLOCKED", overall_error="unit <failed>")
    assert "unit &lt;failed&gt;" in result and "0 of 21" in result


@pytest.fixture
def recovery_tree(tmp_path, monkeypatch):
    h = SimpleNamespace(
        EVIDENCE=tmp_path / "evidence",
        STATE=tmp_path / "state",
        ROOT_PARENT=tmp_path / "images",
        RUNTIME_UNIT=tmp_path / "unit",
        IMAGE=host.IMAGE,
    )
    spec = copy.deepcopy(recovery.PREDECESSOR)
    old = h.EVIDENCE / spec["transaction"]
    (old / "base").mkdir(parents=True)
    (tmp_path / "private/state").mkdir(parents=True)
    h.STATE.symlink_to("private/state", target_is_directory=True)
    work = h.STATE / "run"
    (work / "seed").mkdir(parents=True)
    (work / "guest.qcow2").write_bytes(b"retained unbooted image")
    (work / "seed.iso").write_bytes(b"retained seed")
    io.save_new(work / "seed/meta-data", {"instance-id": "11111111-1111-4111-8111-111111111111"})
    seed = {
        "run_id": "11111111-1111-4111-8111-111111111111",
        "harness_source": spec["source"],
        "media_sha256": "media",
        "scenario": "image_preparation",
        "production_authority": False,
    }
    (work / "seed/user-data").write_text(
        "#cloud-config\n"
        + json.dumps(
            {"write_files": [{"path": "/etc/jarvis-staging/run.json", "content": json.dumps(seed)}]}
        )
    )
    result = {
        "source": spec["source"],
        "status": "BLOCKED",
        "coverage": {"scenarios": [{"scenario": s, "status": "NOT_RUN"} for s in SCENARIOS]},
    }
    io.save_new(old / "report.json", result)
    spec["report_sha256"] = io.sha_file(old / "report.json")
    h.RUNTIME_UNIT.write_text(
        "ExecStart=qemu -uuid 11111111-1111-4111-8111-111111111111 -machine q35"
    )
    material = tmp_path / "approved-unit"
    material.write_bytes(h.RUNTIME_UNIT.read_bytes())
    monkeypatch.setattr(recovery, "LEGACY_UNIT_SOURCE", material)
    spec["runtime_unit_sha256"] = io.sha_file(h.RUNTIME_UNIT)
    io.save_new(
        old / "authorization.json",
        {"source": spec["source"], "approved_manifest_sha256": spec["manifest_sha256"]},
    )
    installed = h.ROOT_PARENT / spec["manifest_sha256"]
    installed.mkdir(parents=True)
    (installed / "input.iso").write_bytes(b"reviewed original media")
    io.save_new(
        old / "installed-assets.json", {"input_iso_sha256": io.sha_file(installed / "input.iso")}
    )
    io.save_new(old / "base/image-chain.json", {"original": "recorded chain"})
    h.unit_state = lambda: state()
    h.validate_bundle = lambda *a: {"harness_source": spec["source"], "media_sha256": "media"}
    h.validate_chain = lambda *a: None
    monkeypatch.setattr(recovery, "PREDECESSOR", spec)
    # Only fixtures use a non-root temporary tree; the production trust checker
    # remains separately covered and is never overridden by a launcher.
    monkeypatch.setattr(recovery, "trusted", lambda path: None)
    return h, {"continuation": spec}, old, work


def test_recovery_preserves_originals_and_never_replays_archive(recovery_tree, tmp_path):
    h, value, old, work = recovery_tree
    original = io.inventory(old)
    observed = recovery.inspect(h, value)
    transaction = tmp_path / "next"
    transaction.mkdir()
    recovery.preserve(h, observed, transaction)
    assert io.inventory(old) == original
    assert not work.exists()
    assert io.inventory(transaction / "predecessor-unbooted-state") == observed["retained_work"]
    with pytest.raises(RuntimeError, match="missing_or_replayed"):
        recovery.inspect(h, value)
    with pytest.raises((RuntimeError, FileNotFoundError)):
        recovery.preserve(h, observed, transaction)
    assert io.inventory(old) == original


@pytest.mark.parametrize(
    "mutation", ["report", "unit", "iso", "console", "started", "evidence", "work"]
)
def test_changed_or_uncertain_predecessor_is_not_reconciled(recovery_tree, tmp_path, mutation):
    h, value, old, work = recovery_tree
    observed = recovery.inspect(h, value)
    if mutation == "report":
        (old / "report.json").write_text("{}")
    elif mutation == "unit":
        h.RUNTIME_UNIT.write_text("unexpected unit")
    elif mutation == "iso":
        (h.ROOT_PARENT / value["continuation"]["manifest_sha256"] / "input.iso").write_bytes(
            b"changed"
        )
    elif mutation == "console":
        (work / "console.log").write_text("VM may have started")
    elif mutation == "started":
        h.unit_state = lambda: state(
            InvocationID="unexpected-execution", ExecMainStartTimestampMonotonic="22"
        )
    elif mutation == "evidence":
        (old / "new-record").write_text("changed after inspection")
    elif mutation == "work":
        (work / "guest.qcow2").write_bytes(b"changed after inspection")
    transaction = tmp_path / "next"
    transaction.mkdir()
    with pytest.raises(RuntimeError):
        if mutation in ("evidence", "work"):
            recovery.preserve(h, observed, transaction)
        else:
            recovery.inspect(h, value)
    assert work.exists() and not (transaction / "recovery-preserved.json").exists()


@pytest.mark.skipif(
    os.environ.get("JARVIS_STAGING_USER_SYSTEMD_TESTS") != "1",
    reason="explicit VM-free user systemd rehearsal only",
)
def test_real_user_manager_absence_failure_active_retained_exit_and_collection(monkeypatch):
    units = []

    def real_command(args, **kwargs):
        return subprocess.check_output(args, text=True, timeout=15, env=os.environ.copy())

    monkeypatch.setattr(host, "command", real_command)

    def start(executable, *args, retain=True, wait=False):
        name = "jarvis-staging-rehearsal-" + uuid.uuid4().hex + ".service"
        units.append(name)
        cmd = [
            "systemd-run",
            "--user",
            "--quiet",
            "--unit=" + name,
            "--property=RuntimeMaxSec=45",
            "--property=Type=exec",
        ]
        if retain:
            cmd += ["--property=RemainAfterExit=yes"]
        if wait:
            cmd += ["--wait", "--collect"]
        p = subprocess.run([*cmd, executable, *args], capture_output=True, text=True, timeout=15)
        return name, p

    runtime = Path(os.environ["XDG_RUNTIME_DIR"]) / "systemd/user"
    runtime.mkdir(parents=True, exist_ok=True)
    inactive_name = "jarvis-staging-rehearsal-" + uuid.uuid4().hex + ".service"
    inactive_file = runtime / inactive_name
    with inactive_file.open("x") as handle:
        handle.write("[Service]\nType=exec\nExecStart=/usr/bin/true\n")
    units.append(inactive_name)
    try:
        inactive = host.prepare_unit(inactive_name, user=True)
        assert inactive["LoadState"] == "loaded" and inactive["ActiveState"] == "inactive"
        absent = "jarvis-staging-rehearsal-" + uuid.uuid4().hex + ".service"
        assert host.prepare_unit(absent, user=True)["LoadState"] == "not-found"
        name, p = start("/usr/bin/false")
        assert p.returncode == 0
        import time

        for _ in range(100):
            if host.unit_state(name, user=True)["ActiveState"] == "failed":
                break
            time.sleep(0.02)
        assert host.unit_state(name, user=True)["ActiveState"] == "failed"
        assert host.prepare_unit(name, user=True)["ActiveState"] == "inactive"
        name, p = start("/usr/bin/sleep", "30")
        assert p.returncode == 0
        with pytest.raises(RuntimeError, match="already_running"):
            host.prepare_unit(name, user=True)
        assert host.stop_unit(name, user=True)["MainPID"] == "0"
        name, p = start("/usr/bin/true")
        assert p.returncode == 0
        for _ in range(100):
            observed = host.unit_state(name, user=True)
            if observed["SubState"] == "exited":
                break
            time.sleep(0.02)
        assert host.successful_exit(observed, observed["InvocationID"])
        host.stop_unit(name, user=True)
        name, p = start("/usr/bin/true", retain=False, wait=True)
        assert p.returncode == 0
        for _ in range(100):
            observed = host.unit_state(name, user=True)
            if observed["LoadState"] == "not-found":
                break
            time.sleep(0.02)
        assert observed["LoadState"] == "not-found"
        assert not host.successful_exit(observed, "lost-invocation")
        assert host.prepare_unit(name, user=True)["ActiveState"] == "inactive"
    finally:
        for unit in units:
            host.stop_unit(unit, user=True)
        inactive_file.unlink()


def test_package_reuse_is_read_only_and_exact(monkeypatch):
    commands = []

    def command(args, **kwargs):
        commands.append(args)
        if args[-1] == "Package":
            return "qemu-test\n"
        return "1.0\n"

    monkeypatch.setattr(host, "command", command)
    monkeypatch.setattr(
        host.subprocess, "run", lambda *a, **k: SimpleNamespace(returncode=0, stdout="installed")
    )
    previous = {"version": 1, "mask": "/dev/null", "packages": {"qemu-test": "1.0"}}
    assert host.inspect_packages(["approved.deb"], previous) == previous["packages"]
    assert all(args[0] in ("dpkg-deb", "dpkg-query") for args in commands)
    with pytest.raises(RuntimeError, match="package_changed"):
        host.inspect_packages(["approved.deb"], {**previous, "packages": {"qemu-test": "2.0"}})
    with pytest.raises(RuntimeError, match="set_changed"):
        host.inspect_packages(
            ["approved.deb"], {**previous, "packages": {"qemu-test": "1.0", "extra": "1"}}
        )
    with pytest.raises(RuntimeError, match="duplicate"):
        host.inspect_packages(["approved.deb", "duplicate.deb"], previous)


def test_unregistered_destination_blocks_repeated_install_before_mutations(tmp_path, monkeypatch):
    from tools.supervised_development_staging_campaign import open_journal

    monkeypatch.setattr(recovery, "trusted", lambda p: None)
    root = tmp_path / "assets"
    root.mkdir()
    (root / "unexpected").write_text("retained evidence")
    with pytest.raises(RuntimeError, match="unregistered_campaign_artifacts"):
        open_journal(root, {"source": "a" * 40})
    assert (root / "unexpected").read_text() == "retained evidence"


def test_owner_can_read_diagnostics_but_guest_disks_stay_private(monkeypatch, tmp_path):
    monkeypatch.setattr(host.os, "chown", lambda *a: None)
    transaction = tmp_path / "transaction"
    base = transaction / "base"
    base.mkdir(parents=True, mode=0o700)
    io.save_new(base / "report.json", {"status": "BLOCKED"})
    (base / "serial.raw").write_bytes(b"retained framing failure")
    private = base / "guest-state"
    private.mkdir(mode=0o700)
    key = private / "test-key.json"
    io.save_new(key, {"private": "staging-only"})
    previous = transaction / "predecessor-unbooted-state"
    previous.mkdir(mode=0o700)
    host.expose_reports(transaction)
    assert base.stat().st_mode & 0o777 == 0o750
    assert (base / "report.json").stat().st_mode & 0o777 == 0o640
    assert (base / "serial.raw").stat().st_mode & 0o777 == 0o640
    assert private.stat().st_mode & 0o777 == 0o700
    assert key.stat().st_mode & 0o777 == 0o600
    assert previous.stat().st_mode & 0o777 == 0o700


def test_reboot_missing_runtime_unit_uses_verified_material_not_absence_as_proof(recovery_tree):
    h, value, old, work = recovery_tree
    before = io.inventory(old)
    h.RUNTIME_UNIT.unlink()
    h.unit_state = lambda: state(load="not-found")
    observed = recovery.inspect(h, value)
    assert observed["runtime_unit_observed"] is False
    assert (
        hashlib.sha256(observed["unit_text"].encode()).hexdigest()
        == value["continuation"]["runtime_unit_sha256"]
    )
    assert io.inventory(old) == before and work.exists() and not h.RUNTIME_UNIT.exists()
    # Absence alone is never accepted if the pinned historical report is changed.
    (old / "report.json").write_text("{}")
    with pytest.raises(RuntimeError, match="report_changed"):
        recovery.inspect(h, value)


@pytest.mark.parametrize("mutation", ["source", "media", "run", "authority", "material"])
def test_reboot_rejects_unverified_source_and_seed_identity(recovery_tree, mutation):
    h, value, old, work = recovery_tree
    h.RUNTIME_UNIT.unlink()
    if mutation == "material":
        recovery.LEGACY_UNIT_SOURCE.write_text("unapproved reconstruction")
    else:
        path = work / "seed/user-data"
        config = json.loads(path.read_text().removeprefix("#cloud-config\n"))
        seed = json.loads(config["write_files"][0]["content"])
        field = {
            "source": "harness_source",
            "media": "media_sha256",
            "run": "run_id",
            "authority": "production_authority",
        }[mutation]
        seed[field] = True if mutation == "authority" else "changed"
        config["write_files"][0]["content"] = json.dumps(seed)
        path.write_text("#cloud-config\n" + json.dumps(config))
    with pytest.raises(RuntimeError):
        recovery.inspect(h, value)
    assert work.exists()


def test_recovery_adopts_completed_rename_without_repeating_it(recovery_tree, tmp_path):
    from tools import supervised_development_staging_campaign as campaign

    h, value, old, work = recovery_tree
    tx = tmp_path / "transaction"
    tx.mkdir()
    observation = recovery.inspect(h, value)
    io.save_new(tx / "recovery-inspection.json", observation)
    os.rename(work, tx / "predecessor-unbooted-state")
    before = io.inventory(old)
    result = campaign.preserve_predecessor(h, value, tx)
    assert result["required"] is True
    assert io.read_json(tx / "recovery-preserved.json")["recovered_durable_rename"] is True
    assert campaign.preserve_predecessor(h, value, tx) == result
    assert before == io.inventory(old)
