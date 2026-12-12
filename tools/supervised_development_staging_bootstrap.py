"""Offline fresh-VM bootstrap. Standard library only until all media is verified.

Installed by the approved NoCloud seed ONLY inside the disposable guest. This
file cannot bootstrap the physical host: DMI UUID, VM type and media hash gates
precede every mutation. Package failure retains logs and powers off the guest.
"""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys
import termios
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


def checked(args, timeout=120):
    with LOG.open("ab") as log:
        log.write((repr(args) + "\n").encode())
        log.flush()
        return subprocess.run(
            args,
            check=True,
            stdin=subprocess.DEVNULL,
            stdout=log,
            stderr=log,
            timeout=timeout,
            env={
                "PATH": "/usr/sbin:/usr/bin:/sbin:/bin",
                "LANG": "C.UTF-8",
                "HOME": "/root",
                "DEBIAN_FRONTEND": "noninteractive",
            },
        )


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


def prepare():
    value = gate()
    media(value)
    marker = Path("/var/lib/jarvis-staging-packages-complete.json")
    if marker.exists():
        raise RuntimeError("package_stage_already_completed_no_replay")
    # All packages are authenticated and included. No repositories, downloads,
    # package upgrades selected by current network state, or host mounts.
    packages = sorted(str(p) for p in (INPUT / "guest-debs").glob("*.deb"))
    if not packages:
        raise RuntimeError("offline_package_set_missing")
    checked(
        [
            "/usr/bin/apt-get",
            "--yes",
            "--no-download",
            "--allow-downgrades",
            "--no-install-recommends",
            "-o",
            "Dir::Etc::sourcelist=/dev/null",
            "-o",
            "Dir::Etc::sourceparts=-",
            "-o",
            "Dpkg::Options::=--force-confold",
            "install",
            *packages,
        ],
        timeout=900,
    )
    audit = subprocess.check_output(["/usr/bin/dpkg", "--audit"], text=True)
    if audit.strip():
        raise RuntimeError("guest_dpkg_audit_failed:" + audit)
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
    alive = subprocess.run(["/usr/bin/pgrep", "-u", "995"], capture_output=True)
    if alive.returncode != 1:
        raise RuntimeError("fresh_messagebus_not_quiescent")
    owned = subprocess.check_output(["/usr/bin/find", "/", "-xdev", "-uid", "995", "-print0"])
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
            "[Unit]\nDescription=Offline Jarvis guest qualification\nAfter=local-fs.target\n"
            "[Service]\nType=oneshot\nExecStart=/usr/bin/python3 -I -B /usr/local/libexec/jarvis-staging-bootstrap.py qualify\n"
            "MemoryMax=4G\nMemorySwapMax=0\nCPUQuota=400%\nTasksMax=512\nTimeoutStartSec=1200\n"
            "StandardOutput=journal\nStandardError=journal\n[Install]\nWantedBy=multi-user.target\n"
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
    for name, version in expected.items():
        actual = subprocess.check_output(
            ["/usr/bin/dpkg-query", "-W", "-f=${Version}", name], text=True
        )
        if actual != version:
            raise RuntimeError("guest_package_mismatch:" + name)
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
        if subprocess.check_output(["/usr/sbin/sysctl", "-n", name], text=True).strip() != "1":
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
    # Even provisioning/import errors emit evidence and preserve the disk. No
    # untrusted JSON gets interpreted by the host as a command or authority.
    try:
        value = gate()
        raw = json.dumps(
            {
                "run_id": value["run_id"],
                "scenario": value["scenario"],
                "source": value["harness_source"],
                "sequence": 0,
                "event": "bootstrap_failure",
                "status": "BLOCKED",
                "error": repr(exc),
                "traceback": traceback.format_exc()[-16000:],
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode()
        message = (
            b"JARVIS_STAGING_V1 "
            + str(len(raw)).encode()
            + b" "
            + hashlib.sha256(raw).hexdigest().encode()
            + b" "
            + raw
            + b"\n"
        )
        write_serial(message)
        with LOG.open("ab") as f:
            f.write(traceback.format_exc().encode())
        subprocess.run(["/usr/bin/systemctl", "poweroff"], timeout=15, check=False)
    except Exception:
        # The host has its own bounded timeout/console/disk evidence collector.
        pass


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
        failure(exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
