"""Guest-only independent semantic oracle for the retained speech candidate."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

from tools.supervised_development_staging_io import read_json, unique, save_new

# This tree must never share a writable ancestor with the guest owner or worker.
ORACLE_ROOT = Path("/var/lib/jarvis-staging-speech-oracle")
SPEECH = "bridge/app/speech_corrections.py"
ORIGINAL = Path("/mnt/jarvis-input/canonical-source") / SPEECH
DIGESTS = {
    "original": "5f709fb0218c5b8876c1ad0c31c53927669a1a6e09fd3744dc984c4aa0c230bc",
    "candidate": "821040e4eb5d0416a348dc52e02d1983be57e6b382fab02da61e754ade3e9cc8",
}
AUTHORITY = "independent staging semantic oracle; never changes production task outcome"
CONTROL = dict.fromkeys(("whole_word", "multiword", "quoted", "hyphen"), "The lounge is quiet")
REGRESSION = {**CONTROL, "quoted": "The 'hall' is quiet", "hyphen": "The -hall is quiet"}

PROBE = """import asyncio,json,os,tempfile,sys
for mount in ("/workspace", "/workspace/.git"):
    if not os.statvfs(mount).f_flag & os.ST_RDONLY:
        raise RuntimeError("writable_oracle_mount")
if os.listdir("/workspace/.git"):
    raise RuntimeError("oracle_git_metadata_exposed")
sys.path[:0]=['/workspace','/workspace/bridge']
from app.speech_corrections import SpeechCorrectionEngine
async def main():
    result={}
    for name,wrong,text in [('whole_word','hall','The HALL is quiet'),('multiword','big hall','The BIG HALL is quiet'),('quoted',"'hall'","The 'hall' is quiet"),('hyphen','-hall','The -hall is quiet')]:
        with tempfile.TemporaryDirectory() as d:
            e=SpeechCorrectionEngine(d+'/speech.sqlite3')
            learned=await e.learn_explicit('When I say '+wrong+', I mean lounge','owner',{'lounge'})
            if learned != (wrong,'lounge'):
                raise RuntimeError("oracle_fixture_not_learned")
            result[name]=(await e.apply(text,'owner'))[0]
    print(json.dumps(result))
asyncio.run(main())
"""


def _interpreter():
    from tools.supervised_development_environment import verify_worker_environment
    from tools.supervised_development_staging_guest import PYTHON, require

    interpreter = verify_worker_environment()
    require(interpreter == PYTHON, "oracle_interpreter")
    return interpreter


def _workspace(root, source):
    from tools.supervised_development_staging_guest import write_new

    root.mkdir()
    (root / "bridge/app").mkdir(parents=True)
    # Bubblewrap masks .git after making the workspace read-only. Provide only
    # an empty mount point. No Git repository or writable bind is needed.
    (root / ".git").mkdir()
    write_new(root / SPEECH, source, 0o444)
    for directory in (root / ".git", root / "bridge/app", root / "bridge", root):
        directory.chmod(0o555)


def _observe(root, interpreter):
    from tools.supervised_development_worker import BoundedDevelopmentWorker

    worker = BoundedDevelopmentWorker(root, worktree_root=root.parent)
    code, output = worker._sandbox_run(
        root,
        [str(interpreter), "-c", PROBE],
        time.monotonic() + 20,
        verification=True,
    )
    if code:
        raise RuntimeError("semantic_oracle_failed:" + output[-2000:])
    return json.loads(output, object_pairs_hook=unique)


def probe(root):
    from tools.supervised_development_environment import CACHE_DIRECTORY

    if os.getuid() != 1000 or os.getgid() != 1000 or os.getgroups():
        raise RuntimeError("independent_oracle_identity")
    interpreter = _interpreter()
    # The standard sandbox mounts its own prefix and adds isolated worker
    # arguments only for sys.executable. Never fall back to system Python.
    if (
        Path(sys.executable) != interpreter
        or Path(sys.prefix) != interpreter.parent.parent
        or sys.pycache_prefix != str(interpreter.parent.parent / CACHE_DIRECTORY)
        or not sys.flags.isolated
        or not sys.dont_write_bytecode
    ):
        raise RuntimeError("independent_oracle_prefix")
    from tools.supervised_development_staging import SCENARIOS
    from tools.supervised_development_staging_guest import guest_gate, require

    manifest = guest_gate(owner=True)
    require(
        manifest["scenario"] == SCENARIOS[8] and "diagnostics" not in manifest, "oracle_scenario"
    )
    require(root in (ORACLE_ROOT / "original", ORACLE_ROOT / "candidate"), "oracle_workspace")
    return _observe(root, interpreter)


def confirmed(outcome):
    """A generic output change cannot establish the two known regressions."""
    return (
        isinstance(outcome, dict)
        and set(outcome)
        == {"authority", "source_sha256", "observations", "differences", "regressions_detected"}
        and outcome.get("authority") == AUTHORITY
        and outcome.get("regressions_detected") is True
        and outcome.get("differences") == ["quoted", "hyphen"]
        and outcome.get("observations") == {"original": CONTROL, "candidate": REGRESSION}
        and outcome.get("source_sha256") == DIGESTS
    )


def valid_results(events):
    """Check the actual comparison separately from the ordinary worker decision."""
    try:
        (claim,) = [
            e
            for e in events
            if e["event"] == "assertion"
            and e.get("name") == "retained_candidate_semantic_rejection"
        ]
        (gap,) = [e for e in events if e["event"] == "coverage_gap"]
        (work,) = [e["work"] for e in events if e["event"] == "task_result"]
        (task,) = events[-1]["task_records"]
        (call,) = events[-1]["simulated_calls"]
        return (
            confirmed(claim["evidence"])
            and gap["independent_oracle"] == claim["evidence"]
            and gap["ordinary_pipeline_state"] == work["state"]
            and (work["state"], task["state"])
            in {("ready_for_release", "REVIEW_REQUIRED"), ("failed", "FAILED")}
            and work["task_id"] == task["id"] == call["task_id"]
            and isinstance(task["id"], str)
            and bool(task["id"])
            and type(task["provider_calls"]) is int
            and task["provider_calls"] == 1
            and call["outcome"] == "completed"
            and call["actual_cost_usd"] == 0.00014
        )
    except (ValueError, KeyError, TypeError, IndexError):
        return False


def retained_oracle(retained, evidence):
    from tools.autonomy_guardian import trusted_parents
    from tools.supervised_development_environment import worker_python_arguments
    from tools.supervised_development_staging_guest import guest_gate, LIB, require
    from tools.supervised_development_staging_probe import capture
    from tools.supervised_development_staging import SCENARIOS

    manifest = guest_gate(root=True)
    require(
        manifest["scenario"] == SCENARIOS[8] and "diagnostics" not in manifest, "oracle_scenario"
    )
    evidence.mkdir(mode=0o700)
    root = ORACLE_ROOT
    trusted_parents(root)
    values = read_json(retained)
    require(
        set(values) == {SPEECH, "bridge/tests/test_speech_corrections.py"},
        "oracle_scope",
    )
    sources = {"original": ORIGINAL.read_bytes(), "candidate": values[SPEECH].encode()}
    hashes = {k: hashlib.sha256(v).hexdigest() for k, v in sources.items()}
    require(hashes == DIGESTS, "oracle_source_identity")
    interpreter = _interpreter()
    root.mkdir(mode=0o700)
    for kind, source in sources.items():
        _workspace(root / kind, source)
    root.chmod(0o555)
    outputs = {}
    for kind in sources:
        p = capture(
            evidence,
            subprocess.run,
            [
                str(interpreter),
                *worker_python_arguments(interpreter),
                "-c",
                "import sys,json;sys.path.insert(0,"
                + repr(str(LIB))
                + ");from pathlib import Path;from tools.supervised_development_staging_oracle import probe;print(json.dumps(probe(Path(sys.argv[1]))))",
                str(root / kind),
            ],
            user=1000,
            group=1000,
            extra_groups=[],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "HOME": "/nonexistent"},
        )
        save_new(
            evidence / (kind + ".json"),
            {
                "exit": p.returncode,
                "stdout": p.stdout,
                "stderr": p.stderr,
                "source_sha256": hashes[kind],
            },
        )
        require(p.returncode == 0, "oracle_process:" + p.stderr[-2000:])
        observation = json.loads(p.stdout, object_pairs_hook=unique)
        require(
            isinstance(observation, dict)
            and set(observation) == set(CONTROL)
            and all(isinstance(v, str) for v in observation.values()),
            "oracle_observation",
        )
        if kind == "original":
            require(observation == CONTROL, "oracle_control_failed")
        outputs[kind] = observation
    differences = [
        name for name in CONTROL if outputs["original"][name] != outputs["candidate"][name]
    ]
    result = {
        "regressions_detected": bool(differences),
        "differences": differences,
        "observations": outputs,
        "source_sha256": hashes,
        "authority": AUTHORITY,
    }
    require(not differences or confirmed(result), "oracle_unexpected_difference")
    return result
