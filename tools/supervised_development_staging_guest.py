"""Guest-only fresh provisioning and worker transport seam. Never a host installer."""

from __future__ import annotations

import base64
import hashlib
import os
from pathlib import Path
import pwd
import subprocess
import sys
import uuid

from tools.supervised_development_staging import CANONICAL_SOURCE, CANDIDATE_SOURCE, OfflineFixture
from tools.supervised_development_staging_io import (
    encoded,
    read_json,
    sha_file,
    unpack_tree,
)

INPUT = Path("/mnt/jarvis-input")
STATE = Path("/var/lib/jarvis-staging")
LIB = Path("/usr/local/libexec/jarvis-autonomy-broker")
MANIFEST = Path("/etc/jarvis-staging/run.json")
PYTHON = Path("/opt/jarvis-supervised-worker-473c353b00a7f96b3786/bin/python3.14")
STAGING_MODULES = (
    "staging",
    "staging_io",
    "staging_guest",
    "staging_scenarios",
    "staging_oracle",
    "staging_readiness",
    "staging_lineage",
    "staging_diagnostics",
    "staging_probe",
)


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def run(args, **kwargs):
    from tools.supervised_development_staging_scenarios import capture_root, run_captured

    if capture_root is not None:
        kwargs.setdefault("capture_output", True)
    return run_captured(
        args,
        check=True,
        stdin=subprocess.DEVNULL,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"},
        timeout=kwargs.pop("timeout", 60),
        **kwargs,
    )


def guest_gate(*, root=False, owner=False):
    from tools.autonomy_guardian import trusted, trusted_parents

    trusted(MANIFEST)
    trusted_parents(MANIFEST)
    value = read_json(MANIFEST)
    require(
        value["purpose"] == "jarvis-isolated-staging" and value["production_authority"] is False,
        "not_staging_manifest",
    )
    require(str(uuid.UUID(value["run_id"])) == value["run_id"], "invalid_run_id")
    observed = subprocess.check_output(
        ["/usr/bin/systemd-detect-virt", "--vm"], text=True, timeout=5
    ).strip()
    require(observed in ("kvm", "qemu"), "independent_vm_required")
    require(
        Path("/sys/class/dmi/id/sys_vendor").read_text().strip() == "QEMU", "unexpected_vm_vendor"
    )
    if root:
        require(os.geteuid() == 0, "guest_root_required")
        require(
            Path("/sys/class/dmi/id/product_uuid").read_text().strip().lower() == value["run_id"],
            "vm_identity_mismatch",
        )
    elif owner:
        require(
            os.getuid() == 1000 and os.getgid() == 1000 and not os.getgroups(),
            "owner_identity_mismatch",
        )
    else:
        require(
            os.getuid() == 995 and os.getgid() == 980 and not os.getgroups(),
            "worker_identity_mismatch",
        )
    require(
        value["canonical_source"] == CANONICAL_SOURCE
        and value["candidate_source"] == CANDIDATE_SOURCE,
        "staging_source_mismatch",
    )
    return value


def install_transport(task_id: str):
    value = guest_gate()
    require(str(uuid.UUID(task_id)) == task_id, "fixture_task_identity")
    path = Path("/etc/jarvis-staging/fixtures") / (task_id + ".json")
    from tools.autonomy_guardian import trusted, trusted_parents

    trusted(path)
    trusted_parents(path)
    record = read_json(path, 2 * 1024**2)
    require(
        record["run_id"] == value["run_id"]
        and record["task_id"] == task_id
        and record["source"] == CANONICAL_SOURCE,
        "fixture_task_binding",
    )
    fixture = OfflineFixture(record["fixture"])
    from tools.supervised_development_worker import BoundedDevelopmentWorker

    def offline(self, prompt, model, timeout):
        print("JARVIS_STAGING_MODEL_CALL=" + task_id, file=sys.stderr, flush=True)
        return fixture(prompt, model, timeout)

    # This wrapper is installed ONLY in the independent guest, with its own
    # explicit payload fingerprint. No authorization/readiness/reviewer override.
    setattr(BoundedDevelopmentWorker, "_openai_call", offline)


ENTRY = """import sys
sys.path.insert(0, '/usr/local/libexec/jarvis-autonomy-broker')
if len(sys.argv)==3 and sys.argv[1]=='development-worker':
    from tools.supervised_development_staging_guest import install_transport
    install_transport(sys.argv[2])
from tools.autonomy_broker_runtime import main
raise SystemExit(main(sys.argv[1:]))
"""


def write_new(path, data, mode=0o644):
    require(mode in (0o444, 0o600, 0o640, 0o644, 0o700, 0o750, 0o755), "unsafe_guest_file_mode")
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    # Incomplete files remain private even if provisioning is interrupted. Only
    # completed public code/configuration receives its explicitly requested mode.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
        os.fchmod(f.fileno(), mode)


def account(name, uid, gid, home):
    try:
        found = pwd.getpwnam(name)
    except KeyError:
        run(["/usr/sbin/groupadd", "--gid", str(gid), name])
        run(
            [
                "/usr/sbin/useradd",
                "--uid",
                str(uid),
                "--gid",
                str(gid),
                "--no-create-home",
                "--home-dir",
                home,
                "--shell",
                "/usr/sbin/nologin",
                name,
            ]
        )
    else:
        require(
            (found.pw_uid, found.pw_gid, found.pw_dir) == (uid, gid, home),
            "guest_identity_collision",
        )


def clone(bundle, destination, sha, *, owner=0):
    require(not destination.exists(), "source_destination_exists")
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
    run(
        ["/usr/bin/git", "clone", "--no-hardlinks", "--no-local", str(bundle), str(destination)],
        capture_output=True,
    )
    run(["/usr/bin/git", "-C", str(destination), "remote", "remove", "origin"], capture_output=True)
    branch = ["-B", "jarvis/unified-production"] if owner else ["--detach"]
    run(["/usr/bin/git", "-C", str(destination), "checkout", *branch, sha], capture_output=True)
    for path in [destination, *destination.rglob("*")]:
        require(not path.is_symlink(), "source_symlink")
        os.chown(path, owner, owner)
        if path.is_dir():
            path.chmod(0o755 if owner else 0o555)
        else:
            path.chmod(
                (0o555 if path.stat().st_mode & 0o111 else 0o444)
                if not owner
                else path.stat().st_mode & ~0o022
            )


def provision():
    """Called only in a new VM after immutable media/package verification."""
    manifest = guest_gate(root=True)
    require(not STATE.exists(), "guest_already_provisioned")
    STATE.mkdir(mode=0o700)
    from tools import supervised_development_staging_scenarios as before_install

    if "diagnostics" in manifest:
        from tools.supervised_development_staging_diagnostics import verify_seed

        verify_seed(manifest)
    else:
        from tools.supervised_development_staging import SCENARIOS

        require(manifest["scenario"] in SCENARIOS, "unknown_formal_scenario")
    before_install.capture_root = STATE / "provision-streams"
    before_install.capture_root.mkdir(mode=0o700)
    source = INPUT / "source"
    assets = read_json(INPUT / "assets.json", 32 * 1024**2)
    # Byte-bound assets only. No live host filesystem or protected records.
    for name, item in assets["trees"].items():
        require(name in ("python", "mobile"), "unexpected_sealed_asset")
        target = Path("/opt") / item["directory"]
        unpack_tree(INPUT / item["archive"], target, item["inventory"])
    account("aaron", 1000, 1000, "/home/aaron")
    account("jarvis-autonomy", 995, 980, "/var/lib/jarvis-autonomy")
    account("jarvis-integration", 994, 979, "/nonexistent")
    home = Path("/home/aaron")
    home.mkdir(exist_ok=True)
    home.chmod(0o755)
    os.chown(home, 1000, 1000)
    from tools.autonomy_broker_host import CANONICAL

    clone(INPUT / "canonical-source", CANONICAL, CANONICAL_SOURCE, owner=1000)
    snapshots = home / ".local/share/jarvis-runtime/source-snapshots"
    clone(INPUT / "canonical-source", snapshots / (CANONICAL_SOURCE + "-git"), CANONICAL_SOURCE)
    for p in (home / "jarvis/.git", home / ".local/share/jarvis-runtime/data"):
        p.mkdir(parents=True, exist_ok=True, mode=0o755)
    from tools import autonomy_broker_install as bi

    # Fresh guest payload from reviewed source; NEVER production upgrade/repair.
    files = bi.payload()
    files[LIB / "entry.py"] = (ENTRY.encode(), 0o644)
    for module in STAGING_MODULES:
        name = "supervised_development_" + module + ".py"
        files[LIB / "tools" / name] = ((source / "tools" / name).read_bytes(), 0o644)
    files[LIB / "staging-driver.py"] = (
        b"import sys\nsys.path.insert(0, '/usr/local/libexec/jarvis-autonomy-broker')\nfrom tools.supervised_development_staging_scenarios import main\nraise SystemExit(main())\n",
        0o644,
    )
    for p, (raw, mode) in files.items():
        write_new(p, raw, mode)
    from tools import autonomy_guardian_install as gi

    for name, (p, mode) in gi.FILES.items():
        write_new(p, (source / name).read_bytes(), mode)
    status_files = {
        Path("/usr/local/libexec/jarvis-autonomy-status/status.py"): source
        / "tools/autonomy_guardian_status.py",
        **{
            Path("/etc/systemd/system") / name: source / "systemd/autonomy" / name
            for name in ("jarvis-autonomy-status.socket", "jarvis-autonomy-status.service")
        },
    }
    for path, original in status_files.items():
        write_new(path, original.read_bytes())
    for directory, mode in [
        ("/var/lib/jarvis-autonomy", 0o755),
        ("/var/lib/jarvis-autonomy/work", 0o700),
        ("/var/lib/jarvis-autonomy-guardian", 0o755),
        ("/var/lib/jarvis-autonomy-guardian/audit", 0o700),
        ("/var/lib/jarvis-autonomy-broker", 0o755),
        ("/var/lib/jarvis-autonomy-broker/operator", 0o700),
        ("/var/lib/jarvis-autonomy-broker/development-admission", 0o700),
        ("/var/lib/jarvis-autonomy-broker/development-publication", 0o700),
        ("/var/lib/jarvis-autonomy-broker/work", 0o770),
        ("/var/lib/jarvis-autonomy-broker/worktrees", 0o770),
    ]:
        path = Path(directory)
        path.mkdir(parents=True, exist_ok=True)
        path.chmod(mode)
    for directory in [
        "/var/lib/jarvis-autonomy/work",
        "/var/lib/jarvis-autonomy-broker/work",
        "/var/lib/jarvis-autonomy-broker/worktrees",
    ]:
        os.chown(directory, 995, 980)
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.hazmat.primitives import serialization

    private = ec.generate_private_key(ec.SECP256R1())
    owner_dir = home / ".local/share/jarvis-staging"
    owner_dir.mkdir(parents=True, mode=0o700)
    for p in (home / ".local", home / ".local/share", owner_dir):
        os.chown(p, 1000, 1000)
    keypath = owner_dir / "owner.pem"
    write_new(
        keypath,
        private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        0o600,
    )
    os.chown(keypath, 1000, 1000)
    public = base64.b64encode(
        private.public_key().public_bytes(
            serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    ).decode()
    key_id = hashlib.sha256(base64.b64decode(public)).hexdigest()
    policy = {
        "version": 1,
        "operator_uid": 1000,
        "autonomy_uid": 995,
        "autonomy_gid": 980,
        "operator_public_keys": {key_id: public},
        "bounded_improvements": {
            "version": 1,
            "budget_microusd": 1_000_000,
            "provider": "openai",
            "model": "gpt-5.3-codex",
            "max_calls": 1,
            "max_input_tokens": 32768,
            "max_output_tokens": 4000,
            "max_cost_microusd": 250_000,
            "deadline_seconds": 120,
            "mobile_verification_seconds": 300,
        },
    }
    gp = Path("/etc/jarvis-autonomy/guardian.json")
    bp = Path("/etc/jarvis-autonomy/broker.json")
    write_new(
        gp,
        encoded(
            {
                "version": 1,
                "operator_uid": 1000,
                "autonomy_account": "jarvis-autonomy",
                "privileged_operations": [],
                "bounded_tasks": True,
                "mobile_verification_seconds": 300,
            }
        ),
    )
    write_new(bp, encoded(policy))
    override = Path(
        "/etc/systemd/system/jarvis-autonomy-broker-development-controller.service.d/95-mobile-verification.conf"
    )
    write_new(override, (source / "systemd/autonomy/mobile-verification.conf.example").read_bytes())
    # Non-secret fixture pricing, no API key and no external endpoint.
    # An explicit NON-CREDENTIAL sentinel exercises the ordinary readiness gate.
    # The VM has no NIC; only the separately hashed fixture transport can run.
    env = b"[Service]\nEnvironment=OPENAI_API_KEY=staging-offline-no-provider-credential JARVIS_SUPERVISED_PRICING_MODEL=gpt-5.3-codex JARVIS_SUPERVISED_INPUT_USD_PER_MILLION=1 JARVIS_SUPERVISED_OUTPUT_USD_PER_MILLION=1 JARVIS_SUPERVISED_MAX_INPUT_TOKENS=32768 JARVIS_SUPERVISED_MAX_OUTPUT_TOKENS=4000\n"
    envpath = override.with_name("96-staging-fixture.conf")
    write_new(envpath, env)
    pins = {str(p): hashlib.sha256(raw).hexdigest() for p, (raw, _) in files.items()}
    for p in (bp, override, envpath):
        pins[str(p)] = sha_file(p)
    marker = Path("/var/lib/jarvis-autonomy-broker/installed.json")
    write_new(
        marker,
        encoded(
            {"version": 1, "bundle": bi.fingerprint(files), "files": pins, "purpose": "staging"}
        ),
    )
    gpins = {str(p): sha_file(p) for _, (p, _) in gi.FILES.items()}
    gpins.update(pins)
    gpins.update({str(p): sha_file(p) for p in status_files})
    gpins[str(gp)] = sha_file(gp)
    gpins[str(marker)] = sha_file(marker)
    base = Path("/var/lib/jarvis-autonomy-guardian")
    write_new(
        base / "installed.json", encoded({"version": 1, "bundle": "fresh-staging", "files": gpins})
    )
    write_new(base / "control.lock", b"", 0o600)
    write_new(base / "audit/events.jsonl", b"", 0o600)
    from tools.autonomy_guardian import Guardian

    guardian = Guardian()
    guardian.write_state("STOPPED")
    guardian.audit("installed", 0)
    from tools.supervised_development_improvement_service import quiescent

    guardian.initialize_task_leases(0, lambda: quiescent(policy))
    from tools.supervised_development_controller import (
        SupervisedDevelopmentController,
        CONTROLLER_DATABASE,
    )

    c = SupervisedDevelopmentController(CONTROLLER_DATABASE, database_mode=0o660)
    c.close()
    os.chown(CONTROLLER_DATABASE, 995, 980)
    # Reproduce the public ownership/mode/ACL rules, never home contents. The
    # production worker receives traverse-only ACLs through private ancestors.
    from tools.supervised_development_staging import PARITY_DIRECTORIES
    import stat

    parity = read_json(INPUT / "host-parity.json")["directories"]
    require(set(parity) == set(PARITY_DIRECTORIES), "parity_directory_inventory")
    for name, metadata in parity.items():
        path = Path(name)
        require(not path.is_symlink() and path.is_dir(), "parity_directory_missing")
        require(
            metadata["uid"] in (0, 995, 1000)
            and metadata["gid"] in (0, 980, 1000)
            and not metadata["mode"] & 0o002,
            "unsafe_parity_directory_metadata",
        )
        os.chown(path, metadata["uid"], metadata["gid"])
        path.chmod(metadata["mode"])
        if metadata["acl"] is not None:
            os.setxattr(
                path,
                "system.posix_acl_access",
                base64.b64decode(metadata["acl"], validate=True),
                follow_symlinks=False,
            )
        observed = path.lstat()
        require(
            (observed.st_uid, observed.st_gid, stat.S_IMODE(observed.st_mode))
            == (metadata["uid"], metadata["gid"], metadata["mode"]),
            "parity_directory_mismatch",
        )
    # No historical requests/receipts are imported or synthesized.
    Path("/etc/jarvis-staging/fixtures").mkdir(mode=0o755)
    guardian.integrity()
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
    from tools.supervised_development_staging_readiness import validate_runtime

    from tools import supervised_development_staging_scenarios as installed

    installed.capture_root = STATE / "provision-streams"
    try:
        return validate_runtime(key_id)
    finally:
        installed.capture_root = None


def start_services():
    guest_gate(root=True)
    run(["/usr/bin/systemctl", "daemon-reload"])
    run(
        [
            "/usr/bin/systemctl",
            "start",
            "jarvis-autonomy-guardian.service",
            "jarvis-autonomy-broker-operator.socket",
            "jarvis-autonomy-broker-development-admission.socket",
            "jarvis-autonomy-broker-development-publication.socket",
            "jarvis-autonomy-status.socket",
        ]
    )


def main():
    require(sys.argv[1:] == ["provision"], "guest_operation_invalid")
    provision()


if __name__ == "__main__":
    main()
