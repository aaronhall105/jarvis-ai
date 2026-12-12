"""Trace the signed image's APT archive handoff without a guest or installer."""

import json
from pathlib import Path
import subprocess

from tools.supervised_development_staging_bootstrap import (
    APT_ROOT,
    apt_command,
    cache_inputs,
    verify_cache,
    verify_plan,
)
from tools.supervised_development_staging_io import sha_file, save_new


def image_file(partition, name):
    raw = subprocess.check_output(
        ["debugfs", "-R", "cat " + name, str(partition)], stderr=subprocess.PIPE, timeout=30
    )
    if not raw:
        raise RuntimeError("missing_pinned_guest_file:" + name)
    return raw


def verify_handoff(trace, expected):
    # Simulation alone never performs this conversion from archive to pathname.
    seen = []
    pending = False
    for line in trace.splitlines():
        fields = line.split()
        if not fields:
            continue
        if (
            pending
            or fields[0] != "/usr/bin/dpkg"
            or "--recursive" in fields
            or "--remove" in fields
            or "--purge" in fields
        ):
            raise RuntimeError("unexpected_apt_trace:" + line[:200])
        if "--unpack" in fields:
            paths = [
                item
                for item in fields[fields.index("--unpack") + 1 :]
                if item != "--auto-deconfigure"
            ]
            if not paths or not all(item.endswith(".deb") for item in paths):
                raise RuntimeError("empty_dpkg_handoff")
            seen.extend(paths)
        elif "--configure" in fields:
            pending = fields[-2:] == ["--configure", "--pending"]
        else:
            raise RuntimeError("unexpected_dpkg_operation")
    wanted = sorted(str(APT_ROOT / "archives" / name) for name in expected)
    if not pending or not wanted or sorted(seen) != wanted:
        raise RuntimeError("guest_dpkg_archive_handoff_changed")
    return sorted(seen)


def trace_closure(partition, status, packages, pins, expected, evidence, temp):
    """No network, package installer, maintainer scripts, guest hooks or host APT state."""
    binaries = {
        "apt-get": "/usr/bin/apt-get",
        "libapt-pkg.so.7.0": "/usr/lib/x86_64-linux-gnu/libapt-pkg.so.7.0.0",
        "libapt-private.so.0.0": "/usr/lib/x86_64-linux-gnu/libapt-private.so.0.0.0",
    }
    cmd = [
        "/usr/bin/bwrap",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--clearenv",
        "--setenv",
        "LANG",
        "C.UTF-8",
        "--setenv",
        "PATH",
        "/usr/bin",
        "--setenv",
        "LD_LIBRARY_PATH",
        "/pinned",
        "--ro-bind",
        "/usr/lib/x86_64-linux-gnu",
        "/usr/lib/x86_64-linux-gnu",
        "--ro-bind",
        "/usr/lib64",
        "/usr/lib64",
        "--symlink",
        "usr/lib",
        "/lib",
        "--symlink",
        "usr/lib64",
        "/lib64",
        "--symlink",
        "usr/bin",
        "/bin",
        "--ro-bind",
        "/usr/share/dpkg",
        "/usr/share/dpkg",
        "--ro-bind",
        "/usr/bin/false",
        "/usr/bin/dpkg",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/var/log/apt",
        "--dir",
        "/var/lib/dpkg/updates",
        "--dir",
        "/var/lib/apt/lists/partial",
        "--dir",
        "/etc/apt/apt.conf.d",
        "--dir",
        "/etc/apt/preferences.d",
        "--ro-bind",
        str(status),
        "/var/lib/dpkg/status",
        "--ro-bind",
        str(packages[0].parent),
        "/mnt/jarvis-input/guest-debs",
        "--bind",
        str(temp / "cache"),
        str(APT_ROOT),
    ]
    hashes = {}
    for name, path in binaries.items():
        target = temp / name
        target.write_bytes(image_file(partition, path))
        target.chmod(0o500)
        hashes[name] = sha_file(target)
        cmd.extend(["--ro-bind", str(target), path if name == "apt-get" else "/pinned/" + name])
    archives = {p.name: sha_file(p) for p in packages}
    cache_inputs(packages, archives, temp / "cache")
    paths = ["/mnt/jarvis-input/guest-debs/" + p.name for p in packages]
    codes = {}
    for mode in ("simulation", "handoff"):
        argv = apt_command(paths, simulate=mode == "simulation")
        if mode == "handoff":
            # APT prints each would-be dpkg argument vector. The sandbox also
            # contains /usr/bin/false in place of dpkg, never a working installer.
            argv[1:1] = ["-o", "Debug::pkgDPkgPM=1"]
        prefix = evidence / ("guest-package-" + mode)
        with (
            prefix.with_suffix(".txt").open("xb") as out,
            prefix.with_suffix(".stderr").open("xb") as err,
        ):
            proc = subprocess.run(
                [*cmd, *argv], stdin=subprocess.DEVNULL, stdout=out, stderr=err, timeout=120
            )
        codes[mode] = proc.returncode
        if proc.returncode:
            raise RuntimeError("offline_guest_" + mode + "_failed")
        if mode == "simulation":
            verify_plan(prefix.with_suffix(".txt").read_text(), expected)
            verify_cache(archives, temp / "cache")
    by_package = {p.name.split("_", 1)[0]: p.name for p in packages}
    if set(by_package) != set(pins) or len(by_package) != len(packages):
        raise RuntimeError("noncanonical_package_filenames")
    trace = (evidence / "guest-package-handoff.stderr").read_text()
    handed = verify_handoff(trace, [by_package[name] for name in expected])
    save_new(
        evidence / "guest-handoff.json",
        {
            "binaries": hashes,
            "paths": handed,
            "dpkg_present": False,
            "network": False,
            "status_sha256": sha_file(status),
        },
    )
    return archives, codes


def check_cloud_schema(partition, evidence):
    import jsonschema
    from tools.supervised_development_staging_host import seed_config

    raw = image_file(
        partition,
        "/usr/lib/python3/dist-packages/cloudinit/config/schemas/schema-cloud-config-v1.json",
    )
    schema = json.loads(raw)
    validator = jsonschema.validators.validator_for(schema)(schema)
    for scenario in ("image_preparation", "qualification"):
        validator.validate(seed_config("# bootstrap", {}, scenario))
    (evidence / "guest-cloud-config-schema.json").write_bytes(raw)
