"""One authenticated, disposable qualification; never install or dispatch tasks.

The operator launcher pins this file, the input archive and its manifest before
sudo. All changed verifier code executes only after dropping to the installed
worker identity. Only the existing, hash-pinned read-only evidence helper is
loaded into this privileged process. No live SQLite database is opened by SQLite.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
from pathlib import Path, PurePosixPath
import pwd
import re
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import types
import time

CANONICAL = "bfba07aaf56cc1fb9674269c53a0e3298e04db96"
PREDECESSOR = "f35fa383a3a031f339cd5046e24baaaa6c3aea109b949c073baf608448df7cee"
MOBILE_RESOURCE = "/etc/systemd/system/jarvis-autonomy-broker-development-controller.service.d/95-mobile-verification.conf"
MOBILE_RESOURCE_SHA = "92418b7019385642467dfd7b9cdbc1cd9b3aa9308403a157ca6b95b901f486bd"
EVIDENCE_SHA = "61664406e441823772e3cf15dbac61a91a1bca28108602893f9d265ff2bc30a1"
HELPER = Path(
    "/home/aaron/.local/share/jarvis-release-preparation/alpha52/"
    "pr165-authorized-activation/preflight.py"
)
HELPER_SHA = "fe6d92106c6a6e2cda92fa542bb4dda3be1f4658bd73d5f7eb90ef99d38d0ebe"
LIB = Path("/usr/local/libexec/jarvis-autonomy-broker")
CONTROLLER = "jarvis-autonomy-broker-development-controller.service"
GUARDIAN_SERVICE = "jarvis-autonomy-guardian.service"
GUARDIAN_SOURCE = Path("/usr/local/libexec/jarvis-autonomy/guardian.py")
GUARDIAN_SOURCE_SHA = "e329610146cabb4721b86bf9c99d582e13d0b3b6c65e69aa817536a878d3d03a"
EXPECTED = {
    "MemoryMax": "4294967296",
    "MemorySwapMax": "0",
    "CPUQuotaPerSecUSec": "4s",
    "TasksMax": "512",
    "NoNewPrivileges": "yes",
    "ProtectSystem": "strict",
    "ProtectHome": "read-only",
    "PrivateTmp": "yes",
    "PrivateDevices": "yes",
    "ProtectKernelTunables": "yes",
    "ProtectKernelModules": "yes",
    "ProtectKernelLogs": "yes",
    "ProtectControlGroups": "yes",
    "RestrictSUIDSGID": "yes",
    "LockPersonality": "yes",
    "RestrictRealtime": "yes",
    "UMask": "0077",
    "LimitNOFILE": "524288",
    "LimitFSIZE": "infinity",
    "CapabilityBoundingSet": "cap_dac_read_search cap_setgid cap_setuid",
    "RestrictNamespaces": "ipc net mnt pid user uts",
    "RestrictAddressFamilies": "AF_INET AF_INET6 AF_NETLINK AF_UNIX",
}
WORKER_CODE = """import json,os,pathlib,sys
root=pathlib.Path(sys.argv[1]); uid=int(sys.argv[2]); gid=int(sys.argv[3])
assert os.getuid()==uid and os.getgid()==gid and os.getgroups()==[]
assert not any('KEY' in k or 'TOKEN' in k for k in os.environ)
print('QUALIFICATION_WORKER_IDENTITY='+json.dumps({'uid':os.getuid(),'gid':os.getgid(),'groups':os.getgroups()}),flush=True)
sys.path.insert(0,str(root/'input/reviewed'))
from tools.supervised_development_worker import BoundedDevelopmentWorker
from tools.supervised_development_qualification import run,forbidden_provider
source=root/'output/source'
w=BoundedDevelopmentWorker(root/'input/source.bundle',worktree_root=root/'output',provider_call=forbidden_provider)
w._run_git('clone','--no-local','--no-hardlinks','--no-checkout',str(root/'input/source.bundle'),str(source),cwd=root/'output')
w._run_git('checkout','--detach',sys.argv[4],cwd=source)
result=run(source,sys.argv[4],root/'output/qualification',root/'input/retained.json',local=False)
print(json.dumps({'environment_qualified':result['environment_qualified'],'paid_calls':0}),flush=True)
raise SystemExit(0 if result['environment_qualified'] else 1)
"""
DROP_CODE = """import os,sys
uid,gid=int(sys.argv[1]),int(sys.argv[2]); interpreter=sys.argv[3]
os.setgroups([]); os.setgid(gid); os.setuid(uid)
os.execve(interpreter,[interpreter,'-I','-B','-X','pycache_prefix='+sys.argv[4],'-c',sys.argv[5],*sys.argv[6:]],
 {'PATH':'/usr/bin:/bin','HOME':'/nonexistent','LANG':'C.UTF-8'})
"""


def require(value, reason):
    if not value:
        raise RuntimeError(reason)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def read_regular(path, bound=64 * 1024 * 1024):
    require(not any(p.is_symlink() for p in (path, *path.parents)), "Symlink in input path")
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "Unsafe input file")
        require(before.st_size <= bound, "Input exceeds bound")
        raw = stream.read(bound + 1)
        after = os.fstat(stream.fileno())
    require(
        all(
            getattr(before, f) == getattr(after, f)
            for f in ("st_ino", "st_size", "st_mtime_ns", "st_ctime_ns")
        )
        and len(raw) == after.st_size,
        "Input changed while reading",
    )
    return raw


def unpack(raw, manifest, destination):
    """No archive links, special files, path traversal, duplicates or unpinned bytes."""
    expected = manifest["files"]
    require(0 < len(expected) < 2048, "Input inventory bound")
    seen = set()
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as archive:
        for member in archive:
            name = member.name
            path = PurePosixPath(name)
            require(
                member.isfile()
                and not path.is_absolute()
                and all(part not in {"", ".", ".."} for part in name.split("/"))
                and "\\" not in name
                and name in expected
                and name not in seen
                and 0 <= member.size <= 64 * 1024 * 1024,
                "Unsafe archive member",
            )
            stream = archive.extractfile(member)
            require(stream is not None, "Archive member missing")
            content = stream.read()
            require(digest(content) == expected[name], "Archive digest mismatch")
            target = destination / name
            target.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            with target.open("xb") as output:
                output.write(content)
            target.chmod(0o444)
            seen.add(name)
    require(seen == set(expected), "Incomplete archive")
    require(
        {"source.bundle", "retained.json", "reviewed/tools/supervised_development_qualification.py"}
        <= seen,
        "Missing qualification inputs",
    )
    for directory in sorted((p for p in destination.rglob("*") if p.is_dir()), reverse=True):
        directory.chmod(0o555)
    destination.chmod(0o555)


def command(args, *, timeout=30):
    return subprocess.check_output(
        args,
        timeout=timeout,
        text=True,
        env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"},
        stdin=subprocess.DEVNULL,
    )


def properties(unit, names):
    return dict(
        line.split("=", 1)
        for line in command(
            ["/usr/bin/systemctl", "show", unit, "--property=" + ",".join(names)]
        ).splitlines()
    )


GUARDIAN_PROBE = r"""import json,os,secrets,socket,struct,time,uuid
challenge=b'JGS1'+secrets.token_bytes(32)
deadline=time.monotonic()+3
with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as connection:
    connection.settimeout(3)
    connection.connect('/run/jarvis-autonomy-status/status.sock')
    pid,uid,gid=struct.unpack('3i',connection.getsockopt(socket.SOL_SOCKET,socket.SO_PEERCRED,12))
    if pid!=1 or uid not in (0,65534) or gid not in (0,65534):
        raise RuntimeError('Unauthenticated Guardian status endpoint')
    connection.sendall(challenge);connection.shutdown(socket.SHUT_WR)
    raw=bytearray()
    while True:
        remaining=deadline-time.monotonic()
        if remaining<=0: raise TimeoutError('Guardian status deadline')
        connection.settimeout(remaining)
        chunk=connection.recv(293-len(raw))
        if not chunk: break
        raw.extend(chunk)
        if len(raw)>292: raise RuntimeError('Oversized Guardian status')
if time.monotonic()>=deadline or raw[:36]!=challenge:
    raise RuntimeError('Guardian challenge mismatch')
def unique(pairs):
    result={}
    for key,value in pairs:
        if key in result: raise RuntimeError('Duplicate Guardian status field')
        result[key]=value
    return result
value=json.loads(raw[36:],object_pairs_hook=unique)
if not isinstance(value,dict) or set(value)!={'state','trusted','generation'}:
    raise RuntimeError('Invalid Guardian status shape')
if value['state'] not in ('STOPPED','ACTIVE') or value['trusted'] is not True:
    raise RuntimeError('Guardian status unavailable to requester UID '+str(os.getuid()))
if str(uuid.UUID(value['generation']))!=value['generation']:
    raise RuntimeError('Invalid Guardian generation')
print(json.dumps({'requester_uid':os.getuid(),'guardian':value}))
"""


def guardian():
    # This endpoint deliberately returns UNKNOWN to root and worker identities.
    # Read it as the configured owner; never relax the server's peer-UID gate.
    account = pwd.getpwnam("aaron")
    require(account.pw_uid == 1000, "Unexpected operator identity")
    require(os.geteuid() in (0, account.pw_uid), "Guardian probe requires owner or coordinator")
    identity = (
        {"user": account.pw_uid, "group": account.pw_gid, "extra_groups": []}
        if os.geteuid() == 0
        else {}
    )
    process = subprocess.run(
        ["/usr/bin/python3", "-I", "-B", "-c", GUARDIAN_PROBE],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        timeout=5,
        env={"PATH": "/usr/bin:/bin", "HOME": "/nonexistent", "LANG": "C.UTF-8"},
        **identity,
    )
    require(
        process.returncode == 0, "Owner Guardian status probe failed: " + process.stderr[-1000:]
    )
    result = json.loads(process.stdout)
    require(result.get("requester_uid") == account.pw_uid, "Guardian probe identity mismatch")
    value = result["guardian"]
    require(
        value.get("state") == "STOPPED" and value.get("trusted") is True,
        "Guardian not trusted STOPPED",
    )
    return value


def execution_boundary():
    """Describe the host conflict without launching a worker or relaxing STOP.

    A transient unit, private network and mount namespace do not exempt its
    host UID from Guardian's process fence. There is no supported diagnostic
    exception in this installed Guardian. Do not infer one from an idle unit.
    """
    account = pwd.getpwnam("jarvis-autonomy")
    raw = read_regular(GUARDIAN_SOURCE)
    service = properties(GUARDIAN_SERVICE, ("ActiveState", "SubState", "MainPID"))
    known = digest(raw) == GUARDIAN_SOURCE_SHA
    return {
        "supported": False,
        "worker_host_uid": account.pw_uid,
        "guardian_source_sha256": digest(raw),
        "reviewed_uid_fence": known,
        "guardian_service": service,
        "reason": "guardian_stopped_fences_worker_host_uid"
        if known and service.get("ActiveState") == "active"
        else "no_reviewed_safe_actual_worker_qualification_boundary",
        "required_resolution": "Qualify in an independently isolated test machine; "
        "do not stop, exempt, evade or resume production Guardian for diagnostics.",
    }


def installed_reader():
    marker = json.loads(read_regular(Path("/var/lib/jarvis-autonomy-broker/installed.json")))
    require(
        marker["bundle"] == PREDECESSOR and len(marker["files"]) == 52,
        "Installed predecessor changed",
    )
    extras = {
        "/etc/jarvis-autonomy/broker.json",
        "/var/lib/jarvis-autonomy-broker/docker-client/config.json",
        MOBILE_RESOURCE,
    }
    require(
        extras <= set(marker["files"]) and marker["files"][MOBILE_RESOURCE] == MOBILE_RESOURCE_SHA,
        "Activated configuration identity changed",
    )
    payload = {}
    for name, sha in marker["files"].items():
        path = Path(name)
        info = path.lstat()
        require(info.st_uid == 0 and not info.st_mode & 0o022, "Untrusted installed file")
        require(digest(read_regular(path)) == sha, "Installed payload changed")
        if name not in extras:
            payload[name] = {"sha256": sha, "mode": stat.S_IMODE(info.st_mode)}
    require(
        digest(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()) == PREDECESSOR,
        "Installed code bundle fingerprint changed",
    )
    raw = read_regular(HELPER)
    require(digest(raw) == HELPER_SHA, "Read-only helper changed")
    helper = types.ModuleType("pinned_readonly_helper")
    helper.__file__ = str(HELPER)
    exec(compile(raw, str(HELPER), "exec"), helper.__dict__)
    sys.path.insert(0, str(LIB))
    return helper


def collect_check(evidence, name, operation, checkpoint):
    """Retain each completed read-only check even if a later check fails."""
    started = time.monotonic()
    check = evidence.setdefault("checks", {})[name] = {"ok": False}
    try:
        result = operation()
        check["ok"] = True
        return result
    except Exception as error:
        check["error"] = {"type": type(error).__name__, "message": str(error)[:2000]}
        return None
    finally:
        check["duration_ms"] = int((time.monotonic() - started) * 1000)
        checkpoint()


def snapshot(helper, original, evidence, checkpoint):
    records = {}
    evidence["journals"] = {}

    def journal(index, path):
        current = records[str(path)] = helper.journal_records(path)
        evidence["journals"][str(path)] = helper.record_fingerprints(current)
        old = original["sections"].get("journal_" + str(index), {})
        if not old.get("ok"):
            require(index in (3, 4) and current is None, "Unexpected absent historical journal")
            return
        for table, data in old["evidence"].items():
            require(current is not None and table in current, "Historical table missing: " + table)
            columns = ["rowid", *current[table]["columns"]]
            rows = {row[0]: dict(zip(columns, row)) for row in current[table]["records"]}
            for row in data["matching_rows"]:
                require(
                    rows.get(row["rowid"]) == row,
                    "Historical task/spending row changed: " + table + "#" + str(row["rowid"]),
                )

    def receipts():
        value = records[str(helper.DATABASES[0])]["development_reconciliations"]
        require(len(value["records"]) == 4, "Expected four reconciliation receipts")
        evidence["reconciliation_receipts"] = helper.record_fingerprints({"receipts": value})

    def record(name, operation):
        evidence[name] = operation()

    try:
        for index, path in enumerate(helper.DATABASES):
            collect_check(
                evidence, "journal_" + str(index), lambda i=index, p=path: journal(i, p), checkpoint
            )
        collect_check(evidence, "reconciliation_receipts", receipts, checkpoint)
        evidence["protected_files"] = {}
        for name in helper.PROTECTED_PINS:

            def protected(name=name):
                evidence["protected_files"][name] = digest(read_regular(Path(name)))

            collect_check(evidence, "protected:" + name, protected, checkpoint)
        # These checks are independent. A status-client failure must not discard
        # already collected history or prevent read-only audit validation.
        for name, operation in (
            ("guardian", guardian),
            ("broker_audits", helper.broker_audit_chains),
            ("guardian_audit", helper.guardian_audit),
        ):
            collect_check(evidence, name, lambda n=name, op=operation: record(n, op), checkpoint)
        evidence["original_task_and_spending_rows_preserved"] = all(
            evidence["checks"]["journal_" + str(i)]["ok"] for i in range(len(helper.DATABASES))
        )
        failures = [name for name, check in evidence["checks"].items() if not check["ok"]]
        require(not failures, "Read-only evidence checks failed: " + ", ".join(failures))
        return records
    finally:
        for temporary in helper._COPY_ROOTS:
            temporary.cleanup()
        helper._COPY_ROOTS.clear()
        checkpoint()


def preserved(before, after, original_records, current_records):
    """Legitimate new audit rows are distinct from changes to historical evidence."""
    for key in ("guardian", "protected_files", "reconciliation_receipts"):
        require(before[key] == after[key], "Protected state changed: " + key)
    additions = {}
    for path, prior in original_records.items():
        current = current_records[path]
        if prior is None:
            require(current is None, "Previously absent journal appeared")
            continue
        require(current is not None and set(prior) == set(current), "Journal schema changed")
        for name, table in prior.items():
            now = current[name]
            require(
                table["schema"] == now["schema"] and table["columns"] == now["columns"],
                "Table schema changed",
            )
            old = {row[0]: row for row in table["records"]}
            new = {row[0]: row for row in now["records"]}
            require(
                all(new.get(key) == row for key, row in old.items()),
                "Historical row modified or removed",
            )
            extra = sorted(set(new) - set(old))
            require(
                not extra or (name == "audit" and min(extra) > max(old, default=0)),
                "Unexpected non-audit activity",
            )
            if extra:
                additions[path + ":" + name] = len(extra)
    # snapshot() independently validates both current audit chains. A continuing
    # Guardian chain must still contain the exact earlier tip at the same index.
    old_audit = before["guardian_audit"]
    lines = read_regular(Path("/var/lib/jarvis-autonomy-guardian/audit/events.jsonl")).splitlines()
    require(
        len(lines) >= old_audit["entries"]
        and json.loads(lines[old_audit["entries"] - 1])["hash"] == old_audit["tip_sha256"],
        "Original Guardian audit prefix changed",
    )
    return {"original_records_preserved": True, "new_verified_audit_rows": additions}


def unit_arguments(stage, uid, gid, interpreter):
    props = {key: value for key, value in EXPECTED.items() if key != "CPUQuotaPerSecUSec"}
    props.update(
        {
            "CPUQuota": "400%",
            "Group": "root",
            "SupplementaryGroups": "jarvis-autonomy",
            "PrivateNetwork": "yes",
            "RuntimeMaxSec": "420",
            "TimeoutStopSec": "30",
            "KillMode": "control-group",
            "ReadOnlyPaths": str(stage / "input"),
            "ReadWritePaths": str(stage / "output"),
            "InaccessiblePaths": " ".join(
                "-" + p
                for p in (
                    "/home",
                    "/root",
                    "/var/lib/jarvis-autonomy-broker",
                    "/var/lib/jarvis-autonomy",
                    "/var/lib/jarvis-autonomy-guardian",
                    "/var/lib/jarvis-development-integration",
                    "/etc/jarvis-autonomy",
                    "/etc/jarvis-supervised-provider",
                    "/run/jarvis-autonomy-broker",
                    "/run/jarvis-autonomy-guardian",
                    "/run/jarvis-autonomy-status",
                    "/run/jarvis-development-integration",
                )
            ),
        }
    )
    args = [
        "/usr/bin/systemd-run",
        "--quiet",
        "--wait",
        "--pipe",
        "--collect",
        "--unit=" + stage.name,
    ]
    for key, value in props.items():
        args += ["--property", key + "=" + value]
    from tools.supervised_development_environment import CACHE_DIRECTORY

    args += [
        "/usr/bin/python3",
        "-I",
        "-B",
        "-c",
        DROP_CODE,
        str(uid),
        str(gid),
        str(interpreter),
        str(interpreter.parent.parent / CACHE_DIRECTORY),
        WORKER_CODE,
        str(stage),
        str(uid),
        str(gid),
        CANONICAL,
    ]
    return args


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--archive-sha", required=True)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--manifest-sha", required=True)
    args = parser.parse_args()
    require(
        os.geteuid() == 0 and os.getenv("SUDO_USER") == "aaron" and os.getenv("SUDO_UID") == "1000",
        "Owner administrator authentication required",
    )
    os.umask(0o077)
    retained = Path(tempfile.mkdtemp(prefix="jarvis-pr169-evidence-", dir="/var/tmp"))
    operator_gid = pwd.getpwnam("aaron").pw_gid
    os.chown(retained, 0, operator_gid)
    retained.chmod(0o750)
    report = {
        "status": "BLOCKED",
        "production_mutations": 0,
        "paid_calls": 0,
        "steps": {},
        "qualification_launch_attempted": False,
        "phase": "input_validation",
    }
    helper = stage = original = before_records = None

    def save():
        path = retained / "report.json"
        path.write_text(json.dumps(report, indent=2, sort_keys=True))
        path.chmod(0o600)

    try:
        manifest_raw = read_regular(args.manifest, 2 * 1024 * 1024)
        archive = read_regular(args.archive, 256 * 1024 * 1024)
        require(
            digest(manifest_raw) == args.manifest_sha and digest(archive) == args.archive_sha,
            "Qualification package changed",
        )
        manifest = json.loads(manifest_raw)
        require(
            re.fullmatch(r"[a-f0-9]{40}", manifest["review_sha"])
            and manifest["canonical_sha"] == CANONICAL,
            "Source binding mismatch",
        )
        report["inputs"] = {
            "review_sha": manifest["review_sha"],
            "canonical_sha": CANONICAL,
            "archive_sha256": args.archive_sha,
            "manifest_sha256": args.manifest_sha,
        }
        original_raw = read_regular(Path(manifest["original_report"]))
        require(digest(original_raw) == EVIDENCE_SHA, "Original retained evidence changed")
        original = json.loads(original_raw)
        report["steps"]["pinned_inputs_and_original_report"] = "PASS"
        report["phase"] = "installed_payload_validation"
        save()
        helper = installed_reader()
        report["steps"]["installed_payload"] = "PASS"
        report["phase"] = "read_only_preflight"
        report["before"] = {}
        before_records = collect_check(
            report,
            "snapshot_before",
            lambda: snapshot(helper, original, report["before"], save),
            save,
        )

        def resource_check():
            actual = report["production_resources_and_hardening"] = properties(CONTROLLER, EXPECTED)
            require(actual == EXPECTED, "Production execution envelope changed")

        collect_check(report, "production_resources", resource_check, save)

        def identity_check():
            policy = json.loads(read_regular(Path("/etc/jarvis-autonomy/broker.json")))
            require(
                policy["bounded_improvements"]
                == original["sections"]["owner_approval"]["evidence"]["current_limits"],
                "Approved spending or deadline limits changed",
            )
            require(policy["operator_uid"] == 1000, "Unexpected configured operator identity")
            account = pwd.getpwnam("jarvis-autonomy")
            require(
                (policy["autonomy_uid"], policy["autonomy_gid"]) == (account.pw_uid, account.pw_gid)
                and account.pw_uid > 0,
                "Worker identity mismatch",
            )
            report["approved_limits"] = policy["bounded_improvements"]
            report["identities"] = {
                "coordinator_uid": os.geteuid(),
                "status_requester_uid": 1000,
                "worker_uid": account.pw_uid,
                "worker_gid": account.pw_gid,
            }
            return account

        account = collect_check(report, "identity_and_limits", identity_check, save)

        def environment_check():
            from tools.supervised_development_environment import verify_worker_environment

            interpreter = verify_worker_environment()
            report["sealed_interpreter"] = str(interpreter)
            return interpreter

        interpreter = collect_check(report, "sealed_environment", environment_check, save)

        def boundary_check():
            boundary = report["execution_boundary"] = execution_boundary()
            require(boundary["supported"], boundary["reason"])

        collect_check(report, "execution_boundary", boundary_check, save)
        failures = [name for name, check in report["checks"].items() if not check["ok"]]
        require(not failures, "Qualification preflight failed: " + ", ".join(failures))
        report["phase"] = "immutable_input_staging"
        save()
        stage = Path(tempfile.mkdtemp(prefix="jarvis-pr169-qualification-", dir="/run"))
        stage.chmod(0o755)
        (stage / "input").mkdir(mode=0o755)
        (stage / "output").mkdir(mode=0o700)
        os.chown(stage / "output", account.pw_uid, account.pw_gid)
        unpack(archive, manifest, stage / "input")
        expected_replay = {
            "task_id": original["task_id"],
            "sections": {
                "owner_approval": {
                    "ok": original["sections"]["owner_approval"]["ok"],
                    "evidence": {"signed_terms": {"source_sha": CANONICAL}},
                },
                "retained_workspaces": original["sections"]["retained_workspaces"],
            },
        }
        require(
            json.loads(read_regular(stage / "input/retained.json")) == expected_replay,
            "Offline replay differs from original retained evidence",
        )
        report["steps"]["immutable_inputs"] = "PASS"
        save()
        report["phase"] = "isolated_qualification"
        report["qualification_launch_attempted"] = True
        save()
        # No EnvironmentFile, credential, production socket, approval or dispatch.
        with (
            (retained / "stdout.log").open("xb") as stdout,
            (retained / "stderr.log").open("xb") as stderr,
        ):
            process = subprocess.run(
                unit_arguments(stage, account.pw_uid, account.pw_gid, interpreter),
                stdin=subprocess.DEVNULL,
                stdout=stdout,
                stderr=stderr,
                timeout=480,
                env={"PATH": "/usr/sbin:/usr/bin:/sbin:/bin", "LANG": "C.UTF-8"},
            )
        report["qualification_exit_status"] = process.returncode
        proof_path = stage / "output/qualification/qualification.json"
        if proof_path.exists():
            report["qualification"] = json.loads(read_regular(proof_path, 2 * 1024 * 1024))
        require(
            process.returncode == 0
            and report.get("qualification", {}).get("environment_qualified") is True,
            "Offline qualification did not pass; inspect retained output",
        )
        report["steps"]["actual_worker_qualification"] = "PASS"
    except Exception as error:
        report["error"] = {"type": type(error).__name__, "message": str(error)[:2000]}
    finally:
        if helper is not None and original is not None:
            report["after"] = {}
            try:
                after_records = snapshot(helper, original, report["after"], save)
                if before_records is not None:
                    report["preservation"] = preserved(
                        report["before"], report["after"], before_records, after_records
                    )
                    require(
                        digest(read_regular(Path(manifest["original_report"]))) == EVIDENCE_SHA,
                        "Original retained evidence changed",
                    )
                    report["steps"]["protected_evidence_preserved"] = "PASS"
                else:
                    report["steps"]["protected_evidence_preserved"] = "INCOMPLETE_BASELINE"
            except Exception as error:
                report["preservation_error"] = str(error)[:2000]
        if stage is not None:
            # Retain all output, including failures. Never delete original evidence.
            try:
                shutil.copytree(stage / "output", retained / "worker-output", symlinks=True)
            except Exception as error:
                report["retention_error"] = str(error)[:2000]
        if (
            report["steps"].get("actual_worker_qualification") == "PASS"
            and report["steps"].get("protected_evidence_preserved") == "PASS"
            and "error" not in report
            and "retention_error" not in report
        ):
            report["status"] = "PASS"
        save()
        for name in ("report.json", "stdout.log", "stderr.log"):
            path = retained / name
            if path.exists():
                os.chown(path, 1000, operator_gid, follow_symlinks=False)
                path.chmod(0o600)
        print("ALPHA52_PR169_QUALIFICATION=" + report["status"])
        print("Detailed evidence: " + str(retained / "report.json"))
    return 0 if report["status"] == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
