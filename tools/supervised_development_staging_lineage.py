"""Pinned public product ancestry for isolated staging. No network lookup."""

from pathlib import Path

from tools.supervised_development_staging import CANONICAL_SOURCE
from tools.supervised_development_staging_io import read_json

REFERENCE = "f708d9564fbe14f797cbbae3c205d270f4cd5fc4"
BASELINE_TAG = "refs/tags/jarvis-staging-baseline"
CANONICAL_BRANCH = "refs/heads/jarvis/unified-production"


def verify_lineage(tree: Path) -> None:
    """Check the actual Git objects used by the unchanged product verifier."""
    from tools.supervised_development_runtime import _trusted_source_git as git
    from tools.supervised_development_runtime import _trusted_source_git_bytes as blob

    refs = git(tree, "for-each-ref", "--format=%(objectname) %(refname)").splitlines()
    if (
        git(tree, "rev-parse", "HEAD") != CANONICAL_SOURCE
        or sorted(refs)
        != sorted([f"{CANONICAL_SOURCE} {CANONICAL_BRANCH}", f"{REFERENCE} {BASELINE_TAG}"])
        or sorted(git(tree, "rev-list", "--all").splitlines())
        != sorted([CANONICAL_SOURCE, REFERENCE])
        or git(tree, "remote")
    ):
        raise ValueError("staging_baseline_refs")
    manifest = "docs/JARVIS_PRODUCT_BASELINE.json"
    if (tree / manifest).read_bytes() != blob(tree, "show", f"{CANONICAL_SOURCE}:{manifest}"):
        raise ValueError("staging_baseline_manifest")
    exact = read_json(tree / manifest)["release_assertions"]["exact_source"]
    paths = exact["files"]
    if exact["commit"] != REFERENCE or len(paths) != 6 or len(set(paths)) != 6:
        raise ValueError("staging_baseline_reference")
    for path in paths:
        if blob(tree, "show", f"{REFERENCE}:{path}") != (tree / path).read_bytes():
            raise ValueError("staging_baseline_file:" + path)
