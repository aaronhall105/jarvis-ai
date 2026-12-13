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

    raw = image_file(
        partition,
        "/usr/lib/python3/dist-packages/cloudinit/config/schemas/schema-cloud-config-v1.json",
    )
    schema = json.loads(raw)
    validator = jsonschema.validators.validator_for(schema)(schema)
    (evidence / "guest-cloud-config-schema.json").write_bytes(raw)
    check_offline_seed(partition, evidence, validator)


def check_offline_seed(partition, evidence, validator):
    """Exercise Ubuntu's real wait decision and Netplan generator without a VM."""
    import tempfile
    from tools.supervised_development_staging_host import OFFLINE_NETWORK, seed_config

    script = Path(__file__).with_name("supervised_development_staging_bootstrap.py").read_text()
    seeds = {}
    for scenario in ("image_preparation", "qualification"):
        config = seed_config(script, {"scenario": scenario}, scenario)
        validator.validate(config)
        seeds[scenario] = "#cloud-config\n" + json.dumps(config)

    # Use pinned decision code and generator with host support libraries. No home, host /etc,
    # network, system bus, devices or writable host system files are available.
    with tempfile.TemporaryDirectory(prefix="jarvis-seed-check-") as d:
        root = Path(d)
        (root / "run/systemd/generator").mkdir(parents=True)
        (root / "etc/netplan").mkdir(parents=True)
        cmd = [
            "/usr/bin/bwrap",
            "--unshare-all",
            "--new-session",
            "--die-with-parent",
            "--cap-drop",
            "ALL",
            "--clearenv",
            "--setenv",
            "PATH",
            "/usr/bin",
            "--ro-bind",
            "/usr/lib",
            "/usr/lib",
            "--ro-bind",
            "/usr/lib64",
            "/usr/lib64",
            "--ro-bind",
            "/usr/bin/python3",
            "/usr/bin/python3",
            "--ro-bind",
            "/usr/share/dpkg",
            "/usr/share/dpkg",
            "--ro-bind",
            "/usr/bin/false",
            "/usr/bin/dpkg",
            "--symlink",
            "usr/lib64",
            "/lib64",
            "--symlink",
            "usr/lib",
            "/lib",
            "--symlink",
            "usr/bin",
            "/bin",
            "--dev",
            "/dev",
            "--proc",
            "/proc",
            "--tmpfs",
            "/tmp",
            "--bind",
            str(root / "etc"),
            "/etc",
            "--bind",
            str(root / "run"),
            "/run",
        ]
        inputs = {}
        for path in (
            "/usr/lib/python3/dist-packages/cloudinit/cmd/main.py",
            "/usr/lib/python3/dist-packages/cloudinit/handlers/__init__.py",
            "/usr/lib/python3/dist-packages/cloudinit/features.py",
            "/usr/lib/python3/dist-packages/cloudinit/net/netplan.py",
            "/usr/bin/apt-config",
            "/usr/libexec/netplan/generate",
            "/usr/lib/x86_64-linux-gnu/libnetplan.so.1",
        ):
            file = root / Path(path).name
            file.write_bytes(image_file(partition, path))
            file.chmod(0o500)
            inputs[path] = sha_file(file)
            cmd.extend(["--ro-bind", str(file), path])
        probe = """
import json,sys,textwrap
from cloudinit.net.netplan import netplan_api_write_yaml_file
from cloudinit.cmd.main import _should_wait_via_user_data, features
seeds, network = json.load(sys.stdin)
if not netplan_api_write_yaml_file("network:\\n" + textwrap.indent(network, "  ")):
    sys.exit("guest_netplan_render_failed")
if not features.MANUAL_NETWORK_WAIT:
    sys.exit("guest_network_wait_policy_changed")
seeds["control"] = '#cloud-config\\n{"bootcmd":[["true"]]}'
print(json.dumps({name:_should_wait_via_user_data(raw.encode()) for name, raw in seeds.items()}))
"""
        result = subprocess.run(
            [
                *cmd,
                "/usr/bin/python3",
                "-I",
                "-B",
                "-X",
                "pycache_prefix=/tmp/pycache",
                "-c",
                probe,
            ],
            input=json.dumps([seeds, OFFLINE_NETWORK]),
            text=True,
            capture_output=True,
            check=True,
            timeout=30,
        )
        decisions = json.loads(result.stdout)
        rendered = (root / "etc/netplan/50-cloud-init.yaml").read_text()
        apt_config = root / "etc/apt/apt.conf.d/99-jarvis-offline"
        apt_config.parent.mkdir(parents=True)
        for raw in seeds.values():
            config = json.loads(raw.split("\n", 1)[1])
            rules = [
                entry["content"]
                for entry in config["write_files"]
                if entry["path"] == "/etc/apt/apt.conf.d/99-jarvis-offline"
            ]
            if rules != ['APT::Periodic::Enable "0";\n']:
                raise RuntimeError("guest_periodic_apt_not_disabled")
        apt_config.write_text('APT::Periodic::Enable "0";\n')
        periodic = subprocess.check_output(
            [*cmd, "/usr/bin/apt-config", "shell", "Periodic", "APT::Periodic::Enable"],
            text=True,
            timeout=30,
        ).strip()
        if periodic != "Periodic='0'":
            raise RuntimeError("guest_apt_config_mismatch")

        if decisions["control"] != [True, "bootcmd found"] or any(
            decisions[s][0] is not False for s in seeds
        ):
            raise RuntimeError("unexpected_guest_network_wait:" + result.stdout)
        subprocess.run(
            [
                *cmd,
                "/usr/lib/systemd/system-generators/netplan",
                "/run/systemd/generator",
                "/run/systemd/generator.early",
                "/run/systemd/generator.late",
            ],
            stdin=subprocess.DEVNULL,
            check=True,
            timeout=30,
        )
        unit = "systemd-networkd-wait-online.service"
        condition = (
            "ConditionPathIsSymbolicLink=/run/systemd/generator/network-online.target.wants/" + unit
        )
        generated = root / "run/systemd"
        dropin = (generated / ("generator.late/" + unit + ".d/10-netplan.conf")).read_text()
        if dropin.splitlines() != ["[Unit]", condition] or any(
            generated.glob("generator*/network-online.target.wants/" + unit)
        ):
            raise RuntimeError("guest_netplan_requires_network")
        save_new(
            evidence / "guest-offline-seed.json",
            {
                "inputs": inputs,
                "wait": decisions,
                "netplan": dropin,
                "rendered": rendered,
                "periodic": periodic,
                "network_config": OFFLINE_NETWORK,
            },
        )
