"""Reviewed, explicit staging installation and isolated qualification coordinator.

Default --preflight is unprivileged/read-only. --install-and-qualify requires
local owner sudo AND the exact approved installation-manifest SHA256. No host
Jarvis unit, policy, key, database or journal is modified. No production API is
called. VM evidence is retained on failures; no task retry or package rollback.
"""

from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import socket
import signal
import subprocess
import time
import traceback
import uuid

from tools.supervised_development_staging import SCENARIOS
from tools.supervised_development_staging_io import (
    EvidenceStream,
    encoded,
    inventory,
    read_json,
    save_new,
    sha_file,
)

ROOT_PARENT = Path("/var/lib/jarvis-staging-images")
ROOT = ROOT_PARENT  # main selects only a validated SHA256 child before any operation
STATE = Path("/var/lib/jarvis-staging-vm")
EVIDENCE = Path("/var/lib/jarvis-staging-evidence")
UNIT = "jarvis-staging-vm.service"
RUNTIME_UNIT = Path("/run/systemd/system") / UNIT
RUNTIME = Path("/run/jarvis-staging-vm")
IMAGE = "ubuntu-26.04-server-cloudimg-amd64.img"
ENV = {"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"}
UNIT_PROPERTIES = (
    "LoadState",
    "ActiveState",
    "SubState",
    "Result",
    "ExecMainCode",
    "ExecMainStatus",
    "InvocationID",
    "MainPID",
    "ExecMainStartTimestampMonotonic",
)


def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)


def command(args, *, timeout=60, output=None):
    if output is not None:
        with output.open("xb") as f:
            p = subprocess.run(
                args,
                stdin=subprocess.DEVNULL,
                stdout=f,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                env=ENV,
            )
        require(p.returncode == 0, "command_failed:" + args[0] + ":" + str(p.returncode))
        return ""
    p = subprocess.run(
        args, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout, env=ENV
    )
    require(
        p.returncode == 0,
        "command_failed:" + args[0] + ":" + str(p.returncode) + ":" + p.stderr[-2000:],
    )
    return p.stdout


def unit_state(unit=UNIT, *, user=False):
    args = ["systemctl", *(["--user"] if user else []), "show", unit]
    for name in UNIT_PROPERTIES:
        args.extend(["-p", name])
    # show returns structured not-found/inactive for a genuinely absent unit.
    # Bus, permissions, timeout and malformed replies always remain errors.
    raw = command(args)
    lines = [line.split("=", 1) for line in raw.splitlines()]
    require(all(len(line) == 2 for line in lines), "invalid_systemd_properties")
    state = dict(lines)
    require(
        len(lines) == len(state) and set(state) == set(UNIT_PROPERTIES),
        "incomplete_systemd_properties",
    )
    require(state["LoadState"] in ("loaded", "not-found"), "systemd_unit_not_loadable")
    require(
        state["ActiveState"] in ("inactive", "failed", "active", "activating", "deactivating"),
        "unknown_systemd_state",
    )
    for key in ("MainPID", "ExecMainCode", "ExecMainStatus", "ExecMainStartTimestampMonotonic"):
        require(state[key].isdigit(), "invalid_systemd_numeric_property")
    if state["LoadState"] == "not-found":
        require(
            state["ActiveState"] == "inactive"
            and state["SubState"] == "dead"
            and state["MainPID"] == "0",
            "inconsistent_absent_unit",
        )
    return state


def prepare_unit(unit=UNIT, *, user=False):
    state = unit_state(unit, user=user)
    require(
        state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0",
        "staging_service_already_running",
    )
    if state["ActiveState"] == "failed":
        command(["systemctl", *(["--user"] if user else []), "reset-failed", unit])
        state = unit_state(unit, user=user)
        require(
            state["ActiveState"] == "inactive" and state["MainPID"] == "0",
            "failed_state_not_cleared",
        )
    return state


def stop_unit(unit=UNIT, *, user=False):
    state = unit_state(unit, user=user)
    if state["ActiveState"] not in ("inactive", "failed") or state["MainPID"] != "0":
        command(["systemctl", *(["--user"] if user else []), "stop", unit])
        state = unit_state(unit, user=user)
    require(
        state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0",
        "staging_service_not_quiescent",
    )
    return state


def terminal_unit(state):
    return state["ActiveState"] in ("inactive", "failed") or (
        state["ActiveState"] == "active" and state["SubState"] == "exited"
    )


def successful_exit(state, invocation):
    # An automatically unloaded unit loses its invocation/exit status. It can
    # never supply success evidence, even if systemd reports its default zero.
    return (
        bool(invocation)
        and state["InvocationID"] == invocation
        and (
            state["LoadState"] == "loaded"
            and terminal_unit(state)
            and state["MainPID"] == "0"
            and state["ExecMainCode"] == "1"
            and state["ExecMainStatus"] == "0"
            and state["Result"] == "success"
        )
    )


def validate_bundle(directory, expected):
    require(re.fullmatch("[a-f0-9]{64}", expected) is not None, "approved_manifest_digest_required")
    manifest = directory / "installation.json"
    require(
        not directory.is_symlink() and not manifest.is_symlink() and sha_file(manifest) == expected,
        "installation_manifest_changed",
    )
    value = read_json(manifest, 32 * 1024**2)
    require(
        value["purpose"] == "jarvis-isolated-staging" and value["production_authority"] is False,
        "production_authority_forbidden",
    )
    actual = inventory(directory)
    actual.pop("installation.json")
    require(not any("link" in item for item in actual.values()), "installation_symlink_forbidden")
    require(actual == value["files"], "installation_inputs_changed")
    require(
        sha_file(directory / "media/media.json") == value["media_sha256"], "media_manifest_changed"
    )
    require(sha_file(directory / IMAGE) == value["image_sha256"], "base_image_changed")
    from tools.supervised_development_staging import LIMITS

    require(value["limits"] == LIMITS, "staging_limits_changed")
    require([r["id"] for r in value["scenarios"]] == list(SCENARIOS), "scenario_inventory_changed")
    require(
        value["host"]["network_devices"]
        == value["host"]["shared_directories"]
        == value["host"]["passthrough_devices"]
        == [],
        "host_attachment_forbidden",
    )
    return value


def host_preflight():
    memory = dict(
        (line.split(":")[0], int(line.split()[1]) * 1024)
        for line in Path("/proc/meminfo").read_text().splitlines()
    )
    cpu = Path("/proc/cpuinfo").read_text()
    require(" vmx " in cpu or " svm " in cpu, "hardware_virtualization_missing")
    require(Path("/dev/kvm").exists(), "kvm_device_missing")
    require(Path("/sys/fs/cgroup/cgroup.controllers").exists(), "cgroup_v2_required")
    require(memory["MemAvailable"] >= 12 * 1024**3, "insufficient_available_ram")
    require(shutil.disk_usage("/var/lib").free >= 100 * 1024**3, "insufficient_staging_disk")
    require(os.cpu_count() >= 4, "insufficient_cpus")
    research = subprocess.run(
        ["systemctl", "--user", "is-active", "jarvis-developer.service"],
        capture_output=True,
        text=True,
        timeout=10,
        env={
            **ENV,
            "XDG_RUNTIME_DIR": "/run/user/1000",
            "DBUS_SESSION_BUS_ADDRESS": "unix:path=/run/user/1000/bus",
        },
        **({"user": 1000, "group": 1000, "extra_groups": []} if os.geteuid() == 0 else {}),
    )
    require(research.stdout.strip() == "active", "production_research_not_active")
    return {
        "research_service": research.stdout.strip(),
        "available_memory_bytes": memory["MemAvailable"],
        "total_memory_bytes": memory["MemTotal"],
        "disk_free_bytes": shutil.disk_usage("/var/lib").free,
        "cpus": os.cpu_count(),
        "kernel": os.uname().release,
        "kvm_owner": Path("/dev/kvm").stat().st_uid,
        "kvm_group": Path("/dev/kvm").stat().st_gid,
        "kvm_access_without_admin": os.access("/dev/kvm", os.R_OK | os.W_OK),
        "ksm_run": Path("/sys/kernel/mm/ksm/run").read_text().strip(),
        "production_units": {
            name: subprocess.run(
                ["systemctl", "is-active", name], capture_output=True, text=True
            ).stdout.strip()
            for name in (
                "jarvis-autonomy-guardian.service",
                "jarvis-autonomy-broker-operator.socket",
            )
        },
    }


def protected_guardian():
    import importlib.util
    import sys

    path = Path("/usr/local/libexec/jarvis-autonomy/guardian.py")
    for p in (path, *path.parents):
        require(
            not p.is_symlink() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022,
            "production_guardian_source_untrusted",
        )
    spec = importlib.util.spec_from_file_location("installed_readonly_guardian", path)
    module = importlib.util.module_from_spec(spec)
    previous = sys.dont_write_bytecode
    try:
        sys.dont_write_bytecode = True
        spec.loader.exec_module(module)
    finally:
        sys.dont_write_bytecode = previous
    status = module.Guardian().status()
    require(
        status.get("trusted") is True and status.get("state") == "STOPPED",
        "production_guardian_not_trusted_stopped",
    )
    return status


def copy_verified(source, destination, value):
    """Copy pinned regular files through no-follow directory descriptors.

    Keep the new root private until every byte is authenticated. A user-owned
    preparation directory never gets to redirect a root read through a link.
    """
    destination.mkdir(mode=0o700)
    source_fd = os.open(source, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    entries = {
        **value["files"],
        "installation.json": {"sha256": sha_file(source / "installation.json"), "mode": 0o600},
    }
    try:
        for name, item in entries.items():
            from tools.supervised_development_staging_io import relative

            relative(name)
            if item.get("directory"):
                (destination / name).mkdir(mode=0o755, parents=True, exist_ok=True)
                continue
            require("sha256" in item, "nonregular_installation_input")
            parent = os.dup(source_fd)
            try:
                parts = Path(name).parts
                for part in parts[:-1]:
                    child = os.open(
                        part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent
                    )
                    os.close(parent)
                    parent = child
                fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent)
                import stat

                with os.fdopen(fd, "rb") as stream:
                    info = os.fstat(stream.fileno())
                    require(
                        stat.S_ISREG(info.st_mode) and info.st_nlink == 1,
                        "unsafe_installation_input",
                    )
                    target = destination / name
                    target.parent.mkdir(parents=True, exist_ok=True)
                    with target.open("xb") as out:
                        shutil.copyfileobj(stream, out, 1024**2)
                    require(
                        sha_file(target) == item["sha256"], "installation_input_changed_during_copy"
                    )
                    target.chmod(item["mode"])
            finally:
                os.close(parent)
        # Preserve expected directory modes before the full inventory comparison.
        for name, item in reversed(list(value["files"].items())):
            if item.get("directory"):
                (destination / name).chmod(item["mode"])
    finally:
        os.close(source_fd)


def qemu_arguments(run_id):
    require(str(uuid.UUID(run_id)) == run_id, "vm_uuid_invalid")
    run = STATE / "run"
    return [
        "/usr/bin/qemu-system-x86_64",
        "-name",
        "jarvis-staging",
        "-uuid",
        run_id,
        "-machine",
        "q35,accel=kvm",
        "-cpu",
        "host",
        "-smp",
        "4",
        "-m",
        "8192",
        "-nodefaults",
        "-no-user-config",
        "-display",
        "none",
        "-monitor",
        "none",
        "-nic",
        "none",
        "-sandbox",
        "on,obsolete=deny,elevateprivileges=deny,spawn=deny,resourcecontrol=deny",
        "-drive",
        f"file={run}/guest.qcow2,format=qcow2,if=virtio",
        "-drive",
        f"file={ROOT}/input.iso,format=raw,media=cdrom,readonly=on",
        "-drive",
        f"file={run}/seed.iso,format=raw,media=cdrom,readonly=on",
        "-serial",
        f"file:{run}/console.log",
        "-chardev",
        f"socket,id=report,path={RUNTIME}/report.sock,server=on,wait=on",
        "-serial",
        "chardev:report",
    ]


def vm_unit(run_id):
    args = qemu_arguments(run_id)
    # Every argument is fixed or a validated UUID/fixed absolute path; no shell.
    return (
        "[Unit]\nDescription=Offline Jarvis staging VM\nConditionPathExists=/dev/kvm\n"
        "[Service]\nType=exec\nRemainAfterExit=yes\nDynamicUser=yes\nSupplementaryGroups=kvm\n"
        "StateDirectory=jarvis-staging-vm\nStateDirectoryMode=0700\nRuntimeDirectory=jarvis-staging-vm\nRuntimeDirectoryMode=0700\n"
        "ExecStart=" + " ".join(args) + "\n"
        "UMask=0077\nNoNewPrivileges=yes\nCapabilityBoundingSet=\nAmbientCapabilities=\n"
        "ProtectSystem=strict\nProtectHome=yes\nPrivateNetwork=yes\nPrivateTmp=yes\n"
        "DevicePolicy=closed\nDeviceAllow=/dev/kvm rw\nProtectKernelTunables=yes\n"
        "ProtectKernelModules=yes\nProtectKernelLogs=yes\nProtectControlGroups=yes\n"
        "RestrictSUIDSGID=yes\nLockPersonality=yes\nRestrictRealtime=yes\nRestrictAddressFamilies=AF_UNIX\n"
        "ReadOnlyPaths=" + str(ROOT) + "\n"
        "InaccessiblePaths=-/etc/jarvis-autonomy -/etc/jarvis-supervised-provider -/etc/jarvis-development-integration "
        "-/var/lib/jarvis-autonomy -/var/lib/jarvis-autonomy-broker -/var/lib/jarvis-autonomy-guardian "
        "-/var/lib/jarvis-development-integration -/run/jarvis-autonomy-broker -/run/jarvis-autonomy-guardian "
        "-/run/jarvis-autonomy-status -/run/jarvis-development-integration -/run/docker.sock\n"
        "MemoryMax=10G\nMemorySwapMax=0\nCPUQuota=400%\nCPUWeight=10\nTasksMax=512\n"
        "RuntimeMaxSec=2400\nTimeoutStopSec=30\nKillMode=control-group\nRestart=no\n"
    )


def seed(value, run_id, scenario, target):
    target.mkdir()
    run = {
        k: value[k]
        for k in (
            "purpose",
            "production_authority",
            "canonical_source",
            "candidate_source",
            "harness_source",
            "media_sha256",
        )
    }
    run.update(run_id=run_id, scenario=scenario)
    bootstrap = (
        ROOT / "bundle/media/source/tools/supervised_development_staging_bootstrap.py"
    ).read_text()
    config = {
        "users": [],
        "disable_root": True,
        "ssh_pwauth": False,
        "ssh_deletekeys": True,
        "package_update": False,
        "package_upgrade": False,
        "network": {"config": "disabled"},
        "write_files": [
            {
                "path": "/etc/jarvis-staging/run.json",
                "permissions": "0644",
                "owner": "root:root",
                "content": json.dumps(run),
            },
            {
                "path": "/usr/local/libexec/jarvis-staging-bootstrap.py",
                "permissions": "0644",
                "owner": "root:root",
                "content": bootstrap,
            },
            {
                "path": "/etc/cloud/cloud.cfg.d/99-jarvis-offline.cfg",
                "permissions": "0644",
                "content": "datasource_list: [ NoCloud ]\nnetwork: {config: disabled}\n",
            },
        ],
        "runcmd": (
            [
                [
                    "/usr/bin/python3",
                    "-I",
                    "-B",
                    "/usr/local/libexec/jarvis-staging-bootstrap.py",
                    "prepare",
                ]
            ]
            if scenario == "image_preparation"
            else [
                [
                    "/usr/bin/systemctl",
                    "start",
                    "--no-block",
                    "jarvis-staging-qualification.service",
                ]
            ]
        ),
    }
    (target / "user-data").write_text("#cloud-config\n" + json.dumps(config))
    (target / "meta-data").write_text(
        json.dumps({"instance-id": run_id, "local-hostname": "jarvis-staging"})
    )
    (target / "network-config").write_text("version: 2\nethernets: {}\n")


def image_tool(args, evidence):
    # Never parse guest-modified qcow data as host root.
    props = {
        "DynamicUser": "yes",
        "StateDirectory": "jarvis-staging-vm",
        "StateDirectoryMode": "0700",
        "ProtectSystem": "strict",
        "ProtectHome": "yes",
        "PrivateNetwork": "yes",
        "PrivateDevices": "yes",
        "NoNewPrivileges": "yes",
        "CapabilityBoundingSet": "",
        "RestrictAddressFamilies": "AF_UNIX",
        "MemoryMax": "2G",
        "MemorySwapMax": "0",
        "CPUQuota": "400%",
        "TasksMax": "64",
        "RuntimeMaxSec": "300",
        "TimeoutStopSec": "10",
        "KillMode": "control-group",
        "InaccessiblePaths": "-/etc/jarvis-autonomy -/etc/jarvis-supervised-provider -/etc/jarvis-development-integration -/var/lib/jarvis-autonomy -/var/lib/jarvis-autonomy-broker -/var/lib/jarvis-autonomy-guardian -/run/jarvis-autonomy-broker -/run/jarvis-autonomy-status -/run/docker.sock",
    }
    # Unique transient names avoid reuse while systemd is still collecting the
    # previous helper. The manager's deadline also survives a killed launcher.
    unit = "jarvis-staging-image-" + uuid.uuid4().hex + ".service"
    try:
        command(
            [
                "systemd-run",
                "--quiet",
                "--wait",
                "--pipe",
                "--collect",
                "--unit=" + unit,
                *["--property=" + k + "=" + v for k, v in props.items()],
                "/usr/bin/qemu-img",
                *args,
            ],
            timeout=330,
            output=evidence,
        )
    finally:
        stop_unit(unit)


def run_vm(value, scenario, base, evidence):
    evidence.mkdir(mode=0o700)
    run_id = str(uuid.uuid4())
    collector = EvidenceStream(run_id=run_id, scenario=scenario, source=value["harness_source"])
    work = STATE / "run"
    error, exit_status, start_requested, owns_work, interrupted = None, -1, False, False, False
    phase = "preflight"
    try:
        host_preflight()
        protected_guardian()
        prepare_unit()  # Never replace or stop a previously active VM.
        require(not work.exists(), "previous_vm_run_retained_do_not_repeat")
        work.mkdir(parents=True, mode=0o700)
        owns_work = True
        # StateDirectory may already use an id-mapped nobody owner. Match its
        # host-side identity so a recycled DynamicUser cannot skip chown of a
        # newly root-owned mode-0700 child and then fail to traverse it.
        parent = STATE.stat()
        os.chown(work, parent.st_uid, parent.st_gid)
        save_new(
            evidence / "run.json",
            {"run_id": run_id, "scenario": scenario, "source": value["harness_source"]},
        )
        require(sha_file(base) == value["base_sha256"], "qualified_base_changed")
        phase = "image_preparation"
        image_tool(
            [
                "create",
                "-f",
                "qcow2",
                "-F",
                "qcow2",
                "-b",
                str(base),
                str(work / "guest.qcow2"),
                "64G",
            ],
            evidence / "create-image.log",
        )
        image_tool(
            ["info", "--output=json", "--backing-chain", str(work / "guest.qcow2")],
            evidence / "image-chain.json",
        )
        validate_chain(read_json(evidence / "image-chain.json"), work / "guest.qcow2", base)
        image_tool(
            ["check", "-f", "qcow2", str(work / "guest.qcow2")], evidence / "image-check.log"
        )
        phase = "seed_preparation"
        seed(value, run_id, scenario, work / "seed")
        command(
            [
                "genisoimage",
                "-quiet",
                "-output",
                str(work / "seed.iso"),
                "-volid",
                "cidata",
                "-joliet",
                "-rock",
                str(work / "seed"),
            ],
            output=evidence / "seed.log",
        )
        phase = "unit_preparation"
        unit = RUNTIME_UNIT
        require(not unit.is_symlink(), "unsafe_runtime_unit")
        unit.write_text(vm_unit(run_id))
        command(["systemctl", "daemon-reload"])
        # daemon-reload does not necessarily load a new unit. show loads it;
        # reset-failed is necessary only for an observed failed state.
        require(prepare_unit()["LoadState"] == "loaded", "runtime_unit_not_loaded")
        phase = "vm_start"
        start_requested = True
        # Type=exec makes this return after exec, not while a start job is queued.
        command(["systemctl", "start", UNIT])
        started = unit_state()
        invocation = started["InvocationID"]
        require(bool(invocation), "vm_invocation_missing")
        save_new(evidence / "started-unit.json", started)
        deadline = time.monotonic() + 2400
        phase = "serial_collection"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as conn:
            while True:
                try:
                    conn.connect(str(RUNTIME / "report.sock"))
                    break
                except (FileNotFoundError, ConnectionRefusedError):
                    require(time.monotonic() < deadline, "vm_start_deadline")
                    require(not terminal_unit(unit_state()), "vm_failed_before_collector")
                    time.sleep(0.2)
            conn.settimeout(1)
            with (evidence / "serial.raw").open("xb") as raw:
                while time.monotonic() < deadline:
                    try:
                        chunk = conn.recv(65536)
                    except socket.timeout:
                        require(not terminal_unit(unit_state()), "vm_ended_without_serial_eof")
                        continue
                    if not chunk:
                        break
                    raw.write(chunk)
                    raw.flush()
                    collector.feed(chunk)
                else:
                    raise TimeoutError("vm_runtime_deadline")
        phase = "exit_verification"
        while time.monotonic() < deadline:
            state = unit_state()
            if terminal_unit(state):
                break
            time.sleep(0.2)
        require(terminal_unit(state), "vm_exit_deadline")
        save_new(evidence / "terminal-unit.json", state)
        exit_status = 0 if successful_exit(state, invocation) else -1
    except BaseException as exc:
        interrupted = isinstance(exc, (KeyboardInterrupt, SystemExit))
        error = traceback.format_exc()[-16000:]
    finally:
        if start_requested:
            try:
                stop_unit()
            except BaseException:
                error = (error or "") + traceback.format_exc()[-4000:]
        diagnostics = collect_diagnostics(evidence)
        if diagnostics:
            error = (error or "") + "\n" + json.dumps(diagnostics)
    result = collector.result(exit_status)
    result.update(
        run_id=run_id,
        scenario=scenario,
        phase=phase,
        error=error,
        source=value["harness_source"],
        owns_work=owns_work,
        interrupted=interrupted,
    )
    if error:
        result["status"] = "BLOCKED"
    if scenario == "image_preparation":
        events = collector.events
        prepared = (
            not error
            and exit_status == 0
            and not collector.buffer
            and len(events) == 1
            and events[0].get("event") == "prepared"
            and events[0].get("kernel") == "7.0.0-43-generic"
            and events[0].get("authority_initialized") is False
        )
        result["status"] = "PREPARED" if prepared else "BLOCKED"
    save_new(evidence / "report.json", result)
    return result


def collect_diagnostics(evidence):
    failures = []
    for name, args in (
        ("host-unit.log", ["journalctl", "-u", UNIT, "--no-pager", "-n", "1000"]),
        ("host-properties.log", ["systemctl", "show", UNIT]),
    ):
        try:
            command(args, output=evidence / name)
        except Exception:
            failures.append({"file": name, "error": traceback.format_exc()[-4000:]})
    # Return every failure; a secondary logger failure cannot discard collected
    # serial evidence or prevent the scenario report from being saved.
    return failures


def collected_results(result):
    while "previous_result" in result:
        result = result["previous_result"]
    return result.get("results", [])


def expose_reports(transaction):
    # Only host-created report directories/files. Never recurse into retained
    # guest disks, keys, original transactions or predecessor work directories.
    for directory in (
        transaction,
        transaction / "base",
        *(transaction / name for name in SCENARIOS),
    ):
        if not directory.exists():
            continue
        require(not directory.is_symlink(), "unsafe_report_directory")
        os.chown(directory, 0, 1000)
        directory.chmod(0o750)
        for path in directory.iterdir():
            if path.is_file() and path.suffix in (".json", ".html", ".log", ".raw"):
                require(not path.is_symlink() and path.stat().st_nlink == 1, "unsafe_report_file")
                os.chown(path, 0, 1000)
                path.chmod(0o640)


def validate_chain(chain, overlay, base):
    require(isinstance(chain, list) and len(chain) == 2, "image_chain_length")
    for item, path in zip(chain, (overlay, base), strict=True):
        require(
            item.get("filename") == str(path)
            and item.get("format") == "qcow2"
            and not item.get("encrypted")
            and not item.get("snapshots")
            and not item.get("data-file")
            and not item.get("format-specific", {}).get("data", {}).get("data-file"),
            "image_chain_unapproved_format_or_path",
        )
    require(
        chain[0].get("full-backing-filename") == str(base)
        and chain[0].get("backing-filename-format") == "qcow2"
        and chain[0].get("virtual-size") == 64 * 1024**3
        and not chain[1].get("backing-filename"),
        "image_backing_chain_mismatch",
    )


def retain_disk(evidence):
    # No deletion or reuse of a failed realm, no resetting journals or budgets.
    source = STATE / "run"
    require(source.exists(), "missing_run_to_retain")
    state = unit_state()
    require(
        state["ActiveState"] in ("inactive", "failed") and state["MainPID"] == "0",
        "cannot_archive_running_vm",
    )
    require(not (evidence / "guest-state").exists(), "disk_evidence_already_retained")
    shutil.move(str(source), str(evidence / "guest-state"))


def qualify(value, transaction):
    base = ROOT / "bundle" / IMAGE
    prepared = run_vm(
        {**value, "base_sha256": value["image_sha256"]},
        "image_preparation",
        base,
        transaction / "base",
    )
    try:
        require(prepared["status"] == "PREPARED", "base_guest_preparation_failed")
        image_tool(
            [
                "convert",
                "-O",
                "qcow2",
                str(STATE / "run/guest.qcow2"),
                str(STATE / (value["harness_source"] + "-prepared.qcow2")),
            ],
            transaction / "base/convert.log",
        )
        shutil.copyfile(
            STATE / (value["harness_source"] + "-prepared.qcow2"), ROOT / "qualified-base.qcow2"
        )
        (ROOT / "qualified-base.qcow2").chmod(0o444)
    finally:
        if prepared.get("owns_work") and (STATE / "run").exists():
            retain_disk(transaction / "base")
    base = ROOT / "qualified-base.qcow2"
    value = {**value, "base_sha256": sha_file(base)}
    save_new(
        transaction / "base-manifest.json",
        {
            "sha256": value["base_sha256"],
            "source": value["harness_source"],
            "authority_initialized": False,
            "base_report_sha256": sha_file(transaction / "base/report.json"),
        },
    )
    results = []
    for scenario in SCENARIOS:
        evidence = transaction / scenario
        try:
            result = run_vm(value, scenario, base, evidence)
        except Exception:
            result = {
                "scenario": scenario,
                "status": "BLOCKED",
                "error": traceback.format_exc()[-16000:],
            }
            if not evidence.exists():
                evidence.mkdir()
            if not (evidence / "report.json").exists():
                save_new(evidence / "report.json", result)
        finally:
            if result.get("owns_work") and (STATE / "run").exists():
                retain_disk(evidence)
        results.append(result)
        # A failed scenario does not prevent unrelated scenarios in fresh realms.
        save_new(transaction / ("progress-" + str(len(results)) + ".json"), {"results": results})
        require(not result.get("interrupted"), "qualification_interrupted")
    passed = len(results) == 21 and all(r["status"] == "PASS" for r in results)
    return {
        "status": "PASS" if passed else "BLOCKED",
        "source": value["harness_source"],
        "scenario_count": len(results),
        "results": results,
        "external_spend_microusd": 0,
        "production_authority": False,
        "production_deployment_approved": False,
    }


def inspect_packages(packages, previous):
    installed = {}
    if previous is not None:
        require(
            previous.get("version") == 1 and previous.get("mask") == "/dev/null",
            "invalid_staging_infrastructure_marker",
        )
    for package in packages:
        name = command(["dpkg-deb", "-f", package, "Package"]).strip()
        version = command(["dpkg-deb", "-f", package, "Version"]).strip()
        require(name not in installed, "duplicate_staging_package")
        found = subprocess.run(
            ["dpkg-query", "-W", "-f=${db:Status-Status}", name],
            capture_output=True,
            text=True,
            timeout=30,
            env=ENV,
        )
        require(found.returncode in (0, 1), "package_query_failed")
        if previous is not None:
            require(
                found.returncode == 0
                and found.stdout.strip() == "installed"
                and previous["packages"].get(name) == version
                and command(["dpkg-query", "-W", "-f=${Version}", name]).strip() == version,
                "existing_staging_package_changed:" + name,
            )
        else:
            require(found.stdout.strip() != "installed", "host_package_preexists:" + name)
        installed[name] = version
    if previous is not None:
        require(previous["packages"] == installed, "existing_staging_package_set_changed")
    return installed


def install(directory, approved_sha):
    require(
        os.geteuid() == 0
        and os.environ.get("SUDO_USER") == "aaron"
        and os.environ.get("SUDO_UID") == "1000",
        "local_owner_administrator_authentication_required",
    )
    value = validate_bundle(directory, approved_sha)
    before = host_preflight()
    require(
        before["production_units"]["jarvis-autonomy-guardian.service"] == "active",
        "production_guardian_not_active",
    )
    guardian_before = protected_guardian()
    require(
        ROOT.parent == ROOT_PARENT and ROOT.name == approved_sha, "versioned_asset_root_required"
    )
    require(
        not ROOT.exists(),
        "retained_transaction_requires_inspection_no_replay",
    )
    infrastructure = ROOT_PARENT / "infrastructure.json"
    from tools import supervised_development_staging_recovery as recovery

    if infrastructure.exists():
        recovery.trusted(infrastructure)
    previous = read_json(infrastructure) if infrastructure.exists() else None
    recovered = None
    if value.get("continuation"):
        require(previous is not None, "continuation_requires_installed_infrastructure")
        recovered = recovery.inspect(sys_module(), value)
    else:
        require(not (STATE / "run").exists(), "retained_transaction_requires_inspection_no_replay")
    # A new on-demand service cannot change KSM or other host tuning via the
    # qemu-system-common maintainer script. Manual masks survive helper unmask.
    mask = Path("/etc/systemd/system/qemu-kvm.service")
    require(
        (previous and mask.is_symlink() and os.readlink(mask) == "/dev/null")
        or (not previous and not os.path.lexists(mask)),
        "unexpected_qemu_tuning_mask",
    )
    require(
        command(["systemctl", "show", "qemu-kvm.service", "-p", "ActiveState", "--value"]).strip()
        == "inactive",
        "qemu_kvm_not_inactive",
    )
    require(not command(["dpkg", "--audit"]).strip(), "host_package_audit_failed")
    EVIDENCE.mkdir(mode=0o700, exist_ok=True)
    transaction = EVIDENCE / str(uuid.uuid4())
    transaction.mkdir(mode=0o700)
    save_new(
        transaction / "authorization.json",
        {
            "approved_manifest_sha256": approved_sha,
            "source": value["harness_source"],
            "host_before": before,
        },
    )
    ROOT.mkdir(mode=0o755, parents=True)
    result = {"status": "BLOCKED", "source": value["harness_source"], "results": []}
    try:
        copy_verified(directory, ROOT / "bundle", value)
        validate_bundle(ROOT / "bundle", approved_sha)
        # Root-owned immutable inputs can be read by the dedicated QEMU identity.
        (ROOT / "bundle").chmod(0o755)
        packages = sorted(str(p) for p in (ROOT / "bundle/host-debs").glob("*.deb"))
        installed = inspect_packages(packages, previous)
        if not previous:
            command(
                ["dpkg", "--dry-run", "--install", *packages],
                timeout=120,
                output=transaction / "host-package-dry-run.log",
            )
            mask.symlink_to("/dev/null")
            command(["systemctl", "daemon-reload"])
            save_new(
                transaction / "mask-installed.json", {"path": str(mask), "target": "/dev/null"}
            )
            command(
                ["dpkg", "--install", *packages],
                timeout=600,
                output=transaction / "host-package-install.log",
            )
            save_new(infrastructure, {"version": 1, "packages": installed, "mask": "/dev/null"})
        save_new(
            transaction / "verified-host-packages.json",
            {"reused": bool(previous), "packages": installed},
        )
        require(not command(["dpkg", "--audit"]).strip(), "installed_package_audit_failed")
        require(
            Path("/sys/kernel/mm/ksm/run").read_text().strip() == before["ksm_run"],
            "unexpected_host_ksm_change",
        )
        require(mask.is_symlink() and os.readlink(mask) == "/dev/null", "qemu_tuning_mask_changed")
        if recovered is not None:
            recovery.preserve(sys_module(), recovered, transaction)
        command(
            [
                "genisoimage",
                "-quiet",
                "-R",
                "-J",
                "-iso-level",
                "3",
                "-V",
                "JARVIS_INPUT",
                "-o",
                str(ROOT / "input.iso"),
                str(ROOT / "bundle/media"),
            ],
            timeout=180,
            output=transaction / "input-media.log",
        )
        (ROOT / "input.iso").chmod(0o444)
        save_new(
            transaction / "installed-assets.json",
            {"input_iso_sha256": sha_file(ROOT / "input.iso"), "production_changes": []},
        )
        result = qualify(value, transaction)
    except BaseException:
        result = {
            "status": "BLOCKED",
            "error": traceback.format_exc()[-16000:],
            "source": value["harness_source"],
        }
    finally:
        try:
            vm = unit_state()
            require(
                vm["ActiveState"] in ("inactive", "failed") and vm["MainPID"] == "0",
                "staging_vm_not_quiescent_at_exit",
            )
            after = host_preflight()
            save_new(transaction / "host-after.json", after)
            state = protected_guardian()
            require(
                state == guardian_before
                and after["ksm_run"] == before["ksm_run"]
                and after["production_units"] == before["production_units"],
                "host_observation_changed",
            )
        except BaseException:
            result = {
                "status": "BLOCKED",
                "reason": "host_final_observation_failed",
                "error": traceback.format_exc()[-16000:],
                "previous_result": result,
            }
        from tools.supervised_development_staging_report import render, summary

        completed = collected_results(result)
        if (transaction / "base/report.json").exists():
            try:
                result["base_preparation"] = read_json(
                    transaction / "base/report.json", 32 * 1024**2
                )
            except Exception:
                result["status"] = "BLOCKED"
                result["base_report_error"] = traceback.format_exc()[-4000:]
        view = summary(completed)
        result["coverage"] = view
        save_new(transaction / "report.json", result)
        with (transaction / "report.html").open("x") as f:
            f.write(
                render(
                    completed,
                    overall_status=result["status"],
                    overall_error=result.get("error", ""),
                )
            )
        # Complete diagnostics are owner-readable without another administrator
        # collector. Guest disks and their disposable test keys remain private.
        os.chown(EVIDENCE, 0, 1000)
        EVIDENCE.chmod(0o750)
        expose_reports(transaction)
    return {"status": result["status"], "report": str(transaction / "report.json")}


def sys_module():
    import sys

    return sys.modules[__name__]


def main():
    global ROOT
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--approved-manifest-sha256", required=True)
    p.add_argument("--install-and-qualify", action="store_true")
    args = p.parse_args()
    require(
        re.fullmatch("[a-f0-9]{64}", args.approved_manifest_sha256) is not None,
        "manifest_digest_required",
    )
    ROOT = ROOT_PARENT / args.approved_manifest_sha256
    if args.install_and_qualify:

        def interrupted(signum, frame):
            raise SystemExit("staging_launcher_terminated:" + str(signum))

        signal.signal(signal.SIGTERM, interrupted)
        # One lock for infrastructure only; never acquire production task locks.
        require(os.geteuid() == 0, "administrator_required")
        fd = os.open(
            "/run/jarvis-staging-install.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        )
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = install(args.bundle, args.approved_manifest_sha256)
    else:
        value = validate_bundle(args.bundle, args.approved_manifest_sha256)
        result = {
            "status": "PREPARED_NOT_INSTALLED",
            "host": host_preflight(),
            "source": value["harness_source"],
            "qualification": "NOT_RUN",
        }
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
