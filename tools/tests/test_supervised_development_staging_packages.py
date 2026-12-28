"""Offline regression proofs. No VM, installation, credential or production services."""

import base64
import hashlib
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import uuid

import pytest

from tools import supervised_development_staging_bootstrap as boot
from tools import supervised_development_staging_host as host
from tools import supervised_development_staging_recovery as recovery
from tools.supervised_development_staging import contract
from tools.supervised_development_staging_io import EvidenceStream, save_new
from tools.supervised_development_staging_journal import Journal


def test_cloud_final_does_not_wait_for_its_own_successor(tmp_path, monkeypatch):
    monkeypatch.setattr(host, "ROOT", tmp_path)
    script = tmp_path / "bundle/media/source/tools/supervised_development_staging_bootstrap.py"
    script.parent.mkdir(parents=True)
    script.write_bytes(Path(boot.__file__).read_bytes())
    data = {**contract(), "harness_source": "a" * 40, "media_sha256": "b" * 64}
    host.seed(data, str(uuid.uuid4()), "image_preparation", tmp_path / "seed")
    config = json.loads((tmp_path / "seed/user-data").read_text().split("\n", 1)[1])
    unit = config["write_files"][-1]["content"]
    assert config["runcmd"] == [
        ["/usr/bin/systemctl", "daemon-reload"],
        ["/usr/bin/systemctl", "start", "--no-block", "jarvis-staging-prepare.service"],
    ]
    assert "After=local-fs.target cloud-final.service" in unit
    assert "Restart=no" in unit and "prepare\n" in unit
    assert "network" not in config
    assert (tmp_path / "seed/network-config").read_text() == host.OFFLINE_NETWORK
    assert "bootcmd" not in config
    assert "WantedBy=multi-user.target" not in Path(boot.__file__).read_text()


def completed_cloud():
    return {
        "status": "done",
        "extended_status": "done",
        "stage": None,
        "datasource": "nocloud",
        "boot_status_code": "enabled-by-generator",
        "errors": [],
        "recoverable_errors": {},
        **{
            name: {"start": i, "finished": i + 0.5, "errors": [], "recoverable_errors": {}}
            for i, name in enumerate(("init-local", "init", "modules-config", "modules-final"))
        },
    }


@pytest.mark.parametrize("scenario", ["image_preparation", "fixture"])
def test_no_network_required_for_cloud_init(scenario):
    cfg = host.seed_config("# bootstrap", {}, scenario)
    assert not {"bootcmd", "mounts", "random_seed", "network"} & set(cfg)
    assert all("source" not in item for item in cfg["write_files"])
    files = {item["path"]: item["content"] for item in cfg["write_files"]}
    assert files["/etc/apt/apt.conf.d/99-jarvis-offline"] == 'APT::Periodic::Enable "0";\n'
    assert host.OFFLINE_NETWORK.splitlines() == [
        "version: 2",
        "ethernets:",
        "  lo:",
        "    optional: true",
        "    dhcp4: false",
        "    dhcp6: false",
        "    link-local: []",
    ]


@pytest.mark.parametrize(
    "field,wrong",
    [
        ("status", "running"),
        ("extended_status", "degraded done"),
        ("stage", "init"),
        ("errors", ["error"]),
        ("recoverable_errors", {"ERROR": ["network timeout"]}),
        ("datasource", "ec2"),
        ("boot_status_code", "disabled-by-kernel-command-line"),
    ],
)
def test_cloud_summary_is_required_and_clean(field, wrong):
    cloud = completed_cloud()
    del cloud[field]
    with pytest.raises(RuntimeError):
        boot.validate_cloud_status(json.dumps(cloud))
    with pytest.raises(RuntimeError):
        boot.validate_cloud_status(json.dumps({**cloud, field: wrong}))


@pytest.mark.parametrize("stage", ["init-local", "init", "modules-config", "modules-final"])
@pytest.mark.parametrize(
    "fault",
    [
        {"start": -1},
        {"finished": None},
        {"start": True},
        {"finished": float("nan")},
        {"errors": ["fault"]},
        {"recoverable_errors": {"WARNING": ["bad schema"]}},
    ],
)
def test_nested_stage_failure_blocks_even_with_clean_summary(stage, fault):
    cloud = completed_cloud()
    cloud[stage].update(fault)
    with pytest.raises(RuntimeError, match=stage):
        boot.validate_cloud_status(json.dumps(cloud))


def test_duplicate_status_fields_cannot_mask_failure():
    with pytest.raises(RuntimeError, match="duplicate_cloud"):
        boot.validate_cloud_status('{"errors":["failed"],' + json.dumps(completed_cloud())[1:])


@pytest.mark.parametrize("code", [0, 1, 2])
def test_cloud_degraded_done_always_blocks_and_preserves_evidence(tmp_path, monkeypatch, code):
    cloud = completed_cloud()
    issue = "Failed to wait for network: systemd-networkd-wait-online.service"
    cloud.update(extended_status="degraded done", recoverable_errors={"ERROR": [issue, issue]})
    for stage in ("init", "modules-config"):
        cloud[stage]["recoverable_errors"] = {"ERROR": [issue]}
    raw = json.dumps(cloud).encode()
    monkeypatch.setattr(boot, "LOG", tmp_path / "log")

    def run(args, stdout, stderr, **kwargs):
        if "cloud-final.service" in args:
            stdout.write(b"active")
            return subprocess.CompletedProcess(args, 0)
        assert args == ["/usr/bin/cloud-init", "status", "--wait", "--format", "json"]
        stdout.write(raw)
        stderr.write(b"diagnostic")
        return subprocess.CompletedProcess(args, code)

    monkeypatch.setattr(boot.subprocess, "run", run)
    with pytest.raises(subprocess.CalledProcessError if code else RuntimeError) as caught:
        boot.ready()
    if code:
        assert caught.value.returncode == code
    evidence = boot.command_evidence(boot.LAST_COMMAND)
    assert base64.b64decode(evidence["stdout"]["base64"]) == raw
    assert base64.b64decode(evidence["stderr"]["base64"]) == b"diagnostic"


@pytest.mark.parametrize("fault", ["nic", "no_lo", "enabled", "absent", None])
def test_only_loopback_and_no_periodic_apt(monkeypatch, tmp_path, fault):
    if fault != "no_lo":
        (tmp_path / "lo").mkdir()
    if fault == "nic":
        (tmp_path / "eth0").mkdir()
    monkeypatch.setattr(boot, "Path", lambda p: tmp_path)
    monkeypatch.setattr(
        boot,
        "output",
        lambda args: {"enabled": "Periodic='1'", "absent": ""}.get(fault, "Periodic='0'"),
    )
    if fault:
        with pytest.raises(RuntimeError):
            boot.offline_guest()
    else:
        boot.offline_guest()


@pytest.mark.parametrize("fault", ["final", "running", "errors", "timer", "service", "audit", None])
def test_guest_readiness(monkeypatch, fault):
    def query(args):
        assert "install" not in args
        if "cloud-init-main.service" in args:
            return "LoadState=loaded\nActiveState=inactive\nMainPID=0\nResult=success"
        if "cloud-final.service" in args:
            return "activating" if fault == "final" else "active"
        if "status" in args:
            return json.dumps(
                {
                    **completed_cloud(),
                    "status": "running" if fault == "running" else "done",
                    "errors": ["error"] if fault == "errors" else [],
                }
            )
        if "--audit" in args:
            return "broken" if fault == "audit" else ""
        return "LoadState=loaded\nActiveState=" + (
            "active" if fault and args[2].endswith("." + fault) else "inactive"
        )

    monkeypatch.setattr(boot, "output", query)
    monkeypatch.setattr(boot, "offline_guest", lambda: None)
    monkeypatch.setattr(boot, "require_idle_locks", lambda paths: None)
    if fault:
        with pytest.raises(RuntimeError):
            boot.ready()
    else:
        boot.ready()


def test_dpkg_lock_contention_never_removes_or_steals_lock(tmp_path):
    lock = tmp_path / "lock-frontend"
    lock.write_bytes(b"owner")
    with subprocess.Popen(
        [
            sys.executable,
            "-c",
            "import fcntl,sys; f=open(sys.argv[1],'r+'); fcntl.lockf(f,fcntl.LOCK_EX); print('ready',flush=True); sys.stdin.read(1)",
            str(lock),
        ],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    ) as holder:
        try:
            assert holder.stdout.readline() == b"ready\n"
            with pytest.raises(RuntimeError, match="busy"):
                boot.require_idle_locks([lock])
            assert lock.read_bytes() == b"owner"
        finally:
            holder.stdin.close()
    boot.require_idle_locks([lock])


def test_plan_checks_exact_versions_including_downgrade_and_no_repo():
    state = boot.package_state("Package: systemd\nStatus: install ok installed\nVersion: 259.9\n\n")
    expected = boot.changes(state, {"systemd": "259.5", "linux": "7.0"})
    boot.verify_plan(
        "Inst systemd [259.9] (259.5 local-deb)\nInst linux (7.0 local-deb)\nConf linux (7.0 local-deb)\nConf systemd (259.5 local-deb)",
        expected,
    )
    cmd = boot.apt_command(["/test.deb"], simulate=False)
    assert boot.apt_command(["/test.deb"], simulate=True) == cmd[:-2] + ["--simulate", *cmd[-2:]]
    assert {
        "--no-remove",
        "--no-download",
        "Dir::Etc::sourceparts=/var/cache/jarvis-staging-apt/sources.list.d",
        "Dir::Etc::sourcelist=/var/cache/jarvis-staging-apt/sources.list",
        "Dir::Cache::archives=/var/cache/jarvis-staging-apt/archives/",
        "Acquire::Retries=0",
        "DPkg::Lock::Timeout=0",
    } <= set(cmd)
    with pytest.raises(RuntimeError, match="simulation_status_only"):
        boot.apt_command([], simulate=False, status="/tmp/test")


@pytest.mark.parametrize(
    "line",
    [
        "",
        "Inst pkg (1 local-deb)",
        "Conf pkg (1 local-deb)",
        "Inst pkg (2 local-deb)",
        "Inst pkg:i386 (1 local-deb)",
        "Inst other (1 local-deb)",
        "Inst pkg (1 local-deb)\nInst pkg (1 local-deb)",
        "Inst malformed",
        "Remv pkg",
        "Purg pkg",
    ],
)
def test_simulation_cannot_skip_configure_or_substitute(line):
    with pytest.raises(RuntimeError):
        boot.verify_plan(line, {"pkg": "1"})


@pytest.mark.parametrize(
    "status", ["deinstall ok config-files", "install ok half-installed", "hold ok installed"]
)
def test_incomplete_dpkg_state_blocked(status):
    with pytest.raises(RuntimeError):
        boot.package_state(f"Package: pkg\nStatus: {status}\nVersion: 1")


@pytest.mark.parametrize(
    "fault", ["state", "tool", "boot", "space", "plan", "apt", "audit", "kernel", None]
)
def test_install_boundaries_no_retry(tmp_path, monkeypatch, fault):
    monkeypatch.setattr(boot, "gate", lambda: {"scenario": "image_preparation"})
    plan = {
        "initial": {"x": "1"},
        "changes": {"x": "2"},
        "pins": {"x": "2"},
        "required_tools": ["/bin/sh"],
        "archives": {"x.deb": hashlib.sha256(b"fake").hexdigest()},
    }
    calls = []
    monkeypatch.setattr(boot, "APT_ROOT", tmp_path / "cache")
    (tmp_path / "x.deb").write_bytes(b"fake")
    monkeypatch.setattr(
        boot,
        "package_state",
        lambda s: {"x": "2" if "audit" in calls else ("9" if fault == "state" else "1")},
    )
    monkeypatch.setattr(boot.os, "access", lambda *args: fault != "tool")
    monkeypatch.setattr(boot.os.path, "ismount", lambda p: fault != "boot")
    from types import SimpleNamespace

    monkeypatch.setattr(
        boot.shutil, "disk_usage", lambda p: SimpleNamespace(free=0 if fault == "space" else 10**11)
    )
    monkeypatch.setattr(
        boot,
        "output",
        lambda args: "" if fault == "plan" else "Inst x (2 local-deb)\nConf x (2 local-deb)",
    )

    def call(args, timeout):
        assert args[0] == "/usr/bin/apt-get" and timeout == 900
        calls.append("apt")
        if fault == "apt":
            raise subprocess.CalledProcessError(100, args)

    def audit():
        calls.append("audit")
        if fault == "audit":
            raise RuntimeError("audit")

    monkeypatch.setattr(boot, "checked", call)
    monkeypatch.setattr(boot, "ready", audit)
    monkeypatch.setattr(boot, "verify_packages", lambda p: calls.append("verified"))
    (tmp_path / "status").write_text("fixture")
    for name in ("vmlinuz", "initrd.img"):
        (tmp_path / name).write_bytes(b"" if fault == "kernel" else b"kernel")

    def path(name):
        if name.startswith("/boot/"):
            return tmp_path / Path(name).name.split("-")[0]
        return tmp_path / "status" if name.endswith("/status") else Path(name)

    monkeypatch.setattr(boot, "Path", path)
    if fault:
        with pytest.raises((RuntimeError, subprocess.CalledProcessError)):
            boot.install_inputs([str(tmp_path / "x.deb")], plan)
    else:
        boot.install_inputs([str(tmp_path / "x.deb")], plan)
    assert calls.count("apt") == int(fault in ("apt", "audit", "kernel", None))
    if not fault:
        assert calls == ["apt", "audit", "verified"]


@pytest.mark.parametrize("mode", ["exit", "timeout", "large"])
def test_real_subprocess_bytes_and_failed_exit_survive_clean_qemu(tmp_path, monkeypatch, mode):
    monkeypatch.setattr(boot, "LOG", tmp_path / "log")
    monkeypatch.setattr(boot, "LAST_COMMAND", None)
    value = {"run_id": "test", "harness_source": "abc", "scenario": "image_preparation"}
    monkeypatch.setattr(boot, "gate", lambda: value)
    stream = EvidenceStream(run_id="test", scenario="image_preparation", source="abc")
    monkeypatch.setattr(boot, "write_serial", stream.feed)
    size = 300000 if mode == "large" else 256
    fixture = f"import os,time;os.write(1,b'x'*{size});os.write(2,b'bad\\xff');" + (
        "time.sleep(10)" if mode == "timeout" else "raise SystemExit(100)"
    )
    try:
        boot.checked([sys.executable, "-c", fixture], timeout=1 if mode == "timeout" else 5)
        pytest.fail("subprocess must fail")
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError) as exc:
        commands = []
        monkeypatch.setattr(boot.subprocess, "run", lambda args, **kw: commands.append(args))
        boot.failure(exc)
        assert commands == [["/usr/bin/systemctl", "poweroff"]]
    logs = stream.events[0]["command_logs"]
    for name, raw in [("stdout", b"x" * size), ("stderr", b"bad\xff")]:
        assert (Path(logs["directory"]) / name).read_bytes() == raw
        assert logs[name]["sha256"] == hashlib.sha256(raw).hexdigest()
        if len(raw) < 131072:
            assert base64.b64decode(logs[name]["base64"]) == raw
    result = stream.result(0)
    host.propagate_status(result)
    assert (
        result["vm_exit_status"] == 0
        and result["exit_status"] == 1
        and result["status"] == "BLOCKED"
    )
    assert result["bootstrap_exit_status"] == (None if mode == "timeout" else 100)
    assert "bad" in result["error"]


def test_retained_history_is_read_only_and_cannot_have_unfinished_wal(tmp_path):
    path = tmp_path / "checkpoints.sqlite3"
    j = Journal(path, {}, create=True)
    j.append("INTENT", "base", {})
    j.close()
    original = path.read_bytes()
    j = Journal(path, {}, read_only=True)
    try:
        with pytest.raises(sqlite3.OperationalError):
            j.append("COMMITTED", "base", {})
        with pytest.raises(RuntimeError, match="not_terminal"):
            recovery.verify_stopped_history(j, tmp_path)
    finally:
        j.close()
    assert original == path.read_bytes()
    (tmp_path / "checkpoints.sqlite3-wal").touch()
    with pytest.raises(RuntimeError, match="unsafe_retained"):
        Journal(path, {}, read_only=True)


@pytest.mark.parametrize(
    "fault", ["pending", "new_guest", "bad_receipt", "duplicate", "descriptor", None]
)
def test_prior_campaign_must_already_be_stopped(tmp_path, fault):
    j = Journal(tmp_path / "history", {}, create=True)
    record = {"run_id": str(uuid.uuid4())}
    (tmp_path / "base").mkdir()
    save_new(tmp_path / "launch-base.json", record)
    save_new(tmp_path / "base/runtime-unit.json", {} if fault == "descriptor" else record)
    retained = recovery.RETAINED
    j.perform("bundle", {}, lambda: {}, lambda r: None)
    j.perform(
        "legacy_preservation",
        {},
        lambda: {
            "required": True,
            "receipt_sha256": retained["receipt"],
            "observation_sha256": retained["observation"],
        },
        lambda r: None,
    )
    j.append("INTENT", "base", {})
    j.append("LAUNCH_INTENT", "base", {}, record)
    j.append(
        "COMMITTED",
        "base",
        {},
        {"report_sha256": retained["base"] if fault != "bad_receipt" else "changed"},
    )
    stop = {"stage": "base", "scenario": "image_preparation", "error": None}
    j.append("INTENT", "campaign_stop", stop)
    if fault != "pending":
        j.append("COMMITTED", "campaign_stop", stop, {"quiescent": True})
    if fault == "new_guest":
        j.append("INTENT", "other", {})
    if fault == "duplicate":
        monkey = j.verify

        def duplicate():
            events, states = monkey()
            return events + [next(e for e in events if e["event"] == "LAUNCH_INTENT")], states

        j.verify = duplicate
    try:
        if fault:
            with pytest.raises(RuntimeError):
                recovery.verify_stopped_history(j, tmp_path)
        else:
            recovery.verify_stopped_history(j, tmp_path)
    finally:
        j.close()


def test_package_intent_consumed_before_install(monkeypatch, tmp_path):
    monkeypatch.setattr(boot, "gate", lambda: {"scenario": "image_preparation"})
    monkeypatch.setattr(boot, "media", lambda v: None)
    monkeypatch.setattr(boot, "stop_guest_timers", lambda: None)
    monkeypatch.setattr(boot, "ready", lambda: None)
    monkeypatch.setattr(boot, "INPUT", tmp_path)
    monkeypatch.setattr(boot, "Path", lambda s: tmp_path / Path(s).name)
    (tmp_path / "guest-plan.json").write_text('{"pins":{}}')
    (tmp_path / "guest-pins.json").write_text("{}")
    calls = []

    def interrupt(*args):
        calls.append(True)
        raise RuntimeError("injected crash")

    monkeypatch.setattr(boot, "install_inputs", interrupt)
    with pytest.raises(RuntimeError, match="injected"):
        boot.prepare()
    for _ in range(2):
        with pytest.raises(FileExistsError):
            boot.prepare()
    assert calls == [True]


def test_blocked_host_cli_exits_nonzero(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "host",
            "--bundle",
            str(tmp_path),
            "--approved-manifest-sha256",
            "a" * 64,
            "--install-and-qualify",
        ],
    )
    monkeypatch.setattr(host, "ROOT", tmp_path)
    monkeypatch.setattr(host.signal, "signal", lambda *a: None)
    monkeypatch.setattr(host.os, "geteuid", lambda: 0)
    with (tmp_path / "lock").open("w") as f:
        monkeypatch.setattr(host.os, "open", lambda *a: f.fileno())
        monkeypatch.setattr(host, "install", lambda *a: {"status": "BLOCKED", "report": "kept"})
        with pytest.raises(SystemExit) as exc:
            host.main()
        assert exc.value.code == 1
    assert json.loads(capsys.readouterr().out) == {"status": "BLOCKED", "report": "kept"}


def test_clean_transport_cannot_override_failed_guest():
    report = {
        "status": "PASS",
        "exit_status": 0,
        "events": [{"event": "bootstrap_failure", "command_exit_status": 100}],
    }
    host.propagate_status(report)
    assert report["vm_exit_status"] == 0 and report["status"] == "BLOCKED"
    assert report["bootstrap_exit_status"] == 100 and report["exit_status"] != 0


@pytest.mark.parametrize(
    "damage",
    ["changed", "missing", "link", "extra", "sources", "fragment", "partial", "repeat", None],
)
def test_private_archive_cache_exact_and_exclusive(tmp_path, damage):
    name = "bsdutils_1%3a2.41.3-3ubuntu2.4_amd64.deb"
    src = tmp_path / name
    src.write_bytes(b"pinned")
    manifest = {name: boot.digest(src)}
    root = tmp_path / "private"
    boot.cache_inputs([src], manifest, root)
    disk = root / "archives" / name
    assert disk.read_bytes() == src.read_bytes()
    if damage == "changed":
        disk.write_bytes(b"forged")
    elif damage == "missing":
        disk.unlink()
    elif damage == "link":
        disk.unlink()
        disk.symlink_to(src)
    elif damage == "extra":
        (disk.parent / "other.deb").touch()
    elif damage == "sources":
        (root / "sources.list").write_text("deb https://invalid.invalid/ stable main")
    elif damage == "fragment":
        (root / "sources.list.d/network.list").touch()
    elif damage == "partial":
        (disk.parent / "partial/old").touch()
    elif damage == "repeat":
        with pytest.raises(FileExistsError):
            boot.cache_inputs([src], manifest, root)
        return
    if damage:
        with pytest.raises(RuntimeError):
            boot.verify_cache(manifest, root)
    else:
        boot.verify_cache(manifest, root)


@pytest.mark.parametrize(
    "change",
    ["none", "relative", "other_root", "repeat", "mismatch", "recursive", "warning", "valid"],
)
def test_exact_guest_dpkg_handoff(change):
    from tools.supervised_development_staging_apt import verify_handoff

    name = "libc-dev-bin_2.43-2ubuntu2.8_amd64.deb"
    path = str(boot.APT_ROOT / "archives" / name)
    vector = "/usr/bin/dpkg --status-fd 12 --no-triggers --unpack --auto-deconfigure "
    trace = {
        "none": "",
        "relative": vector + name,
        "other_root": vector + "/tmp/" + name,
        "repeat": vector + path + " " + path,
        "mismatch": vector + path.replace("2.8", "2.7"),
        "recursive": vector + "--recursive /tmp/folder",
        "warning": "W: lock missing\n" + vector + path,
        "valid": vector + path + "\n/usr/bin/dpkg --configure --pending",
    }[change]
    if change == "valid":
        assert verify_handoff(trace, [name]) == [path]
    else:
        with pytest.raises(RuntimeError):
            verify_handoff(trace, [name])


@pytest.mark.parametrize("state", ["failed", "unloaded", "still_running", "timeout", "finishes"])
def test_cloud_init_single_process_must_finish(monkeypatch, state):
    busy = "LoadState=loaded\nActiveState=active\nMainPID=877\nResult=success"
    good = "LoadState=loaded\nActiveState=inactive\nMainPID=0\nResult=success"
    samples = iter(
        {
            "failed": [good.replace("success", "exit-code")],
            "unloaded": [good.replace("loaded", "not-found")],
            "still_running": [good.replace("PID=0", "PID=877")],
            "timeout": [busy],
            "finishes": [busy, good],
        }[state]
    )
    times = iter([0, 61 if state == "timeout" else 1])
    monkeypatch.setattr(boot.time, "monotonic", lambda: next(times))
    monkeypatch.setattr(boot.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(boot, "output", lambda args: next(samples))
    if state == "finishes":
        boot.cloud_quiescence()
    else:
        with pytest.raises(RuntimeError, match="not_quiescent"):
            boot.cloud_quiescence()


def test_apt_gate_never_disables_native_locks_or_requests_debug_install():
    cmd = boot.apt_command(["/mnt/jarvis-input/guest-debs/pkg.deb"], simulate=False)
    assert "--no-download" in cmd and "--no-remove" in cmd
    assert "--simulate" not in cmd and "Debug::" not in " ".join(cmd)
    assert "DPkg::Lock::Timeout=0" in cmd
    assert "Acquire::Retries=0" in cmd
    assert all("http" not in arg for arg in cmd)


@pytest.mark.parametrize(
    "fault", [None, "attempt", "base", "serial", "launch", "progress", "other_guest"]
)
def test_failed_offline_guest_is_bound_to_both_reports(tmp_path, monkeypatch, fault):
    from tools.supervised_development_staging_io import inventory, encoded, sha_file

    base = tmp_path / "base"
    base.mkdir()
    row = {
        "status": "BLOCKED",
        "scenario": "image_preparation",
        "source": "a" * 40,
        "run_id": "run",
        "bootstrap_exit_status": 2,
    }
    save_new(base / "report.json", row)
    (base / "serial.raw").write_bytes(b"failed")
    save_new(tmp_path / "launch-base.json", {"run_id": "run"})
    for i in range(2):
        attempt = tmp_path / "attempts" / str(i)
        attempt.mkdir(parents=True)
        report = {
            "status": "BLOCKED",
            "base_preparation": {**row, "evidence_directory": str(base)},
            "results": [],
            "actual_provider_spend_usd": 0,
            "production_authority": False,
            "coverage": {"scenarios": [{"status": "NOT_RUN"} for _ in range(21)]},
        }
        if fault == "progress" and i:
            report["coverage"]["scenarios"][0]["status"] = "PASS"
        if fault == "other_guest" and i:
            report["base_preparation"]["run_id"] = "different"
        save_new(attempt / "report.json", report)
    files = {
        "base": base / "report.json",
        "serial": base / "serial.raw",
        "launch": tmp_path / "launch-base.json",
    }
    pins = {key: sha_file(path) for key, path in files.items()}
    pins.update(
        source=row["source"],
        attempts_sha256=hashlib.sha256(encoded(inventory(tmp_path / "attempts"))).hexdigest(),
    )
    monkeypatch.setattr(recovery, "OFFLINE_FAILURE", pins)
    monkeypatch.setattr(recovery, "trusted", lambda p: None)
    if fault in files:
        files[fault].write_bytes(b"changed")
    if fault == "attempt":
        (tmp_path / "attempts/0/report.json").write_bytes(b"changed")
    if fault:
        with pytest.raises(RuntimeError, match="offline_"):
            recovery.verify_offline_failure(tmp_path)
    else:
        recovery.verify_offline_failure(tmp_path)


def test_new_stopped_journal_requires_original_checkpoint_and_one_launch(tmp_path):
    prior = {
        "required": True,
        "retained_campaign": recovery.RETAINED,
        "journal_sha256": "a" * 64,
        "overlay_sha256": recovery.RETAINED["overlay"],
    }
    campaign = recovery.OFFLINE_FAILURE
    descriptor = {"run_id": str(uuid.uuid4())}
    (tmp_path / "base").mkdir()
    save_new(tmp_path / "launch-base.json", descriptor)
    save_new(tmp_path / "base/runtime-unit.json", descriptor)
    j = Journal(tmp_path / "checkpoint", {}, create=True)
    try:
        j.session(str(uuid.uuid4()), actor_uid=1000)
        j.perform("bundle", {}, lambda: {}, lambda r: None)
        j.perform("legacy_preservation", {}, lambda: prior, lambda r: None)
        j.append("INTENT", "base", {})
        j.append("LAUNCH_INTENT", "base", {}, descriptor)
        j.append("COMMITTED", "base", {}, {"report_sha256": campaign["base"]})
        stop = {"stage": "base", "scenario": "image_preparation", "error": None}
        j.perform("campaign_stop", stop, lambda: {"quiescent": True}, lambda r: None)
        j.session(str(uuid.uuid4()), actor_uid=1000)
        recovery.verify_stopped_history(j, tmp_path, campaign=campaign, preservation=prior)
        with pytest.raises(RuntimeError, match="retained_receipt_changed"):
            recovery.verify_stopped_history(
                j, tmp_path, campaign=campaign, preservation={**prior, "journal_sha256": "b" * 64}
            )
        with pytest.raises(RuntimeError, match="missing_prior"):
            recovery.verify_stopped_history(j, tmp_path, campaign=campaign)
    finally:
        j.close()
