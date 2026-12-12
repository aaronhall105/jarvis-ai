"""Offline fresh-VM bootstrap. Standard library only until all media is verified.

Installed by the approved NoCloud seed ONLY inside the disposable guest. This
file cannot bootstrap the physical host: DMI UUID, VM type and media hash gates
precede every mutation. Package failure retains logs and powers off the guest.
"""

from __future__ import annotations

import base64
import fcntl
import math
import hashlib
import shutil
import uuid
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import termios
import time
import traceback

INPUT = Path("/mnt/jarvis-input")
RUN = Path("/etc/jarvis-staging/run.json")
LOG = Path("/var/log/jarvis-staging-bootstrap.log")
UNIT = "jarvis-staging-qualification.service"


def write_serial(raw, device="/dev/ttyS1"):
    with open(device, "wb", buffering=0) as stream:
        attributes = termios.tcgetattr(stream.fileno())
        attributes[1] &= ~termios.OPOST
        termios.tcsetattr(stream.fileno(), termios.TCSANOW, attributes)
        while raw:
            written = stream.write(raw)
            if not written:
                raise OSError("serial_write_incomplete")
            raw = raw[written:]


def checked(args, timeout=120, *, allowed=(0,)):
    # Keep both byte streams even for a timeout, non-UTF8 output or partial write.
    global LAST_COMMAND
    directory = LOG.parent / ("jarvis-command-" + uuid.uuid4().hex)
    directory.mkdir(mode=0o700)
    LAST_COMMAND = directory
    with (
        LOG.open("ab") as log,
        (directory / "stdout").open("xb") as out,
        (directory / "stderr").open("xb") as err,
    ):
        log.write((json.dumps([str(directory), args]) + "\n").encode())
        log.flush()
        os.fsync(log.fileno())
        try:
            result = subprocess.run(
                args,
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                timeout=timeout,
                env={
                    "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                    "LANG": "C.UTF-8",
                    "HOME": "/root",
                    "DEBIAN_FRONTEND": "noninteractive",
                    "NEEDRESTART_MODE": "l",
                },
            )
        finally:
            for stream in (out, err):
                stream.flush()
                os.fsync(stream.fileno())
        log.write(f"exit {result.returncode}\n".encode())
        log.flush()
        os.fsync(log.fileno())
        if result.returncode not in allowed:
            result.check_returncode()
            raise RuntimeError("unexpected_command_success")
    return result


def output(args, *, binary=False):
    checked(args)
    data = (LAST_COMMAND / "stdout").read_bytes()
    return data if binary else data.decode()


def command_evidence(directory):
    if directory is None:
        return {}
    records = {"directory": str(directory)}
    for name in ("stdout", "stderr"):
        path = directory / name
        if path.is_file():
            size = path.stat().st_size
            with path.open("rb") as f:
                f.seek(max(0, size - 8192))
                tail = f.read()
            records[name] = {
                "bytes": size,
                "sha256": digest(path),
                "tail": tail.decode(errors="replace"),
            }
            if size <= 128 * 1024:
                records[name]["base64"] = base64.b64encode(path.read_bytes()).decode()
    return records


LAST_COMMAND = None


def digest(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def gate():
    if os.geteuid() != 0 or RUN.is_symlink() or RUN.stat().st_uid or RUN.stat().st_mode & 0o022:
        raise RuntimeError("fresh_guest_manifest_required")
    value = json.loads(RUN.read_bytes())
    vm = subprocess.check_output(["/usr/bin/systemd-detect-virt", "--vm"], text=True).strip()
    if (
        vm not in ("qemu", "kvm")
        or Path("/sys/class/dmi/id/sys_vendor").read_text().strip() != "QEMU"
        or Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower() != value["run_id"]
        or value["purpose"] != "jarvis-isolated-staging"
        or value["production_authority"] is not False
    ):
        raise RuntimeError("guest_identity_gate")
    return value


def media(value):
    INPUT.mkdir(exist_ok=True)
    if not os.path.ismount(INPUT):
        checked(
            [
                "/usr/bin/mount",
                "-o",
                "ro,nodev,nosuid,noexec",
                "/dev/disk/by-label/JARVIS_INPUT",
                str(INPUT),
            ]
        )
    manifest = INPUT / "media.json"
    if digest(manifest) != value["media_sha256"]:
        raise RuntimeError("media_manifest_changed")
    files = json.loads(manifest.read_bytes())["files"]
    actual = {
        p.relative_to(INPUT).as_posix() for p in INPUT.rglob("*") if p.is_file() and p != manifest
    }
    if actual != set(files):
        raise RuntimeError("media_inventory_changed")
    for name, expected in files.items():
        p = INPUT / name
        if (
            p.is_symlink()
            or ".." in Path(name).parts
            or Path(name).is_absolute()
            or digest(p) != expected
        ):
            raise RuntimeError("media_file_changed:" + name)
    return files


def reconstruction_probe(value, *, after_reboot):
    """Inside the authenticated base guest only. Never start a nested VM."""
    if value != gate() or value["scenario"] != "image_preparation":
        raise RuntimeError("base_guest_required")
    # Both callers have already authenticated every source file on the ISO.
    sys.path.insert(0, str(INPUT / "source"))
    try:
        from tools import supervised_development_staging_host as host
    finally:
        sys.path.pop(0)
    if not re.fullmatch("[0-9a-f]{64}", value["manifest_digest"]):
        raise RuntimeError("invalid_guest_manifest_digest")
    host.ROOT = host.ROOT_PARENT / value["manifest_digest"]
    proof = Path("/var/lib/jarvis-reconstruction-probe")
    if after_reboot and not (proof / "runtime-unit.json").is_file():
        raise RuntimeError("missing_first_boot_descriptor")
    boot = Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    if not after_reboot:
        proof.mkdir(mode=0o700)
        host.save_new(proof / "first-boot.json", {"boot": boot})
    first = host.read_json(proof / "first-boot.json")["boot"]
    if after_reboot and (not first or not boot or first == boot):
        raise RuntimeError("guest_reboot_unproven")
    if (
        host.RUNTIME_UNIT.exists()
        or host.RUNTIME_UNIT.is_symlink()
        or host.unit_state()["LoadState"] != "not-found"
    ):
        raise RuntimeError("expected_volatile_unit_absent")
    descriptor = host.reconstruct_unit(value["run_id"], proof, value["harness_source"])
    state = host.unit_state()
    if state["ActiveState"] != "inactive" or state["InvocationID"] or state["MainPID"] != "0":
        raise RuntimeError("guest_probe_unexpected_execution")
    if after_reboot:
        host.retire_unit(descriptor)
    return {"first_boot": first, "second_boot": boot, "unit_sha256": descriptor["sha256"]}


def package_state(text):
    state = {}
    for section in text.strip().split("\n\n"):
        fields = dict(
            line.split(": ", 1)
            for line in section.splitlines()
            if not line.startswith((" ", "\t")) and ": " in line
        )
        name = fields["Package"]
        if fields["Status"] != "install ok installed" or name in state:
            raise RuntimeError("unexpected_guest_package_state:" + name)
        state[name] = fields["Version"]
    return state


APT_ROOT = Path("/var/cache/jarvis-staging-apt")


def cache_inputs(packages, archives, root):
    """Build a fresh private APT cache from authenticated media, never reuse it."""
    if not root.is_absolute() or not packages or len(packages) != len(archives):
        raise RuntimeError("invalid_guest_cache_inputs")
    root.mkdir(mode=0o700)
    (root / "sources.list").touch(mode=0o600, exist_ok=False)
    (root / "sources.list.d").mkdir()
    cache = root / "archives"
    cache.mkdir()
    (cache / "partial").mkdir()
    for path in map(Path, packages):
        if (
            not path.is_absolute()
            or path.is_symlink()
            or not path.is_file()
            or path.name not in archives
            or path.suffix != ".deb"
        ):
            raise RuntimeError("unexpected_guest_archive")
        target = cache / path.name
        with path.open("rb") as src, target.open("xb") as dst:
            shutil.copyfileobj(src, dst)
            dst.flush()
            os.fsync(dst.fileno())
    verify_cache(archives, root)


def verify_cache(archives, root):
    cache = root / "archives"
    sources = root / "sources.list"
    parts = root / "sources.list.d"
    if (
        any(p.is_symlink() for p in (root, cache, cache / "partial", sources, parts))
        or not sources.is_file()
        or sources.stat().st_size
        or any(parts.iterdir())
        or any((cache / "partial").iterdir())
        or {p.name for p in cache.iterdir()} != set(archives) | {"partial"}
    ):
        raise RuntimeError("guest_cache_inventory_changed")
    for name, expected in archives.items():
        path = cache / name
        if (
            path.is_symlink()
            or not path.is_file()
            or path.stat().st_nlink != 1
            or digest(path) != expected
        ):
            raise RuntimeError("guest_archive_changed:" + name)


def apt_command(packages, *, simulate, status=None):
    args = [
        "/usr/bin/apt-get",
        "--yes",
        "--no-download",
        "--no-remove",
        "--allow-downgrades",
        "--no-install-recommends",
        "-o",
        f"Dir::Etc::sourcelist={APT_ROOT}/sources.list",
        "-o",
        f"Dir::Etc::sourceparts={APT_ROOT}/sources.list.d",
        "-o",
        f"Dir::Cache::archives={APT_ROOT}/archives/",
        # Keep the dpkg argument vector explicit and independently checkable.
        "-o",
        "dpkg::install::recursive::minimum=10000",
        "-o",
        "Dir::Cache::pkgcache=",
        "-o",
        "Dir::Cache::srcpkgcache=",
        "-o",
        "DPkg::Lock::Timeout=0",
        "-o",
        "Acquire::Retries=0",
        "-o",
        "Dpkg::Options::=--force-confold",
    ]
    if simulate:
        args.append("--simulate")
    if status is not None:
        if not simulate:
            raise RuntimeError("simulation_status_only")
        args.extend(["-o", "Dir::State::status=" + str(status)])
    return [*args, "install", *map(str, packages)]


def changes(before, pins):
    return {name: version for name, version in pins.items() if before.get(name) != version}


def verify_plan(text, expected):
    seen = {}
    configured = {}
    for line in text.splitlines():
        if line.startswith(("Remv ", "Purg ")):
            raise RuntimeError("unexpected_guest_package_removal")
        if line.startswith(("Inst ", "Conf ")):
            match = re.match(r"(Inst|Conf) ([^ ]+)(?: \[[^\]]+\])? \(([^ )]+)[ )]", line)
            if not match:
                raise RuntimeError("invalid_package_plan:" + line)
            op, name, version = match.groups()
            name = name.removesuffix(":amd64")
            bucket = seen if op == "Inst" else configured
            if name in bucket or expected.get(name) != version:
                raise RuntimeError("unexpected_package_action:" + line)
            bucket[name] = version
    if seen != expected or configured != expected:
        raise RuntimeError("incomplete_guest_package_plan")


def require_idle_locks(paths):
    # Probe only. APT/dpkg still acquire their native locks for the real operation.
    for path in paths:
        try:
            fd = os.open(path, os.O_RDWR | os.O_NOFOLLOW | os.O_CLOEXEC)
        except FileNotFoundError:
            continue
        try:
            fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise RuntimeError("guest_package_manager_busy:" + str(path)) from exc
        finally:
            os.close(fd)


def stop_guest_timers():
    gate()
    # Do not stop any running package job. Periodic APT is disabled from init.
    checked(["/usr/bin/systemctl", "stop", "apt-daily.timer", "apt-daily-upgrade.timer"])


def cloud_quiescence():
    # Ubuntu 26.04 runs cloud-init --all-stages in a separate notify service.
    # The cloud-final shim can finish while that process still has APT open.
    deadline = time.monotonic() + 60
    while True:
        info = output(
            [
                "/usr/bin/systemctl",
                "show",
                "cloud-init-main.service",
                "-p",
                "LoadState",
                "-p",
                "ActiveState",
                "-p",
                "MainPID",
                "-p",
                "Result",
            ]
        )
        state = dict(line.split("=", 1) for line in info.splitlines())
        if state == {
            "LoadState": "loaded",
            "ActiveState": "inactive",
            "MainPID": "0",
            "Result": "success",
        }:
            return
        if (
            state.get("LoadState") != "loaded"
            or state.get("Result") != "success"
            or state.get("ActiveState") not in ("active", "deactivating")
            or time.monotonic() >= deadline
        ):
            raise RuntimeError("cloud_init_main_not_quiescent:" + info)
        time.sleep(1)


def unique_status(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise RuntimeError("duplicate_cloud_status_field")
    return result


def validate_cloud_status(raw):
    cloud = json.loads(raw, object_pairs_hook=unique_status)
    if (
        not isinstance(cloud, dict)
        or cloud.get("datasource") != "nocloud"
        or cloud.get("boot_status_code") != "enabled-by-generator"
        or cloud.get("status") != "done"
        or cloud.get("extended_status") != "done"
        or cloud.get("stage", "missing") is not None
        or cloud.get("errors") != []
        or cloud.get("recoverable_errors") != {}
    ):
        raise RuntimeError("cloud_init_not_ready")
    previous = 0
    for stage in ("init-local", "init", "modules-config", "modules-final"):
        entry = cloud.get(stage)
        if (
            not isinstance(entry, dict)
            or entry.get("errors") != []
            or entry.get("recoverable_errors") != {}
            or not all(
                type(entry.get(k)) in (int, float) and math.isfinite(entry[k])
                for k in ("start", "finished")
            )
            or not previous <= entry["start"] <= entry["finished"]
        ):
            raise RuntimeError("cloud_init_stage_incomplete:" + stage)
        previous = entry["finished"]


def offline_guest():
    if sorted(p.name for p in Path("/sys/class/net").iterdir()) != ["lo"]:
        raise RuntimeError("unexpected_guest_network_device")
    if (
        output(["/usr/bin/apt-config", "shell", "Periodic", "APT::Periodic::Enable"]).strip()
        != "Periodic='0'"
    ):
        raise RuntimeError("periodic_apt_not_disabled")


def ready():
    # Never wait for cloud-init inside its own runcmd. This unit runs after final.
    if (
        output(
            ["/usr/bin/systemctl", "show", "cloud-final.service", "-p", "ActiveState", "--value"]
        ).strip()
        != "active"
    ):
        raise RuntimeError("cloud_final_incomplete")
    # output() retains both streams and rejects every nonzero status, including
    # degraded completion (2). No special case for a network timeout.
    validate_cloud_status(output(["/usr/bin/cloud-init", "status", "--wait", "--format", "json"]))
    cloud_quiescence()
    offline_guest()
    for unit in (
        "apt-daily.timer",
        "apt-daily-upgrade.timer",
        "apt-daily.service",
        "apt-daily-upgrade.service",
    ):
        if set(
            output(
                ["/usr/bin/systemctl", "show", unit, "-p", "LoadState", "-p", "ActiveState"]
            ).splitlines()
        ) != {"LoadState=loaded", "ActiveState=inactive"}:
            raise RuntimeError("guest_apt_unit_not_idle:" + unit)
    require_idle_locks(
        (
            "/var/lib/dpkg/lock-frontend",
            "/var/lib/dpkg/lock",
            "/var/cache/apt/archives/lock",
            "/var/lib/apt/lists/lock",
        )
    )
    audit = output(["/usr/bin/dpkg", "--audit"])
    if audit.strip():
        raise RuntimeError("guest_dpkg_audit_failed:" + audit)


def verify_packages(expected):
    state = package_state(Path("/var/lib/dpkg/status").read_text())
    for name, version in expected.items():
        actual = output(["/usr/bin/dpkg-query", "-W", "-f=${Version}", name])
        if state.get(name) != version or actual != version:
            raise RuntimeError("guest_package_mismatch:" + name)


def install_inputs(packages, plan):
    if gate()["scenario"] != "image_preparation":
        raise RuntimeError("base_guest_required")
    if not packages or len(packages) != len(plan["pins"]):
        raise RuntimeError("offline_package_set_mismatch")
    before = package_state(Path("/var/lib/dpkg/status").read_text())
    if before != plan["initial"] or changes(before, plan["pins"]) != plan["changes"]:
        raise RuntimeError("guest_image_package_state_changed")
    for tool in plan["required_tools"]:
        if not os.access(tool, os.X_OK) or not Path(tool).is_file():
            raise RuntimeError("guest_maintainer_tool_missing:" + tool)
    if not os.path.ismount("/boot") or not os.path.ismount("/boot/efi"):
        raise RuntimeError("guest_boot_mounts_incomplete")
    if shutil.disk_usage("/boot").free < 256 * 1024**2 or shutil.disk_usage("/").free < 4 * 1024**3:
        raise RuntimeError("guest_install_space_insufficient")
    # --no-download cannot resolve local files without absolute cache entries.
    cache_inputs(packages, plan["archives"], APT_ROOT)
    verify_plan(output(apt_command(packages, simulate=True)), plan["changes"])
    verify_cache(plan["archives"], APT_ROOT)
    checked(apt_command(packages, simulate=False), timeout=900)
    ready()
    if package_state(Path("/var/lib/dpkg/status").read_text()) != {**before, **plan["pins"]}:
        raise RuntimeError("unexpected_post_install_package_state")
    verify_packages(plan["pins"])
    for p in ("/boot/vmlinuz-7.0.0-48-generic", "/boot/initrd.img-7.0.0-48-generic"):
        if not Path(p).stat().st_size:
            raise RuntimeError("guest_kernel_artifact_missing:" + p)


def prepare():
    value = gate()
    if value["scenario"] != "image_preparation":
        raise RuntimeError("base_guest_required")
    media(value)
    marker = Path("/var/lib/jarvis-staging-packages-complete.json")
    if marker.exists():
        raise RuntimeError("package_stage_already_completed_no_replay")
    stop_guest_timers()
    ready()
    plan = json.loads((INPUT / "guest-plan.json").read_bytes())
    if plan["pins"] != json.loads((INPUT / "guest-pins.json").read_bytes()):
        raise RuntimeError("guest_pins_changed")
    # Even an interrupted package command consumes this particular guest.
    intent = marker.with_name("jarvis-staging-package-intent.json")
    with intent.open("x") as stream:
        json.dump(value, stream)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(intent.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)
    packages = sorted(str(p) for p in (INPUT / "guest-debs").glob("*.deb"))
    install_inputs(packages, plan)
    reconstruction_probe(value, after_reboot=False)
    # The official image assigns 995 to messagebus. Reserve the exact production
    # worker UID by moving only that fresh-image account to unused UID 990.
    # This does not run on the host and never changes an existing Jarvis realm.
    account = pwd.getpwnam("messagebus")
    if account.pw_uid != 995:
        raise RuntimeError("unexpected_fresh_image_messagebus_identity")
    try:
        pwd.getpwuid(990)
    except KeyError:
        pass
    else:
        raise RuntimeError("fresh_guest_uid_990_conflict")
    checked(["/usr/bin/systemctl", "stop", "dbus.service", "dbus.socket"])
    alive = checked(["/usr/bin/pgrep", "-u", "995"], allowed=(0, 1))
    if alive.returncode != 1:
        raise RuntimeError("fresh_messagebus_not_quiescent")
    owned = output(["/usr/bin/find", "/", "-xdev", "-uid", "995", "-print0"], binary=True)
    checked(["/usr/sbin/usermod", "--uid", "990", "messagebus"])
    for raw in owned.split(b"\0"):
        if raw:
            os.chown(os.fsdecode(raw), 990, -1, follow_symlinks=False)
    # Select the matching kernel once it has been unpacked; don't change the host
    # kernel, production sysctls, global AppArmor policy or resource limits.
    grub = Path("/etc/default/grub.d/99-jarvis-staging.cfg")
    with grub.open("x") as f:
        f.write(
            'GRUB_DEFAULT="Advanced options for Ubuntu>Ubuntu, with Linux 7.0.0-48-generic"\nGRUB_TIMEOUT=0\n'
        )
    checked(["/usr/sbin/update-grub"], timeout=120)
    config = Path("/boot/grub/grub.cfg").read_text()
    if "Ubuntu, with Linux 7.0.0-48-generic" not in config:
        raise RuntimeError("matching_kernel_boot_entry_missing")
    unit = Path("/etc/systemd/system") / UNIT
    with unit.open("x") as f:
        f.write(
            "[Unit]\nDescription=Offline Jarvis guest qualification\nAfter=local-fs.target cloud-final.service\n"
            "[Service]\nType=oneshot\nExecStart=/usr/bin/python3 -I -B /usr/local/libexec/jarvis-staging-bootstrap.py qualify\n"
            "MemoryMax=4G\nMemorySwapMax=0\nCPUQuota=400%\nTasksMax=512\nTimeoutStartSec=1200\n"
            "StandardOutput=journal\nStandardError=journal\n[Install]\nWantedBy=cloud-final.service\n"
        )
    marker.write_text(
        json.dumps(
            {
                "run_id": value["run_id"],
                "packages": len(packages),
                "messagebus_guest_uid": 990,
                "stage": "packages_complete",
            }
        )
    )
    checked(["/usr/bin/systemctl", "daemon-reload"])
    checked(["/usr/bin/systemctl", "enable", UNIT])
    checked(["/usr/bin/systemctl", "reboot"])


def qualify():
    value = gate()
    media(value)
    if os.uname().release != "7.0.0-48-generic":
        raise RuntimeError("guest_kernel_not_production_version")
    expected = json.loads((INPUT / "guest-pins.json").read_bytes())
    stop_guest_timers()
    ready()
    verify_packages(expected)
    if Path("/proc/swaps").read_text().count("\n") != 1:
        raise RuntimeError("guest_swap_enabled")
    parity = json.loads((INPUT / "host-parity.json").read_bytes())
    for name, expected_digest in parity["public_files"].items():
        if digest(Path(name)) != expected_digest:
            raise RuntimeError("guest_public_kernel_or_sandbox_input_mismatch:" + name)
    if (
        Path("/sys/module/apparmor/parameters/enabled").read_text().strip()
        != parity["apparmor_enabled"]
    ):
        raise RuntimeError("guest_apparmor_activation_mismatch")
    profiles = Path("/sys/kernel/security/apparmor/profiles").read_text().splitlines()
    if not {"bwrap (enforce)", "unpriv_bwrap (enforce)"}.issubset(profiles):
        raise RuntimeError("guest_bubblewrap_profiles_not_enforcing")
    for name in (
        "kernel.unprivileged_userns_clone",
        "kernel.apparmor_restrict_unprivileged_userns",
    ):
        if output(["/usr/sbin/sysctl", "-n", name]).strip() != "1":
            raise RuntimeError("guest_kernel_policy_mismatch:" + name)
    if value["scenario"] == "image_preparation":
        reconstruction = reconstruction_probe(value, after_reboot=True)
        # Freeze before creating owner keys, Guardian state or task journals.
        checked(["/usr/bin/systemctl", "disable", UNIT])
        raw = json.dumps(
            {
                "run_id": value["run_id"],
                "scenario": value["scenario"],
                "source": value["harness_source"],
                "sequence": 0,
                "event": "prepared",
                "reconstruction": reconstruction,
                "kernel": os.uname().release,
                "packages": expected,
                "authority_initialized": False,
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        write_serial(
            b"JARVIS_STAGING_V1 "
            + str(len(raw)).encode()
            + b" "
            + hashlib.sha256(raw).hexdigest().encode()
            + b" "
            + raw
            + b"\n"
        )
        checked(["/usr/bin/systemctl", "poweroff"])
        return 0
    sys.path.insert(0, str(INPUT / "source"))
    from tools.supervised_development_staging_guest import provision

    provision()
    # Dedicated driver service has the same four resource ceilings as the real
    # controller. This allows real mobile readiness to inspect its own cgroup.
    os.environ.update(
        {
            "OPENAI_API_KEY": "staging-offline-no-provider-credential",
            "JARVIS_SUPERVISED_PRICING_MODEL": "gpt-5.3-codex",
            "JARVIS_SUPERVISED_INPUT_USD_PER_MILLION": "1",
            "JARVIS_SUPERVISED_OUTPUT_USD_PER_MILLION": "1",
            "JARVIS_SUPERVISED_MAX_INPUT_TOKENS": "32768",
            "JARVIS_SUPERVISED_MAX_OUTPUT_TOKENS": "4000",
        }
    )
    # Import the installed standalone scope implementation, not its repository shim.
    for name in list(sys.modules):
        if name == "tools" or name.startswith("tools."):
            del sys.modules[name]
    sys.path[0] = "/usr/local/libexec/jarvis-autonomy-broker"
    from tools.supervised_development_staging_scenarios import Driver

    code = Driver().execute()
    checked(["/usr/bin/systemctl", "disable", UNIT])
    checked(["/usr/bin/systemctl", "poweroff"])
    return code


def failure(exc):
    value = gate()
    record = {
        "run_id": value["run_id"],
        "scenario": value["scenario"],
        "source": value["harness_source"],
        "sequence": 0,
        "event": "bootstrap_failure",
        "status": "BLOCKED",
        "error": repr(exc)[:16000],
        "traceback": traceback.format_exc()[-16000:],
        "command_exit_status": getattr(exc, "returncode", None),
        "operation": sys.argv[1:],
    }
    try:
        try:
            record["command_logs"] = command_evidence(LAST_COMMAND)
        except Exception as error:
            record["log_collection_error"] = repr(error)
        raw = json.dumps(record, sort_keys=True, separators=(",", ":")).encode()
        write_serial(
            b"JARVIS_STAGING_V1 "
            + str(len(raw)).encode()
            + b" "
            + hashlib.sha256(raw).hexdigest().encode()
            + b" "
            + raw
            + b"\n"
        )
    finally:
        try:
            with LOG.open("ab") as f:
                f.write(record["traceback"].encode())
                f.flush()
                os.fsync(f.fileno())
        finally:
            subprocess.run(["/usr/bin/systemctl", "poweroff"], timeout=15, check=False)


def main():
    try:
        gate()
        if sys.argv[1:] == ["prepare"]:
            prepare()
            return 0
        if sys.argv[1:] == ["qualify"]:
            return qualify()
        raise RuntimeError("invalid_guest_bootstrap_operation")
    except Exception as exc:
        try:
            failure(exc)
        except Exception:
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
