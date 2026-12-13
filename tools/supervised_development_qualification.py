"""Offline Python verifier qualification; no admission, model, or production writes.

Run from a reviewed read-only tools snapshot under the actual worker identity and
service resource envelope. Local rehearsals are explicitly NOT qualifications.
The caller provides disposable scratch space, never the live worker directory.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import pwd
import re
import sys
import time
from types import SimpleNamespace

from tools.supervised_development_controller import LifecycleError
from tools.supervised_development_environment import verify_worker_environment
from tools.supervised_development_mobile import qualified_resource_limits
from tools.supervised_development_review import TrustedReviewRunner
from tools.supervised_development_worker import BoundedDevelopmentWorker, verification_receipt

PATHS = ("bridge/app/speech_corrections.py", "bridge/tests/test_speech_corrections.py")
FAILED_TASK = "2a1d3385-5e88-4198-872c-86cb48863db3"


EDGE_PROBE = """import asyncio,json,sys,tempfile
sys.path[:0] = ['/workspace', '/workspace/bridge']
from app.speech_corrections import SpeechCorrectionEngine
async def main():
    results = {}
    examples = [('accented', 'hall', 'The hallé is quiet'),
                ('whole_word', 'hall', 'The HALL is quiet'),
                ('multiword', 'big hall', 'The BIG HALL is quiet'),
                ('quoted', "'hall'", "The 'hall' is quiet"),
                ('hyphen', '-hall', 'The -hall is quiet')]
    for name, wrong, text in examples:
        with tempfile.TemporaryDirectory() as directory:
            engine = SpeechCorrectionEngine(directory + '/speech.sqlite3')
            await engine.learn_explicit('When I say ' + wrong + ', I mean lounge', 'owner', {'lounge'})
            results[name] = (await engine.apply(text, 'owner'))[0]
    print(json.dumps(results))
asyncio.run(main())
"""


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()


def forbidden_provider(*args, **kwargs):
    raise AssertionError("Qualification never calls a provider")


def inspect_identity(local: bool) -> dict:
    expected = pwd.getpwnam("jarvis-autonomy").pw_uid
    evidence = {"uid": os.getuid(), "expected_worker_uid": expected, "local_rehearsal": local}
    if not local:
        if os.getuid() != expected or os.getuid() == 0:
            raise LifecycleError("qualification_worker_identity")
        if Path(sys.executable) != verify_worker_environment():
            raise LifecycleError("qualification_sealed_interpreter")
        evidence["resources"] = qualified_resource_limits()
        status = dict(
            line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines()
        )
        if (
            os.getgroups()
            or os.getgid() != pwd.getpwnam("jarvis-autonomy").pw_gid
            or status["NoNewPrivs"].strip() != "1"
            or int(status["CapEff"].strip(), 16) != 0
            or status["Seccomp"].strip() != "2"
        ):
            raise LifecycleError("qualification_worker_hardening")
        evidence["hardening"] = {
            "gid": os.getgid(),
            "supplementary_groups": os.getgroups(),
            "no_new_privileges": True,
            "effective_capabilities": 0,
            "seccomp_filter": True,
        }
    return evidence


def retained_edits(path: Path, source_sha: str) -> dict[str, str]:
    if path.is_symlink() or path.stat().st_size > 2 * 1024 * 1024:
        raise LifecycleError("qualification_evidence_invalid")
    report = json.loads(path.read_bytes())
    if report["task_id"] != FAILED_TASK:
        raise LifecycleError("qualification_task_mismatch")
    approval = report["sections"]["owner_approval"]
    if not approval["ok"] or approval["evidence"]["signed_terms"]["source_sha"] != source_sha:
        raise LifecycleError("qualification_source_mismatch")
    workspaces = report["sections"]["retained_workspaces"]["evidence"]
    if len(workspaces) != 1 or set(workspaces[0]["files"]) != set(PATHS):
        raise LifecycleError("qualification_retained_scope")
    result = {}
    for name, value in workspaces[0]["files"].items():
        if digest(value["text"].encode()) != value["sha256"]:
            raise LifecycleError("qualification_retained_hash")
        result[name] = value["text"]
    return result


def independent_baseline(workspace, worker, source_sha, tests):
    """Source/coverage review independent of the test program's success message."""
    if worker._run_git("rev-parse", "HEAD", cwd=workspace) != source_sha:
        raise LifecycleError("qualification_baseline_source")
    if worker._run_git("status", "--porcelain", cwd=workspace):
        raise LifecycleError("qualification_baseline_changed")
    from tools.supervised_development_worker import CHECK_NAMES

    if not tests.get("passed") or [c["name"] for c in tests["checks"]] != list(CHECK_NAMES):
        raise LifecycleError("qualification_baseline_checks")
    for check in tests["checks"]:
        if check["returncode"] != 0 or not re.fullmatch(r"[a-f0-9]{64}", check["output_sha256"]):
            raise LifecycleError("qualification_baseline_check_failed")
    counts = tests["checks"][0]["test_counts"]
    if not 0 < counts["executed"] <= counts["collected"] or counts["failed"]:
        raise LifecycleError("qualification_baseline_completion")
    expected = worker._test_targets(workspace, SimpleNamespace(source_sha=source_sha), list(PATHS))
    command = tests["checks"][0]["command"]
    if command[-len(expected) :] != expected:
        raise LifecycleError("qualification_baseline_coverage")
    return {
        "verified": True,
        "checks": [
            "unchanged_source",
            "complete_scope_tests",
            "mandatory_checks",
            "real_test_completion",
        ],
    }


def scratch_boundary_proof(worker, workspace):
    evidence = []
    for verification, limit in ((False, 1_048_576), (True, 2_097_152)):
        probe = f"""import errno,json,pathlib,resource,socket
assert resource.getrlimit(resource.RLIMIT_FSIZE)==({limit},{limit})
assert resource.getrlimit(resource.RLIMIT_NOFILE)==(128,128)
assert resource.getrlimit(resource.RLIMIT_NPROC)==(512,512)
assert resource.getrlimit(resource.RLIMIT_CORE)==(0,0)
assert [name for _,name in socket.if_nameindex()]==['lo']
assert not pathlib.Path('/etc/jarvis-autonomy').exists()
assert not pathlib.Path('/run').exists()
with open('/tmp/scratch-boundary','wb',buffering=0) as stream:
    stream.write(b'x'*{limit})
    try: stream.write(b'x')
    except OSError as error: assert error.errno==errno.EFBIG
    else: raise AssertionError('file limit bypassed')
try: resource.setrlimit(resource.RLIMIT_FSIZE,({limit + 1},{limit + 1}))
except (ValueError,PermissionError): pass
else: raise AssertionError('hard limit raised')
print(json.dumps({{'file_limit':{limit},'verification':{verification},'passed':True}}))
"""
        code, output = worker._sandbox_run(
            workspace,
            [sys.executable, "-I", "-c", probe],
            time.monotonic() + 10,
            verification=verification,
        )
        if code:
            raise LifecycleError("qualification_scratch_boundary_failed")
        evidence.append(json.loads(output))
    return evidence


def run(source: Path, sha: str, scratch: Path, retained: Path, *, local: bool) -> dict:
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise LifecycleError("qualification_source_invalid")
    # Never allow a diagnostic to share a production task/artifact directory.
    if scratch.resolve().is_relative_to(Path("/var/lib")) or scratch.exists():
        raise LifecycleError("qualification_requires_new_disposable_directory")
    identity = inspect_identity(local)
    scratch.mkdir(mode=0o700)
    worker = BoundedDevelopmentWorker(
        source, worktree_root=scratch, provider_call=forbidden_provider
    )
    if worker._run_git("rev-parse", "HEAD", cwd=source) != sha or worker._run_git(
        "status", "--porcelain", cwd=source
    ):
        raise LifecycleError("qualification_source_dirty")
    edits = retained_edits(retained, sha)
    task = SimpleNamespace(
        source_sha=sha, allowed_paths=PATHS, approval_version=3, profile="python-v1"
    )
    report = {
        "version": 1,
        "source_sha": sha,
        "identity": identity,
        "paid_calls": 0,
        "approvals_submitted": 0,
        "production_mutations": 0,
        "runs": {},
        "verifier_sha256": digest(
            Path(__file__).with_name("supervised_development_worker.py").read_bytes()
        ),
        "retained_evidence_sha256": digest(retained.read_bytes()),
    }
    report_path = scratch / "qualification.json"

    def save():
        report_path.write_text(json.dumps(report, indent=2, sort_keys=True))
        report_path.chmod(0o600)

    save()
    for name in ("unchanged", "retained_candidate", "known_defect"):
        workspace = scratch / name
        entry = report["runs"][name] = {}
        try:
            worker._run_git(
                "clone",
                "--no-local",
                "--no-hardlinks",
                "--no-checkout",
                str(source),
                str(workspace),
                cwd=scratch,
            )
            worker._run_git("checkout", "--detach", sha, cwd=workspace)
            if name == "retained_candidate":
                for relative, contents in edits.items():
                    (workspace / relative).write_text(contents)
            elif name == "known_defect":
                # Disposable negative control. Keep every original test intact.
                target = workspace / PATHS[0]
                original = target.read_text()
                needle = "return result, tuple(applied)"
                if original.count(needle) != 1:
                    raise LifecycleError("qualification_negative_fixture_drift")
                target.write_text(original.replace(needle, "return text, ()"))
            started = time.monotonic()
            entry["tests"] = worker._verify(
                workspace, task, started + 120, baseline=name == "unchanged"
            )
            entry["duration_ms"] = int((time.monotonic() - started) * 1000)
            if name == "unchanged":
                entry["independent_review"] = independent_baseline(
                    workspace, worker, sha, entry["tests"]
                )
                report["scratch_boundaries"] = scratch_boundary_proof(worker, workspace)
            elif entry["tests"]["passed"]:
                reviewer = TrustedReviewRunner(workspace, base_sha=sha, allowed_paths=PATHS)
                names, patch = reviewer._scope()
                receipt = {
                    "version": 2,
                    "base_sha": sha,
                    "diff_sha256": digest(patch),
                    "changed_files": names,
                    "sandbox": "bubblewrap-read-only-v1",
                    "checks": entry["tests"]["checks"],
                }
                encoded = json.dumps(receipt, sort_keys=True, separators=(",", ":")).encode()
                with verification_receipt(workspace).open("xb") as stream:
                    stream.write(encoded)
                verification_receipt(workspace).chmod(0o600)
                evidence = {
                    "proposal": "Offline replay only; not an authorized result or publication.",
                    "diff_sha256": receipt["diff_sha256"],
                    "changed_files": names,
                    "tests": entry["tests"],
                    "security": {"passed": True},
                    "verification_receipt_sha256": digest(encoded),
                }
                entry["independent_review"] = TrustedReviewRunner(
                    workspace, base_sha=sha, allowed_paths=PATHS
                ).review(task, evidence)

        except Exception as error:
            entry["error"] = {"type": type(error).__name__, "message": str(error)[:2000]}
            output = getattr(error, "output", None)
            if output:
                entry["output_excerpt"] = str(output)[-8192:]
        finally:
            save()
        try:
            code, output = worker._sandbox_run(
                workspace, [sys.executable, "-I", "-c", EDGE_PROBE], time.monotonic() + 15
            )
            if code:
                raise LifecycleError("qualification_edge_probe_failed")
            entry["speech_examples"] = json.loads(output)
        except Exception as error:
            entry["edge_probe_error"] = str(error)[:1000]
        save()
    original = report["runs"]["unchanged"].get("speech_examples", {})
    candidate = report["runs"]["retained_candidate"].get("speech_examples", {})
    report["retained_regressions"] = [
        name
        for name in ("quoted", "hyphen", "whole_word", "multiword")
        if original.get(name) == "The lounge is quiet" and candidate.get(name) != original[name]
    ]
    retained_run = report["runs"]["retained_candidate"]
    retained_run["semantic_review"] = {
        "passed": not report["retained_regressions"] and bool(original) and bool(candidate),
        "regressions": report["retained_regressions"],
        "authority": "offline qualification only; no result handoff or approval",
    }
    report["retained_candidate_rejected"] = bool(report["retained_regressions"])
    negative = report["runs"]["known_defect"].get("tests", {})
    report["negative_control_rejected"] = (
        negative.get("passed") is False
        and negative.get("error") == "tests_failed"
        and bool(negative.get("checks"))
        and negative["checks"][0].get("returncode") == 1
        and negative["checks"][0].get("test_counts", {}).get("failed", 0) > 0
    )
    report["environment_qualified"] = (
        not local
        and all(
            report["runs"][name].get("independent_review", {}).get("verified") is True
            and "error" not in report["runs"][name]
            for name in ("unchanged", "retained_candidate")
        )
        and report["retained_candidate_rejected"]
        and report["negative_control_rejected"]
    )
    report["candidate_approved"] = False
    save()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--source-sha", required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--retained-evidence", type=Path, required=True)
    parser.add_argument("--local-rehearsal", action="store_true")
    args = parser.parse_args()
    result = run(
        args.source,
        args.source_sha,
        args.scratch,
        args.retained_evidence,
        local=args.local_rehearsal,
    )
    print(json.dumps(result, sort_keys=True))
    return 0 if result["environment_qualified"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
