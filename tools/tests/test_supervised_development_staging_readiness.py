"""Non-privileged regressions for guest-only prerequisite validation."""

import hashlib
from pathlib import Path
import shutil
import stat
import struct
import subprocess
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest

from tools import supervised_development_staging_inputs as inputs
from tools import supervised_development_staging_readiness as ready
from tools import supervised_development_staging_guest as guest
from tools import supervised_development_staging_scenarios as scenarios
from tools import supervised_development_staging_recovery as recovery
from tools.supervised_development_staging import REQUIRED_ASSERTIONS, SCENARIOS
from tools.supervised_development_staging_io import encoded, read_json, save_new


@pytest.mark.parametrize("bad", [None, "owner", "link", "write", "multiple", "executable"])
def test_path_trust_at_every_level(monkeypatch, bad):
    path = Path("/mnt/jarvis-input/source/tools") / inputs.LOCK

    def inspect(p):
        mode = stat.S_IFREG | 0o555 if p == path else stat.S_IFDIR | 0o755
        uid = 0
        if str(p) == "/mnt/jarvis-input":
            if bad == "owner":
                uid = 1000
            if bad == "link":
                mode = stat.S_IFLNK | 0o777
            if bad == "write":
                mode |= 0o020
        if bad == "executable" and p == path:
            mode = stat.S_IFREG | 0o444
        return NS(st_uid=uid, st_mode=mode, st_nlink=2 if bad == "multiple" else 1)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", inspect)
        if bad:
            with pytest.raises(RuntimeError, match="runtime_untrusted:/mnt/jarvis-input"):
                ready.protected(path, executable=True)
        else:
            ready.protected(path, executable=True)


def test_real_rock_ridge_chain(tmp_path):
    if not shutil.which("genisoimage") or not shutil.which("isoinfo"):
        pytest.skip("local ISO utilities unavailable")
    root = tmp_path / "media"
    tools = root / "source/tools"
    tools.mkdir(parents=True)
    for d in (root, tools.parent, tools):
        d.chmod(0o755)
    (tools / inputs.LOCK).touch()
    (tools / inputs.LOCK).chmod(0o644)
    iso = tmp_path / "t.iso"
    subprocess.run(
        [
            "genisoimage",
            "-quiet",
            "-R",
            "-uid",
            "0",
            "-gid",
            "0",
            "-J",
            "-iso-level",
            "3",
            "-o",
            str(iso),
            str(root),
        ],
        check=True,
    )
    inputs.check_iso(iso, tmp_path)
    assert len(read_json(tmp_path / "guest-media-ownership.json")) == 4


@pytest.mark.parametrize(
    "wrong", ["drwxr-xr-x 4 1750 1750", "drwxrwxr-x 4 0 0", "lrwxrwxrwx 4 0 0"]
)
def test_reject_build_identity_or_writable_iso(wrong):
    with pytest.raises(ValueError, match="untrusted_rock_ridge_path:/"):
        inputs.rock_ridge(f"Directory listing of /\n{wrong} . ")


def test_guest_digest_requires_complete_python_and_real_targets():
    lock = {
        "stdlib_sha256": hashlib.sha256(
            encoded({"ensurepip/bootstrap.py": "a", "lib.so": "b"})
        ).hexdigest(),
        "executable": "/usr/bin/python3.14",
        "sha256": "c",
    }
    files = {
        "usr/bin/python3.14": "c",
        "usr/lib/shared.so": "b",
        inputs.PREFIX + "ensurepip/bootstrap.py": "a",
    }
    links = {inputs.PREFIX + "lib.so": "../shared.so"}
    assert inputs.python_digests(files, links, lock)["files"] == 2
    for bad in ("lib.so", "missing"):
        with pytest.raises(ValueError, match="link_cycle|unknown_target"):
            inputs.python_digests(files, {inputs.PREFIX + "lib.so": bad}, lock)
    files.pop(inputs.PREFIX + "ensurepip/bootstrap.py")
    with pytest.raises(ValueError, match="inventory_mismatch"):
        inputs.python_digests(files, links, lock)


def test_fixture_is_read_only_and_write_once(tmp_path):
    path = tmp_path / "fixture"
    guest.write_new(path, b"data", 0o444)
    assert stat.S_IMODE(path.stat().st_mode) == 0o444
    with pytest.raises(FileExistsError):
        guest.write_new(path, b"new", 0o444)
    with pytest.raises(RuntimeError):
        guest.write_new(tmp_path / "bad", b"bad", 0o666)


@pytest.mark.parametrize("mutation", ["uid", "gid", "permissions", "type", "links"])
def test_socket_substitution(monkeypatch, mutation):
    p = Path("/run/jarvis-autonomy-broker/operator.sock")
    m = NS(st_mode=stat.S_IFSOCK | 0o660, st_uid=0, st_gid=1000, st_nlink=1)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "lstat", lambda self: m)
        ready.metadata(p, stat.S_IFSOCK, 0, 1000, 0o660)
        m.__dict__.update(
            {
                "uid": {"st_uid": 1000},
                "gid": {"st_gid": 980},
                "permissions": {"st_mode": stat.S_IFSOCK | 0o666},
                "type": {"st_mode": stat.S_IFREG | 0o660},
                "links": {"st_nlink": 2},
            }[mutation]
        )
        with pytest.raises(RuntimeError, match="runtime_metadata"):
            ready.metadata(p, stat.S_IFSOCK, 0, 1000, 0o660)


@pytest.mark.parametrize("peer", [(2, 0, 0), (1, 1000, 0), (1, 0, 1000)])
def test_broker_peer_checked_before_send(monkeypatch, peer):
    sock = MagicMock()
    conn = sock.return_value.__enter__.return_value
    conn.getsockopt.return_value = struct.pack("3i", *peer)
    monkeypatch.setattr(scenarios.socket, "socket", sock)
    with pytest.raises(RuntimeError, match="operator_server_identity"):
        scenarios.ipc({})
    conn.sendall.assert_not_called()


@pytest.mark.parametrize(
    "field",
    ["DropInPaths", "LoadState", "ActiveState", "FragmentPath", "MemoryMax", "NoNewPrivileges"],
)
def test_effective_unit_enforced(monkeypatch, field):
    props = {
        "FragmentPath": str(ready.SYSTEM / ready.CONTROLLER),
        "LoadState": "loaded",
        "ActiveState": "inactive",
        "DropInPaths": "",
        "MemoryMax": "4294967296",
        "NoNewPrivileges": "yes",
    }
    expected = {k: props[k] for k in ("MemoryMax", "NoNewPrivileges")}
    monkeypatch.setattr(
        ready, "systemctl", lambda *a: NS(stdout="\n".join(k + "=" + v for k, v in props.items()))
    )
    ready.unit(ready.CONTROLLER, "inactive", expected)
    props[field] = "unexpected"
    with pytest.raises(RuntimeError, match=field):
        ready.unit(ready.CONTROLLER, "inactive", expected)


@pytest.mark.parametrize("bad", ["extra_group", "duplicate_uid", "wrong_gid", "messagebus", None])
def test_guest_accounts(monkeypatch, bad):
    entries = [
        NS(pw_name=n, pw_uid=u, pw_gid=g, pw_dir=h, pw_shell="/usr/sbin/nologin")
        for n, u, g, h in (
            ("aaron", 1000, 1000, "/home/aaron"),
            ("jarvis-autonomy", 995, 980, "/var/lib/jarvis-autonomy"),
            ("jarvis-integration", 994, 979, "/nonexistent"),
            ("messagebus", 995 if bad == "messagebus" else 990, 991, "/"),
        )
    ]
    groups = [NS(gr_gid=e.pw_gid, gr_name=e.pw_name, gr_mem=[]) for e in entries]
    if bad == "duplicate_uid":
        entries.append(entries[1])
    if bad == "wrong_gid":
        entries[1].pw_gid = 979
    monkeypatch.setattr(ready.pwd, "getpwall", lambda: entries)
    monkeypatch.setattr(ready.pwd, "getpwnam", lambda n: next(e for e in entries if e.pw_name == n))
    monkeypatch.setattr(ready.grp, "getgrall", lambda: groups)
    monkeypatch.setattr(ready.grp, "getgrgid", lambda g: next(e for e in groups if e.gr_gid == g))
    monkeypatch.setattr(
        ready.os, "getgrouplist", lambda n, g: [g, 0] if bad == "extra_group" else [g]
    )
    if bad:
        with pytest.raises(RuntimeError, match="account_mapping"):
            ready.accounts()
    else:
        assert ready.accounts()["worker"] == [995, 980]


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "security",
        "accounts",
        "directories",
        "code_and_environment",
        "identity",
        "start_services",
        "services",
        "verify_peers",
    ],
)
def test_preflight_orders_services_and_retains_first_rejection(tmp_path, monkeypatch, bad):
    monkeypatch.setattr(
        ready,
        "guest_gate",
        lambda root: {"scenario": SCENARIOS[0], "run_id": "run", "harness_source": "source"},
    )
    monkeypatch.setattr(ready, "STATE", tmp_path)
    monkeypatch.setattr(ready, "INPUT", tmp_path)
    save_new(tmp_path / "host-parity.json", {"directories": {}, "controller_properties": {}})
    names = [
        "security",
        "accounts",
        "directories",
        "code_and_environment",
        "identity",
        "start_services",
        "services",
        "verify_peers",
    ]
    executed = []

    def step(name):
        def run(*args):
            executed.append(name)
            if name == bad:
                raise RuntimeError("denied")
            return name

        return run

    for n in names:
        monkeypatch.setattr(ready, n, step(n))
    monkeypatch.setattr(ready, "stopped", MagicMock(side_effect=["before", "after"]))
    if bad:
        with pytest.raises(RuntimeError, match="runtime_readiness_failed"):
            ready.validate_runtime("test")
        assert executed == names[: names.index(bad) + 1]
        assert read_json(tmp_path / "readiness-failure.json")["status"] == "BLOCKED"
        assert not (tmp_path / "provisioned.json").exists()
    else:
        proof = ready.validate_runtime("test")
        assert executed == names and read_json(tmp_path / "provisioned.json") == proof
        assert all("runtime_infrastructure_verified" in REQUIRED_ASSERTIONS[s] for s in SCENARIOS)


@pytest.mark.parametrize(
    "bad", [None, "launch", "stage", "quiescence", "receipt", "disk", "frozen"]
)
@pytest.mark.parametrize(
    "campaign", [recovery.RUNTIME_FAILURE, recovery.DRIVER_FAILURE], ids=["bootstrap", "driver"]
)
def test_two_launch_checkpoint_cannot_be_replayed_or_replaced(tmp_path, bad, campaign):
    first = SCENARIOS[0]
    events = []
    stages = {
        s: {"event": "COMMITTED"}
        for s in ("bundle", "legacy_preservation", "base", "freeze_base", first, "campaign_stop")
    }
    stages["legacy_preservation"]["result"] = {"prior": 1}
    stages["campaign_stop"].update(
        input={"stage": first, "scenario": first, "error": None}, result={"quiescent": True}
    )
    frozen = tmp_path / "frozen"
    frozen.write_bytes(b"base")
    digest = recovery.sha_file(frozen)
    stages["freeze_base"]["result"] = {"sha256": digest, "source_sha256": digest}
    for stage in ("base", first):
        directory = tmp_path / stage
        disk = directory / "guest-state"
        disk.mkdir(parents=True)
        save_new(
            disk / "staging-owner.json",
            {
                "scenario": "image_preparation" if stage == "base" else stage,
                "source": campaign["source"],
                "evidence": str(directory),
            },
        )
        (disk / "guest.qcow2").write_bytes(stage.encode())
        save_new(directory / "report.json", {})
        launch = {"stage": stage}
        save_new(directory / "runtime-unit.json", launch)
        save_new(tmp_path / ("launch-" + stage + ".json"), launch)
        events.append({"event": "LAUNCH_INTENT", "stage": stage, "result": launch})
        stages[stage].update(
            input={"base_sha256": digest},
            result={"report_sha256": recovery.sha_file(directory / "report.json")},
        )
    journal = NS(verify=lambda: (events, stages))
    if bad == "launch":
        events.append(events[-1])
    if bad == "stage":
        stages[SCENARIOS[1]] = {"event": "COMMITTED"}
    if bad == "quiescence":
        stages["campaign_stop"]["result"]["quiescent"] = False
    if bad == "receipt":
        stages[first]["result"] = {}
    if bad == "disk":
        (tmp_path / "base/guest-state/guest.qcow2").write_bytes(b"changed")
    if bad == "frozen":
        frozen.write_bytes(b"changed")
    if bad:
        with pytest.raises(RuntimeError):
            recovery.runtime_history(journal, tmp_path, {"prior": 1}, frozen, campaign=campaign)
    else:
        assert (
            recovery.runtime_history(journal, tmp_path, {"prior": 1}, frozen, campaign=campaign)[
                "base"
            ]
            == digest
        )


def test_systemctl_must_return_explicit_empty_dropins(monkeypatch):
    name = "jarvis-autonomy-guardian.service"
    output = f"LoadState=loaded\nFragmentPath={ready.SYSTEM / name}\nActiveState=active\n"
    command = MagicMock(return_value=NS(stdout=output))
    monkeypatch.setattr(ready, "systemctl", command)
    with pytest.raises(RuntimeError, match="DropInPaths"):
        ready.unit(name, "active")
    args = command.call_args.args
    assert "--all" in args and any(
        arg.startswith("--property=") and "DropInPaths" in arg for arg in args
    )
    command.return_value.stdout = output + "DropInPaths=\n"
    assert ready.unit(name, "active")["DropInPaths"] == ""


@pytest.mark.parametrize(
    "bad", [None, "guardian", "operator", "work", "task", "call", "generation"]
)
def test_read_only_peer_gate(monkeypatch, bad):
    monkeypatch.setattr(
        ready,
        "stopped",
        MagicMock(side_effect=["generation", "changed" if bad == "generation" else "generation"]),
    )
    monkeypatch.setattr(ready, "tasks", lambda: [1] if bad == "task" else [])
    monkeypatch.setattr(ready, "calls", lambda: [1] if bad == "call" else [])

    def owner(action, body):
        if action == "guardian":
            assert body == {}
            return {"state": "STOPPED", "trusted": bad != "guardian", "generation": "generation"}
        assert action == "ipc" and body == {
            "version": 1,
            "action": "improvement_status",
            "limit": 50,
            "offset": 0,
        }
        return {
            "ok": bad != "operator",
            "result": {
                "version": 1,
                "protocol": "bounded-improvement-v1",
                "offers": [],
                "work": [1] if bad == "work" else [],
            },
        }

    monkeypatch.setattr(ready, "owner", owner)
    if bad:
        with pytest.raises(RuntimeError):
            ready.verify_peers(None)
    else:
        assert ready.verify_peers(None) == "generation"
