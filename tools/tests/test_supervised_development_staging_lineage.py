"""Real offline Git transfers. Only temporary repositories and test files."""

import json
import subprocess

import pytest

from tools import supervised_development_staging_lineage as lineage
from tools import supervised_development_staging_prepare as prepare
from tools.supervised_development_controller import LifecycleError


def git(root, *args):
    return subprocess.check_output(
        ["git", "-C", str(root), *args],
        text=True,
        env={
            "HOME": "/nonexistent",
            "PATH": "/usr/bin:/bin",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_ALLOW_PROTOCOL": "file",
        },
    ).strip()


def commit(root, name):
    git(root, "add", ".")
    git(
        root,
        "-c",
        "user.name=Fixture",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        name,
    )
    return git(root, "rev-parse", "HEAD")


@pytest.fixture
def public_source(tmp_path, monkeypatch):
    source = tmp_path / "public"
    source.mkdir()
    git(source, "init", "-q", "-b", "jarvis/unified-production")
    (source / "unrelated").write_text("omitted")
    old = commit(source, "unrelated history")
    (source / "unrelated").unlink()
    files = [f"file{i}.java" for i in range(6)]
    for path in files:
        (source / path).write_text(path)
    reference = commit(source, "protected reference")
    (source / "tools").mkdir()
    (source / "docs").mkdir()
    (source / "tools/verify_product_baseline.py").write_text(
        "import subprocess, sys\nassert sys.argv[1:] == ['--skip-ref']\n"
        f"for path in {files!r}:\n    assert subprocess.check_output(['git','show','{reference}:'+path]).decode()==path\n"
    )
    (source / "docs/JARVIS_PRODUCT_BASELINE.json").write_text(
        json.dumps({"release_assertions": {"exact_source": {"commit": reference, "files": files}}})
    )
    head = commit(source, "reviewed")
    monkeypatch.setattr(lineage, "REFERENCE", reference)
    monkeypatch.setattr(lineage, "CANONICAL_SOURCE", head)
    monkeypatch.setattr(prepare, "CANONICAL_SOURCE", head)
    monkeypatch.setattr(prepare, "PRODUCTION_REPOSITORY", source.as_uri())
    monkeypatch.setattr(prepare, "ROOT", source)
    return source, old, reference, head


def test_single_commit_is_insufficient_even_with_skip_ref(public_source, tmp_path):
    source, _, reference, _ = public_source
    dest = tmp_path / "old"
    git(tmp_path, "clone", "-q", "--depth=1", "--no-tags", source.as_uri(), str(dest))
    git(dest, "remote", "remove", "origin")
    with pytest.raises(ValueError, match="baseline_refs"):
        lineage.verify_lineage(dest)
    with pytest.raises(subprocess.CalledProcessError):
        git(dest, "show", reference + ":file0.java")


def test_pinned_reference_survives_both_hops_only(public_source, tmp_path):
    _, old, ref, head = public_source
    dest = tmp_path / "media"
    prepare.prepare_snapshot(dest)
    for step in ("sealed", "worker"):
        clone = tmp_path / step
        git(tmp_path, "clone", "-q", "--no-local", "--no-hardlinks", str(dest), str(clone))
        git(clone, "remote", "remove", "origin")
        git(clone, "checkout", "-q", "--detach", head)
        lineage.verify_lineage(clone)
        assert set(git(clone, "rev-list", "--all").splitlines()) == {head, ref}
        with pytest.raises(subprocess.CalledProcessError):
            git(clone, "cat-file", "-t", old)
        dest = clone


@pytest.mark.parametrize(
    "fault", ["wrong_ref", "missing", "extra", "remote", "file", "manifest", "lineage"]
)
def test_tampered_snapshot_fails_before_grant(public_source, tmp_path, monkeypatch, fault):
    source, _, reference, head = public_source
    dest = tmp_path / "snapshot"
    prepare.prepare_snapshot(dest)
    if fault == "wrong_ref":
        git(dest, "update-ref", lineage.BASELINE_TAG, head)
    elif fault == "missing":
        git(dest, "update-ref", "-d", lineage.BASELINE_TAG)
    elif fault == "extra":
        git(dest, "update-ref", "refs/tags/extra", reference)
    elif fault == "remote":
        git(dest, "remote", "add", "origin", source.as_uri())
    elif fault == "file":
        (dest / "file1.java").write_text("changed")
    elif fault == "manifest":
        (dest / "docs/JARVIS_PRODUCT_BASELINE.json").write_text("{}")
    else:
        monkeypatch.setattr(lineage, "REFERENCE", head)
    with pytest.raises((ValueError, LifecycleError)):
        lineage.verify_lineage(dest)
