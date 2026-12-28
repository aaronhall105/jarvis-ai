"""No Docker calls or access to production. Exercise the shell preflight with fixtures."""

from pathlib import Path
import subprocess

SCRIPT = Path(__file__).resolve().parents[1] / "check_compose_baseline.sh"


def test_preflight_stops_on_drift_in_either_service(tmp_path):
    # Run the entire separate operator command against a disposable Docker shim.
    shim = tmp_path / "docker"
    shim.write_text(
        """#!/bin/bash
set -eu
service="${!#}"
case "$1" in
  inspect) printf '%064d\n' 1 ;;
  compose)
    [[ "$*" == *"config --hash $service" ]] || exit 90
    number=1
    if [[ "$DRIFT" == "$service" ]]; then number=2; fi
    printf '%s %064d\n' "$service" "$number"
    ;;
  *) exit 91 ;;
esac
"""
    )
    shim.chmod(0o700)
    for drift in ("none", "jarvis-core", "jarvis-speaker-verifier"):
        result = subprocess.run(
            ["bash", str(SCRIPT), str(tmp_path)],
            env={"PATH": f"{tmp_path}:/usr/bin:/bin", "DRIFT": drift},
            capture_output=True,
        )
        assert (result.returncode == 0) == (drift == "none")
        if drift != "none":
            assert drift.encode() in result.stderr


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
