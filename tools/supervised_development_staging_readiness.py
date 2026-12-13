"""Guest-only pre-scenario checks. No grant, worker launch or provider request."""

import base64
import errno
import grp
import hashlib
import os
from pathlib import Path
import pwd
import stat
import time

from tools.supervised_development_staging import CANONICAL_SOURCE, PARITY_DIRECTORIES, SCENARIOS
from tools.supervised_development_staging_guest import (
    INPUT,
    LIB,
    PYTHON,
    STATE,
    STAGING_MODULES,
    guest_gate,
    require,
    start_services,
)
from tools.supervised_development_staging_io import read_json, save_new, sha_file
from tools.supervised_development_staging_scenarios import (
    CONTROLLER,
    DATABASE,
    SENTINEL,
    owner,
    SOCKET,
    status_request,
    status_result,
    systemctl,
    tasks,
    calls,
    worker_processes,
)

SYSTEM = Path("/etc/systemd/system")
OWNER = Path("/home/aaron/.local/share/jarvis-staging")
SOCKETS = {
    "jarvis-autonomy-broker-operator": (SOCKET, 1000),
    "jarvis-autonomy-broker-development-admission": (
        "/run/jarvis-autonomy-broker/development-admission.sock",
        980,
    ),
    "jarvis-autonomy-broker-development-publication": (
        "/run/jarvis-autonomy-broker/development-task.sock",
        1000,
    ),
    "jarvis-autonomy-status": ("/run/jarvis-autonomy-status/status.sock", 1000),
}


def metadata(path, kind, uid, gid, mode):
    s = path.lstat()
    observed = (stat.S_IFMT(s.st_mode), s.st_uid, s.st_gid, stat.S_IMODE(s.st_mode))
    require(
        observed == (kind, uid, gid, mode) and (kind == stat.S_IFDIR or s.st_nlink == 1),
        f"runtime_metadata:{path}:{observed}:links={s.st_nlink}",
    )


def protected(path, *, executable=False):
    require(path.is_absolute() and ".." not in path.parts, "unsafe_path:" + str(path))
    for part in [*reversed(path.parents), path]:
        s = part.lstat()
        valid = (
            (
                stat.S_ISREG(s.st_mode)
                and s.st_nlink == 1
                and (not executable or s.st_mode & 0o111 == 0o111)
            )
            if part == path
            else stat.S_ISDIR(s.st_mode)
        )
        require(
            valid and s.st_uid == 0 and not s.st_mode & 0o022,
            f"runtime_untrusted:{part}:uid={s.st_uid}:mode={s.st_mode:o}:links={s.st_nlink}",
        )


def accounts():
    for name, uid, gid, home in (
        ("aaron", 1000, 1000, "/home/aaron"),
        ("jarvis-autonomy", 995, 980, "/var/lib/jarvis-autonomy"),
        ("jarvis-integration", 994, 979, "/nonexistent"),
    ):
        entry = pwd.getpwnam(name)
        require(
            (entry.pw_uid, entry.pw_gid, entry.pw_dir, entry.pw_shell)
            == (uid, gid, home, "/usr/sbin/nologin")
            and [u.pw_name for u in pwd.getpwall() if u.pw_uid == uid] == [name]
            and [g.gr_name for g in grp.getgrall() if g.gr_gid == gid] == [name]
            and set(grp.getgrgid(gid).gr_mem) <= {name}
            and set(os.getgrouplist(name, gid)) == {gid},
            "account_mapping:" + name,
        )
    require(pwd.getpwnam("messagebus").pw_uid == 990, "messagebus_identity")
    return {"operator": 1000, "worker": [995, 980], "integration": [994, 979]}


def directories(parity):
    require(set(parity) == set(PARITY_DIRECTORIES), "directory_inventory")
    for name, expected in parity.items():
        path = Path(name)
        metadata(path, stat.S_IFDIR, expected["uid"], expected["gid"], expected["mode"])
        try:
            acl = base64.b64encode(
                os.getxattr(path, "system.posix_acl_access", follow_symlinks=False)
            ).decode()
        except OSError as err:
            if err.errno != errno.ENODATA:
                raise
            acl = None
        require(acl == expected["acl"], "runtime_acl:" + name)
    metadata(STATE, stat.S_IFDIR, 0, 0, 0o700)
    metadata(OWNER, stat.S_IFDIR, 1000, 1000, 0o700)
    metadata(OWNER / "owner.pem", stat.S_IFREG, 1000, 1000, 0o600)
    metadata(DATABASE, stat.S_IFREG, 995, 980, 0o660)
    fixtures = Path("/etc/jarvis-staging/fixtures")
    metadata(fixtures, stat.S_IFDIR, 0, 0, 0o755)
    require(not any(fixtures.iterdir()), "preexisting_fixture")
    return len(parity)


def code_and_environment():
    from tools import supervised_development_environment as env
    from tools.autonomy_broker_host import CANONICAL
    from tools.supervised_development_runtime import _sealed_worker_source, _trusted_source_git
    from tools.supervised_development_mobile import SealedMobileVerifier

    lock = LIB / "tools/supervised_development_environment.lock.json"
    require(
        Path(env.__file__) == LIB / "tools/supervised_development_environment.py"
        and env.LOCK_PATH == lock,
        "worker_module_origin:" + str(env.LOCK_PATH),
    )
    protected(lock)
    expected = read_json(INPUT / "expected-infrastructure.json")
    pins = dict(expected["production_payload"])
    pins[str(LIB / "entry.py")] = expected["staging_entry_sha256"]
    require(set(expected["staging_modules"]) == set(STAGING_MODULES), "module_inventory")
    for name, digest in expected["staging_modules"].items():
        pins[str(LIB / "tools" / ("supervised_development_" + name + ".py"))] = digest
    for name, digest in pins.items():
        path = Path(name)
        protected(path)
        require(sha_file(path) == digest, "payload_digest:" + name)
    for path in [
        PYTHON,
        *(
            Path("/usr/bin") / n
            for n in ("python3.14", "git", "bwrap", "systemctl", "systemd-detect-virt", "pgrep")
        ),
    ]:
        protected(path, executable=True)
    link = Path("/usr/bin/python3")
    require(
        link.is_symlink() and link.lstat().st_uid == 0 and os.readlink(link) == "python3.14",
        "system_python_target",
    )
    require(env.verify_worker_environment() == PYTHON, "worker_interpreter")
    from tools.supervised_development_staging_lineage import verify_lineage

    snapshot = _sealed_worker_source(CANONICAL_SOURCE)
    for tree in (snapshot, CANONICAL):
        require(
            _trusted_source_git(tree, "rev-parse", "HEAD") == CANONICAL_SOURCE
            and not _trusted_source_git(tree, "status", "--porcelain", "--untracked-files=all"),
            "source_drift:" + str(tree),
        )
        verify_lineage(tree)
    mobile = SealedMobileVerifier().preflight(CANONICAL_SOURCE, 300)
    return {
        "lock": str(lock),
        "sha256": sha_file(lock),
        "mobile": mobile,
        "payload": len(pins),
        "product_lineage_verified": True,
    }


def security(parity):
    require(
        os.uname().release == parity["kernel"] == "7.0.0-48-generic"
        and [x.name for x in Path("/sys/class/net").iterdir()] == ["lo"],
        "kernel_or_network",
    )
    for name, digest in parity["public_files"].items():
        require(sha_file(Path(name)) == digest, "kernel_input:" + name)
    for name, value in parity["namespace_restrictions"].items():
        require(Path(name).read_text().strip() == value == "1", "namespace_policy:" + name)
    profiles = Path("/sys/kernel/security/apparmor/profiles").read_text().splitlines()
    require({"bwrap (enforce)", "unpriv_bwrap (enforce)"}.issubset(profiles), "apparmor_profiles")
    return parity["kernel"]


def identity(key_id):
    from tools.autonomy_broker_runtime import installed_policy
    from tools.supervised_development_improvement_service import configuration

    policy = installed_policy()
    require(
        (policy["operator_uid"], policy["autonomy_uid"], policy["autonomy_gid"])
        == (1000, 995, 980),
        "policy_identities",
    )
    keys = policy["operator_public_keys"]
    require(
        set(keys) == {key_id}
        and hashlib.sha256(base64.b64decode(keys[key_id], validate=True)).hexdigest() == key_id
        and owner("identity", {}) == {"key_id": key_id},
        "staging_owner_binding",
    )
    require(
        configuration(policy)
        == {
            "version": 1,
            "provider": "openai",
            "model": "gpt-5.3-codex",
            "max_input_tokens": 32768,
            "max_output_tokens": 4000,
            "budget_microusd": 1000000,
            "max_cost_microusd": 250000,
            "max_calls": 1,
            "deadline_seconds": 120,
            "mobile_verification_seconds": 300,
        }
        and os.environ.get("OPENAI_API_KEY") == SENTINEL,
        "bounded_offline_policy",
    )
    return key_id


def unit(name, state, expected=None, overrides=()):
    target = {
        "LoadState": "loaded",
        "ActiveState": state,
        "FragmentPath": str(SYSTEM / name),
        "DropInPaths": " ".join(str(SYSTEM / (name + ".d") / n) for n in overrides),
        **(expected or {}),
    }
    # systemctl omits empty properties by default. Require an explicit empty
    # DropInPaths and never treat a missing field as evidence of an empty list.
    fields = [*target]
    if name == CONTROLLER:
        fields.append("Environment")
    lines = systemctl("show", "--all", "--property=" + ",".join(fields), name).stdout.splitlines()
    props = dict(line.split("=", 1) for line in lines if "=" in line)
    for field, value in target.items():
        require(props.get(field) == value, f"unit_mismatch:{name}:{field}:{props.get(field)}")
    return props


def services(expected):
    unit("jarvis-autonomy-guardian.service", "active", {"SubState": "running", "NRestarts": "0"})
    props = unit(
        CONTROLLER, "inactive", expected, ("95-mobile-verification.conf", "96-staging-fixture.conf")
    )
    require(
        [v for v in props["Environment"].split() if v.startswith("OPENAI_API_KEY=")]
        == ["OPENAI_API_KEY=" + SENTINEL],
        "controller_offline_fixture",
    )
    for name, (filename, gid) in SOCKETS.items():
        path = Path(filename)
        unit(
            name + ".socket", "active", {"SubState": "listening", "Listen": filename + " (Stream)"}
        )
        unit(name + ".service", "inactive")
        metadata(path.parent, stat.S_IFDIR, 0, 0, 0o755)
        metadata(path, stat.S_IFSOCK, 0, gid, 0o660)
    return {"sockets": len(SOCKETS), "properties": len(expected)}


def stopped(guardian):
    status = guardian.status()
    require(
        status.get("trusted") is True and status["state"] == "STOPPED" and not worker_processes(),
        "guardian_or_worker_state",
    )
    return status["generation"]


def verify_peers(guardian):
    generation = stopped(guardian)
    require(
        owner("guardian", {}) == {"trusted": True, "state": "STOPPED", "generation": generation},
        "guardian_peer",
    )
    page = status_result(owner("ipc", status_request()))
    require(
        page == {"version": 1, "protocol": "bounded-improvement-v1", "offers": [], "work": []},
        "operator_peer",
    )
    require(
        stopped(guardian) == generation and not calls() and not tasks(),
        "journal_not_empty_or_state_changed",
    )
    return generation


def validate_runtime(key_id):
    from tools.autonomy_guardian import Guardian

    value = guest_gate(root=True)
    if "diagnostics" in value:
        from tools.supervised_development_staging_diagnostics import verify_seed

        verify_seed(value)
    else:
        require(value["scenario"] in SCENARIOS, "unknown_runtime_scenario")
    checks: dict[str, object] = {}
    proof = {
        "source": value["harness_source"],
        "run_id": value["run_id"],
        "scenario": value["scenario"],
        "production_authority": False,
        "worker": 995,
        "key_id": key_id,
        "checks": checks,
    }
    stage = "parity"
    try:
        parity = read_json(INPUT / "host-parity.json")
        guardian = Guardian()
        for stage, check, args in (
            ("isolation", security, (parity,)),
            ("accounts", accounts, ()),
            ("directories", directories, (parity["directories"],)),
            ("installed_environment", code_and_environment, ()),
            ("policy_and_owner", identity, (key_id,)),
            ("initial_stop", stopped, (guardian,)),
        ):
            checks[stage] = check(*args)
        stage = "service_start"
        start_services()
        # A Type=simple service is active before its initial STOP completes.
        deadline = time.monotonic() + 15
        while stopped(guardian) == checks["initial_stop"]:
            require(time.monotonic() < deadline, "guardian_startup_fence_timeout")
            time.sleep(0.1)
        stage = "systemd"
        checks[stage] = services(parity["controller_properties"])
        stage = "peer_identity"
        checks[stage] = verify_peers(guardian)
    except Exception as exc:
        save_new(
            STATE / "readiness-failure.json",
            {**proof, "status": "BLOCKED", "stage": stage, "error": repr(exc)},
        )
        raise RuntimeError(f"runtime_readiness_failed:{stage}:{exc}") from exc
    proof["status"] = "PASS"
    save_new(STATE / "provisioned.json", proof)
    return proof
