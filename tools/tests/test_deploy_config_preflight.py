"""No Docker calls or access to production. Exercise the shell preflight with fixtures."""

from pathlib import Path
import subprocess

SCRIPT = Path(__file__).resolve().parents[1] / "deploy_unified_core.sh"


def test_preflight_protects_both_build_and_apply():
    script = SCRIPT.read_text().split('cd "$ROOT"', 1)[1]
    assert script.index("verify_compose_baseline") < script.index("verify_container_databases")
    assert script.rindex("docker build") < script.rindex("verify_compose_baseline")
    assert script.rindex("verify_compose_baseline") < script.index("  up -d")


def test_preflight_validates_service_identity():
    source = SCRIPT.read_text()
    body = source[source.index("verify_compose_baseline() {") :].split("\n}", 1)[0] + "\n}"
    fixture = """
set -euo pipefail
LIVE_ROOT=/fixture
docker() {
    if [[ $1 == inspect ]]; then
        echo "$LIVE"
    elif [[ $1 == compose && "$*" == *"config --hash jarvis-core"* ]]; then
        [[ "$PLANNED" != fail ]] || return 3
        echo "$PLANNED"
    else
        return 1
    fi
}
"""
    live = "a" * 64
    for stored, wanted, ok in [
        (live, "jarvis-core " + live, True),
        (live, "jarvis-core " + "b" * 64, False),
        (live, "jarvis-other " + live, False),
        ("", "", False),
        ("missing", "jarvis-core missing", False),
        (live, "fail", False),
    ]:
        check = subprocess.run(
            ["bash", "-c", fixture + body + "\nverify_compose_baseline jarvis-core"],
            env={"LIVE": stored, "PLANNED": wanted},
            capture_output=True,
        )
        assert (check.returncode == 0) == ok
        assert live.encode() not in check.stderr
