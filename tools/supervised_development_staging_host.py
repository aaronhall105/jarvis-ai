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
import base64
import errno
import stat

from tools.supervised_development_staging import SCENARIOS
from tools.supervised_development_staging_io import (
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
            binary = subprocess.run(
                args,
                stdin=subprocess.DEVNULL,
                stdout=f,
                stderr=subprocess.STDOUT,
                timeout=timeout,
                env=ENV,
            )
        require(binary.returncode == 0, "command_failed:" + args[0] + ":" + str(binary.returncode))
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
    return _check_inventory(directory, expected, historical_gap=False)


def read_incomplete_history(expected):
    """Read only a pinned historical inventory. Never admit it for installation."""
    from tools.supervised_development_staging_recovery import missing_media_policy, trusted

    require(expected in missing_media_policy()["manifests"], "unknown_historical_manifest")
    installed = ROOT_PARENT / expected
    require(installed != ROOT, "active_history_forbidden")
    directory = installed / "bundle"
    trusted(directory)
    require(not os.path.lexists(directory / "input.iso"), "expected_absent_historical_iso")
    return _check_inventory(directory, expected, historical_gap=True)


def _check_inventory(directory, expected, *, historical_gap):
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
    required = dict(value["files"])
    if historical_gap:
        iso = required.pop("input.iso")
        require(
            iso["sha256"] == value["input_iso_sha256"] and iso["size"] > 0,
            "inconsistent_historical_iso_record",
        )
    require(actual == required, "installation_inputs_changed")
    require(
        sha_file(directory / "media/media.json") == value["media_sha256"], "media_manifest_changed"
    )
    require(sha_file(directory / IMAGE) == value["image_sha256"], "base_image_changed")
    from tools.supervised_development_staging_recovery import PREDECESSOR

    # Only this immutable historical manifest predates the packaged ISO. Its
    # separately retained ISO is checked against the original installation receipt.
    if not historical_gap and expected != PREDECESSOR["manifest_sha256"]:
        require(sha_file(directory / "input.iso") == value["input_iso_sha256"], "input_iso_changed")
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


def host_preflight(value=None, directory=None):
    if value is not None:
        require(
            os.uname().release == value["guest"]["kernel"],
            "host_kernel_changed_requires_new_qualification",
        )
        parity = read_json(directory / "media/host-parity.json")
        require(parity["kernel"] == value["guest"]["kernel"], "kernel_parity_manifest_mismatch")
        require(
            Path("/sys/module/apparmor/parameters/enabled").read_text().strip()
            == parity["apparmor_enabled"]
            == "Y",
            "host_apparmor_changed",
        )
        for name, expected in parity["namespace_restrictions"].items():
            require(
                Path(name).read_text().strip() == expected == "1",
                "namespace_restriction_changed:" + name,
            )
        for name, digest in parity["public_files"].items():
            require(sha_file(Path(name)) == digest, "host_public_input_changed:" + name)
        for name, expected in parity["directories"].items():
            path = Path(name)
            info = path.lstat()
            try:
                acl = base64.b64encode(
                    os.getxattr(path, "system.posix_acl_access", follow_symlinks=False)
                ).decode()
            except OSError as exc:
                if exc.errno != errno.ENODATA:
                    raise
                acl = None
            require(
                not path.is_symlink()
                and {
                    "uid": info.st_uid,
                    "gid": info.st_gid,
                    "mode": stat.S_IMODE(info.st_mode),
                    "acl": acl,
                }
                == expected,
                "host_directory_parity_changed:" + name,
            )
        for key, expected in parity["controller_properties"].items():
            actual = command(
                [
                    "systemctl",
                    "show",
                    "jarvis-autonomy-broker-development-controller.service",
                    "-p",
                    key,
                    "--value",
                ]
            ).strip()
            require(actual == expected, "production_restriction_changed:" + key)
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
    require((os.cpu_count() or 0) >= 4, "insufficient_cpus")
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
        user=1000 if os.geteuid() == 0 else None,
        group=1000 if os.geteuid() == 0 else None,
        extra_groups=[] if os.geteuid() == 0 else None,
    )
    require(
        research.returncode == 0 and research.stdout.strip() == "active",
        "production_research_not_active",
    )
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
    if spec is None or spec.loader is None:
        raise RuntimeError("guardian_loader_missing")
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
                        out.flush()
                        os.fsync(out.fileno())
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
        from tools.supervised_development_staging_journal import sync_directory

        for path in sorted(
            (p for p in destination.rglob("*") if p.is_dir()),
            key=lambda p: len(p.parts),
            reverse=True,
        ):
            sync_directory(path)
        sync_directory(destination)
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
        f"file={ROOT}/bundle/input.iso,format=raw,media=cdrom,readonly=on",
        "-drive",
        f"file={run}/seed.iso,format=raw,media=cdrom,readonly=on",
        "-serial",
        f"file:{run}/console.log",
        "-chardev",
        f"socket,id=report,path={RUNTIME}/report.sock,server=on,wait=on",
        "-serial",
        "chardev:report",
    ]


def vm_unit(run_id, *, seconds=2400):
    require(type(seconds) is int and 0 < seconds <= 2400, "invalid_vm_deadline")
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
        f"RuntimeMaxSec={seconds}\nTimeoutStopSec=30\nKillMode=control-group\nRestart=no\n"
    )


# Explicitly optional loopback lets Netplan generate its native wait-online
# condition. No network device is attached and no address is requested.
OFFLINE_NETWORK = """version: 2
ethernets:
  lo:
    optional: true
    dhcp4: false
    dhcp6: false
    link-local: []
"""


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
    run.update(run_id=run_id, scenario=scenario, manifest_digest=ROOT.name)
    if "diagnostics" in value:
        run.update(diagnostics=value["diagnostics"], runtime_seconds=value["runtime_seconds"])
    bootstrap = (
        ROOT / "bundle/media/source/tools/supervised_development_staging_bootstrap.py"
    ).read_text()
    config = seed_config(bootstrap, run, scenario)
    (target / "user-data").write_text("#cloud-config\n" + json.dumps(config))
    (target / "meta-data").write_text(
        json.dumps({"instance-id": run_id, "local-hostname": "jarvis-staging"})
    )
    (target / "network-config").write_text(OFFLINE_NETWORK)


def seed_config(bootstrap, run, scenario):
    config: dict = {
        "users": [],
        "disable_root": True,
        "ssh_pwauth": False,
        "ssh_deletekeys": True,
        "package_update": False,
        "package_upgrade": False,
        # Network configuration belongs in NoCloud network-config and the guest
        # cloud.cfg.d file. The user-data schema rejects a top-level network key.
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
            # Ubuntu cloud-init treats *any* bootcmd as network-dependent.
            # Disable periodic APT during init, before timers.target, including
            # on the base reboot when per-instance runcmd will not run again.
            {
                "path": "/etc/apt/apt.conf.d/99-jarvis-offline",
                "permissions": "0644",
                "owner": "root:root",
                "content": 'APT::Periodic::Enable "0";\n',
            },
        ],
        "runcmd": [
            ["/usr/bin/systemctl", "start", "--no-block", "jarvis-staging-qualification.service"]
        ],
    }
    if scenario == "image_preparation":
        unit = "jarvis-staging-prepare.service"
        config["write_files"].append(
            {
                "path": "/etc/systemd/system/" + unit,
                "permissions": "0644",
                "owner": "root:root",
                "content": (
                    "[Unit]\nDescription=Offline Jarvis guest preparation\nAfter=local-fs.target cloud-final.service\n"
                    "[Service]\nType=oneshot\nRestart=no\nTimeoutStartSec=1500\n"
                    "ExecStart=/usr/bin/python3 -I -B /usr/local/libexec/jarvis-staging-bootstrap.py prepare\n"
                ),
            }
        )
        config["runcmd"] = [
            ["/usr/bin/systemctl", "daemon-reload"],
            ["/usr/bin/systemctl", "start", "--no-block", unit],
        ]
    return config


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


def reconstruct_unit(run_id, evidence, source, known_digests=(), *, seconds=None):
    prepare_unit()
    raw = (vm_unit(run_id) if seconds is None else vm_unit(run_id, seconds=seconds)).encode()
    digest = hashlib.sha256(raw).hexdigest()
    descriptor = {"run_id": run_id, "source": source, "content": raw.decode(), "sha256": digest}
    if seconds is not None:
        descriptor["runtime_seconds"] = seconds
    marker = evidence / "runtime-unit.json"
    if marker.exists():
        require(read_json(marker) == descriptor, "runtime_descriptor_changed")
    else:
        save_new(marker, descriptor)
    if RUNTIME_UNIT.exists() or RUNTIME_UNIT.is_symlink():
        require(
            not RUNTIME_UNIT.is_symlink()
            and RUNTIME_UNIT.stat().st_uid == 0
            and not RUNTIME_UNIT.stat().st_mode & 0o022,
            "untrusted_runtime_unit",
        )
        require(sha_file(RUNTIME_UNIT) in {digest, *known_digests}, "unrecognized_runtime_unit")
    temporary = RUNTIME_UNIT.with_name(".jarvis-staging-" + uuid.uuid4().hex)
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
        f.flush()
        os.fsync(f.fileno())
        os.fchmod(f.fileno(), 0o644)
    os.replace(temporary, RUNTIME_UNIT)
    from tools.supervised_development_staging_journal import sync_directory

    sync_directory(RUNTIME_UNIT.parent)
    require(sha_file(RUNTIME_UNIT) == digest, "runtime_unit_publication_changed")
    command(["systemctl", "daemon-reload"])
    require(prepare_unit()["LoadState"] == "loaded", "runtime_unit_not_loaded")
    loaded = command(
        [
            "systemctl",
            "show",
            UNIT,
            "-p",
            "FragmentPath",
            "-p",
            "DropInPaths",
            "-p",
            "NeedDaemonReload",
        ]
    )
    require(
        sorted(loaded.splitlines())
        == sorted(["FragmentPath=" + str(RUNTIME_UNIT), "DropInPaths=", "NeedDaemonReload=no"]),
        "runtime_unit_overridden",
    )
    return descriptor


def retire_unit(descriptor):
    """Remove only this verified, quiescent runtime definition, never evidence."""
    prepare_unit()
    if not RUNTIME_UNIT.exists() and not RUNTIME_UNIT.is_symlink():
        return
    from tools.supervised_development_staging_recovery import trusted
    from tools.supervised_development_staging_journal import sync_directory

    trusted(RUNTIME_UNIT)
    require(
        sha_file(RUNTIME_UNIT) == descriptor["sha256"], "runtime_unit_retirement_identity_changed"
    )
    RUNTIME_UNIT.unlink()
    sync_directory(RUNTIME_UNIT.parent)
    command(["systemctl", "daemon-reload"])
    require(prepare_unit()["LoadState"] == "not-found", "runtime_unit_retirement_incomplete")


def run_vm(value, scenario, base, evidence, *, before_launch=None, known_units=()):
    evidence.mkdir(mode=0o700)
    run_id = str(uuid.uuid4())
    from tools.supervised_development_staging_diagnostics import stream

    collector = stream(value, run_id=run_id, scenario=scenario, source=value["harness_source"])
    work = STATE / "run"
    error, exit_status, start_requested, owns_work, interrupted = None, -1, False, False, False
    descriptor = None
    phase = "preflight"
    try:
        host_preflight(value, ROOT / "bundle")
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
            work / "staging-owner.json",
            {"source": value["harness_source"], "scenario": scenario, "evidence": str(evidence)},
        )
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
        seconds = None
        if "diagnostics" in value:
            from tools.supervised_development_staging_deadline import remaining

            seconds = remaining(value["phase_end"]) - 15
            require(seconds > 0, "insufficient_probe_time")
            value = {**value, "runtime_seconds": seconds}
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
        descriptor = reconstruct_unit(
            run_id,
            evidence,
            value["harness_source"],
            known_units,
            **({"seconds": seconds} if seconds is not None else {}),
        )
        phase = "vm_start"
        require(before_launch is not None, "durable_launch_authorization_required")
        from tools.supervised_development_staging_journal import sync_directory

        sync_directory(STATE)
        require(
            read_json(work / "staging-owner.json")
            == {"source": value["harness_source"], "scenario": scenario, "evidence": str(evidence)},
            "launch_owner_changed",
        )
        before_launch(descriptor)
        if seconds is not None:
            require(remaining(value["phase_end"]) >= seconds, "late_probe_start")
        start_requested = True
        # Type=exec makes this return after exec, not while a start job is queued.
        command(["systemctl", "start", UNIT])
        started = unit_state()
        invocation = started["InvocationID"]
        require(bool(invocation), "vm_invocation_missing")
        save_new(evidence / "started-unit.json", started)
        deadline = time.monotonic() + (seconds or 2400)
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
                os.fsync(raw.fileno())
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
        if descriptor is not None:
            try:
                retire_unit(descriptor)
            except BaseException:
                error = (error or "") + traceback.format_exc()[-4000:]
        diagnostics = collect_diagnostics(evidence)
        if diagnostics:
            error = (error or "") + "\n" + json.dumps(diagnostics)
    result = collector.result(exit_status)
    error = error or result.get("error")
    result.update(
        run_id=run_id,
        scenario=scenario,
        phase=phase,
        error=error,
        source=value["harness_source"],
        owns_work=owns_work,
        interrupted=interrupted,
    )
    if "diagnostics" in value:
        from tools.supervised_development_staging_diagnostics import CLASS

        result.update(
            evidence_class=CLASS,
            diagnostic_id=value["diagnostics"]["id"],
            production_authority=False,
            qualification="NOT_RUN",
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
            and events[0].get("kernel") == "7.0.0-48-generic"
            and events[0].get("authority_initialized") is False
        )
        result["status"] = "PREPARED" if prepared else "BLOCKED"
    propagate_status(result)
    save_new(evidence / "report.json", result)
    return result


def propagate_status(result):
    # A successful systemd/QEMU exit only proves clean transport shutdown.
    # Keep it separate from the success of preparation or qualification.
    result["vm_exit_status"] = result["exit_status"]
    failure = next((e for e in result["events"] if e.get("event") == "bootstrap_failure"), None)
    if failure is not None:
        result["status"] = "BLOCKED"
        code = failure.get("command_exit_status")
        result["bootstrap_exit_status"] = code
        label = "Guest bootstrap failed"
        if type(code) is int:
            label += f" (command exit {code})"
        details = failure.get("command_logs")
        if isinstance(details, dict):
            for key in ("stderr", "stdout"):
                stream = details.get(key)
                if isinstance(stream, dict) and stream.get("tail"):
                    label += "\n" + str(stream["tail"])[-3000:]
        result["error"] = "\n".join(
            filter(None, [result.get("error"), label, str(failure.get("error", ""))[:500]])
        )
    if result["status"] == "BLOCKED":
        result["exit_status"] = 1
        final: dict = next((e for e in result["events"] if e.get("event") == "final"), {})
        if final.get("error"):
            result["error"] = "\n".join(filter(None, [result.get("error"), str(final["error"])]))
        if not result.get("error"):
            result["error"] = "Guest did not meet the required checks"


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
    os.rename(source, evidence / "guest-state")
    from tools.supervised_development_staging_journal import sync_directory

    sync_directory(source.parent)
    sync_directory(evidence)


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
    from tools.supervised_development_staging_campaign import install as run_campaign

    return run_campaign(sys_module(), directory, approved_sha)


def sys_module():
    import sys

    return sys.modules[__name__]


def main():
    global ROOT
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--approved-manifest-sha256", required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--install-and-qualify", action="store_true")
    mode.add_argument("--diagnose", action="store_true")
    args = p.parse_args()
    require(
        re.fullmatch("[a-f0-9]{64}", args.approved_manifest_sha256) is not None,
        "manifest_digest_required",
    )
    ROOT = ROOT_PARENT / args.approved_manifest_sha256
    if args.install_and_qualify or args.diagnose:

        def interrupted(signum, frame):
            raise SystemExit("staging_launcher_terminated:" + str(signum))

        signal.signal(signal.SIGTERM, interrupted)
        # One lock for infrastructure only; never acquire production task locks.
        require(os.geteuid() == 0, "administrator_required")
        fd = os.open(
            "/run/jarvis-staging-install.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600
        )
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if args.diagnose:
            from tools.supervised_development_staging_deadline import authenticated_run

            result = authenticated_run(sys_module(), args.bundle, args.approved_manifest_sha256)
        else:
            result = install(args.bundle, args.approved_manifest_sha256)
    else:
        value = validate_bundle(args.bundle, args.approved_manifest_sha256)
        result = {
            "status": "INPUTS_VERIFIED_PRIVILEGED_RECOVERY_PENDING",
            "host": host_preflight(value, args.bundle),
            "source": value["harness_source"],
            "qualification": "NOT_RUN",
        }
    print(json.dumps(result, indent=2))
    if args.diagnose and result["status"] != "DIAGNOSTIC_COMPLETE":
        raise SystemExit(1)
    if args.install_and_qualify and result["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
