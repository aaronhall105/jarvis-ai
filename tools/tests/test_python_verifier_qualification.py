"""Qualification cannot turn a local rehearsal or partial checks into readiness."""

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from tools import supervised_development_qualification as qualification
from tools.supervised_development_controller import LifecycleError
from tools.supervised_development_worker import CHECK_NAMES


def retained(tmp_path):
    source = "a" * 40
    files = {
        path: {"text": "sample", "sha256": hashlib.sha256(b"sample").hexdigest()}
        for path in qualification.PATHS
    }
    report = {
        "task_id": qualification.FAILED_TASK,
        "sections": {
            "owner_approval": {"ok": True, "evidence": {"signed_terms": {"source_sha": source}}},
            "retained_workspaces": {"evidence": [{"files": files}]},
        },
    }
    path = tmp_path / "retained.json"
    path.write_text(json.dumps(report))
    return path, report, source


@pytest.mark.parametrize("attack", ["source", "task", "hash", "scope", "symlink"])
def test_retained_replay_rejects_changed_evidence(tmp_path, attack):
    path, report, source = retained(tmp_path)
    if attack == "source":
        source = "b" * 40
    elif attack == "task":
        report["task_id"] = "unrelated-task"
    elif attack == "hash":
        report["sections"]["retained_workspaces"]["evidence"][0]["files"][qualification.PATHS[0]][
            "text"
        ] = "changed"
    elif attack == "scope":
        report["sections"]["retained_workspaces"]["evidence"][0]["files"][
            "tools/autonomy_guardian.py"
        ] = {"text": "bad"}
    path.write_text(json.dumps(report))
    if attack == "symlink":
        link = tmp_path / "symlink"
        link.symlink_to(path)
        path = link
    with pytest.raises(LifecycleError):
        qualification.retained_edits(path, source)


def test_production_qualification_requires_actual_worker_identity(monkeypatch):
    monkeypatch.setattr(qualification.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=995))
    monkeypatch.setattr(qualification.os, "getuid", lambda: 1000)
    with pytest.raises(LifecycleError, match="worker_identity"):
        qualification.inspect_identity(False)
    assert qualification.inspect_identity(True)["local_rehearsal"] is True


def test_readiness_requires_actual_sealed_python_and_resource_limits(monkeypatch):
    monkeypatch.setattr(qualification.pwd, "getpwnam", lambda name: SimpleNamespace(pw_uid=995))
    monkeypatch.setattr(qualification.os, "getuid", lambda: 995)
    monkeypatch.setattr(
        qualification, "verify_worker_environment", lambda: Path("/not/the/interpreter")
    )
    with pytest.raises(LifecycleError, match="sealed_interpreter"):
        qualification.inspect_identity(False)
    monkeypatch.setattr(
        qualification, "verify_worker_environment", lambda: Path(qualification.sys.executable)
    )

    def deny():
        raise LifecycleError("resource_restrictions_mismatch")

    monkeypatch.setattr(qualification, "qualified_resource_limits", deny)
    with pytest.raises(LifecycleError, match="resource_restrictions"):
        qualification.inspect_identity(False)


@pytest.mark.parametrize("attack", ["failed", "missing", "inflated", "coverage", "source", "dirty"])
def test_independent_baseline_rejects_incomplete_or_mismatched_proof(tmp_path, attack):
    sha = "a" * 40
    target = "bridge/tests/test_speech_corrections.py"
    checks = [
        {"name": name, "returncode": 0, "output_sha256": "b" * 64, "command": ["verifier", target]}
        for name in CHECK_NAMES
    ]
    checks[0]["test_counts"] = {"collected": 7, "executed": 7, "failed": 0}
    tests = {"passed": True, "checks": checks}
    source = sha
    dirty = ""
    if attack == "failed":
        checks[0]["returncode"] = 2
    elif attack == "missing":
        checks.pop()
    elif attack == "inflated":
        checks[0]["test_counts"]["executed"] = 8
    elif attack == "coverage":
        checks[0]["command"] = ["verifier", "unrelated.py"]
    elif attack == "source":
        source = "c" * 40
    elif attack == "dirty":
        dirty = " M modified.py"
    worker = SimpleNamespace(
        _run_git=lambda *args, **kw: source if args[0] == "rev-parse" else dirty,
        _test_targets=lambda *args: [target],
    )
    with pytest.raises(LifecycleError):
        qualification.independent_baseline(tmp_path, worker, sha, tests)
