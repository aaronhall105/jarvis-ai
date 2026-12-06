"""Sealed mobile readiness fails closed before any coding/model transport."""

import hashlib
import json
import os
from pathlib import Path

import pytest

from tools.supervised_development_controller import LifecycleError
from tools.supervised_development_mobile import SealedMobileVerifier, RESOURCE_LIMITS
from tools.supervised_development_profiles import CHECKS


@pytest.fixture
def bundle(tmp_path):
    root = tmp_path / "bundle"
    root.mkdir()
    for directory in ("cache", "assets", "jniLibs", "libs", "robolectric"):
        (root / directory).mkdir()
    for name in (
        "gradle/bin/gradle",
        "jdk/bin/java",
        "sdk/build-tools/36.0.0/apksigner",
        "sdk/build-tools/36.0.0/aapt2",
    ):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"fixture, never executed")
    manifest = {
        "version": 3,
        "files": {},
        "qualification": {
            "source_sha": "a" * 40,
            "passed": True,
            "duration_ms": 60000,
            "checks": list(CHECKS["android-presentation-v1"]),
            "profiles": ["android-presentation-v1", "watch-presentation-v1"],
            "review_sha256": "b" * 64,
            "resources": RESOURCE_LIMITS,
        },
    }

    def seal():
        files = {}
        for path in root.rglob("*"):
            if path.name == "environment.json":
                continue
            if path.is_file():
                files[path.relative_to(root).as_posix()] = hashlib.sha256(
                    path.read_bytes()
                ).hexdigest()
            path.chmod(path.stat().st_mode & ~0o222)
        manifest["files"] = files
        target = root / "environment.json"
        if target.exists():
            target.chmod(0o600)
        root.chmod(0o700)
        target.write_text(json.dumps(manifest))
        target.chmod(0o400)
        root.chmod(0o500)

    seal()
    yield (
        root,
        manifest,
        seal,
        SealedMobileVerifier(root, owner_uid=os.getuid(), check_parents=False),
    )
    for p in [root, *root.rglob("*")]:
        p.chmod(p.stat().st_mode | 0o700)


def test_sealed_qualification_is_source_and_deadline_bound(bundle):
    root, manifest, seal, verifier = bundle
    assert len(verifier.preflight("a" * 40, 120)) == 64
    with pytest.raises(LifecycleError, match="unqualified"):
        verifier.preflight("b" * 40, 120)
    with pytest.raises(LifecycleError, match="unqualified"):
        verifier.preflight("a" * 40, 60)
    manifest["qualification"]["passed"] = False
    seal()
    with pytest.raises(LifecycleError, match="unqualified"):
        verifier.preflight("a" * 40, 120)


def test_incomplete_tooling_or_unknown_qualification_never_means_ready(bundle):
    root, manifest, seal, verifier = bundle
    manifest["qualification"]["checks"] = ["phone_tests"]
    seal()
    with pytest.raises(LifecycleError, match="unqualified"):
        verifier.preflight()


def test_tool_drift_and_writable_tooling_are_rejected(bundle):
    root, manifest, seal, verifier = bundle
    tool = root / "jdk/bin/java"
    tool.chmod(0o600)
    with pytest.raises(LifecycleError, match="unsealed"):
        verifier.preflight()
    tool.write_bytes(b"changed executable")
    tool.chmod(0o400)
    with pytest.raises(LifecycleError, match="drift"):
        verifier.preflight()


def test_keys_and_external_links_cannot_enter_tool_bundle(bundle, tmp_path):
    root, manifest, seal, verifier = bundle
    root.chmod(0o700)
    (root / "production.keystore").write_bytes(b"not a key")
    seal()
    with pytest.raises(LifecycleError, match="private_configuration"):
        verifier.preflight()
    root.chmod(0o700)
    (root / "production.keystore").unlink()
    outside = tmp_path / "outside"
    outside.write_bytes(b"outside")
    (root / "escape").symlink_to(outside)
    root.chmod(0o500)
    with pytest.raises(LifecycleError, match="link_escape"):
        verifier.preflight()


def test_missing_production_bundle_is_not_a_download_or_install_request(tmp_path):
    verifier = SealedMobileVerifier(
        tmp_path / "missing", owner_uid=os.getuid(), check_parents=False
    )
    with pytest.raises(LifecycleError, match="unavailable"):
        verifier.preflight()


def test_unqualified_mobile_profile_cannot_reserve_or_call_provider(bundle, tmp_path):
    from unittest.mock import Mock
    from tools.supervised_development_worker import BoundedDevelopmentWorker
    from tools.tests.test_supervised_development_worker import _repo, _task, RecordingLedger

    root, manifest, seal, verifier = bundle
    manifest["qualification"]["passed"] = False
    seal()
    source, sha = _repo(tmp_path)
    task = _task(sha)
    task.approval_version = 3
    task.profile = "watch-presentation-v1"
    task.allowed_paths = ("android/jarvis-voice-client/wear/src/main/res/values/strings.xml",)
    task.max_input_tokens = 32768
    task.max_output_tokens = 8192
    provider = Mock(side_effect=AssertionError("must not call"))
    worker = BoundedDevelopmentWorker(
        source, worktree_root=tmp_path / "work", provider_call=provider, mobile_verifier=verifier
    )
    ledger = RecordingLedger()
    with pytest.raises(LifecycleError, match="unqualified"):
        worker.run(task, call_ledger=ledger)
    provider.assert_not_called()
    assert ledger.calls == {}


@pytest.mark.parametrize(
    "field,value",
    [
        ("memory.max", "max"),
        ("memory.max", "536870912"),
        ("memory.swap.max", "max"),
        ("pids.max", "32"),
        ("cpu.max", "100000 100000"),
    ],
)
def test_production_resources_must_match_qualified_envelope(tmp_path, monkeypatch, field, value):
    import tools.supervised_development_mobile as mobile

    root = tmp_path / "cgroup"
    unit = root / "unit"
    unit.mkdir(parents=True)
    for name, content in {
        "memory.max": "4294967296",
        "memory.swap.max": "0",
        "pids.max": "512",
        "cpu.max": "400000 100000",
    }.items():
        (unit / name).write_text(content)
    proc = tmp_path / "self-cgroup"
    proc.write_text("0::/unit\n")
    original = Path
    monkeypatch.setattr(
        mobile,
        "Path",
        lambda path: (
            proc
            if path == "/proc/self/cgroup"
            else root
            if path == "/sys/fs/cgroup"
            else original(path)
        ),
    )
    assert mobile.qualified_resource_limits() == mobile.RESOURCE_LIMITS
    (unit / field).write_text(value)
    with pytest.raises(LifecycleError, match="resources_unqualified"):
        mobile.qualified_resource_limits()
