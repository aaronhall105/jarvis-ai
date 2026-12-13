"""Bounded staging artifacts and evidence. No installation or execution authority."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
from pathlib import Path, PurePosixPath
import stat
import tarfile
import termios
from typing import Any

MAX_FRAME = 1_048_576
MAX_STREAM = 32 * MAX_FRAME
PREFIX = b"JARVIS_STAGING_V1 "


def encoded(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()


def sha_file(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def unique(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError("duplicate_json_key")
        value[key] = item
    return value


def read_json(path: Path, limit: int = MAX_FRAME):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC)
    with os.fdopen(fd, "rb") as stream:
        meta = os.fstat(stream.fileno())
        if not stat.S_ISREG(meta.st_mode) or meta.st_nlink != 1 or meta.st_size > limit:
            raise ValueError("unsafe_json_file")
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("oversized_json")
    return json.loads(raw, object_pairs_hook=unique)


def save_new(path: Path, value: Any, mode=0o600):
    raw = encoded(value) + b"\n"
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    with os.fdopen(fd, "wb") as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    fd = os.open(path.parent.resolve(strict=True), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def relative(name: str) -> PurePosixPath:
    p = PurePosixPath(name)
    if (
        not name
        or p.is_absolute()
        or any(x in ("", ".", "..") for x in name.split("/"))
        or "\\" in name
    ):
        raise ValueError("unsafe_relative_path")
    return p


def inventory(root: Path) -> dict:
    """Files and internal symlinks only; never follow a directory link."""
    items: dict[str, dict[str, Any]] = {}
    for p in sorted(root.rglob("*")):
        name = p.relative_to(root).as_posix()
        m = p.lstat()
        if p.is_symlink():
            if not p.resolve(strict=True).is_relative_to(root.resolve()):
                raise ValueError("asset_symlink_escape")
            items[name] = {"link": os.readlink(p)}
        elif p.is_dir():
            items[name] = {"directory": True, "mode": stat.S_IMODE(m.st_mode)}
        elif p.is_file() and m.st_nlink == 1:
            items[name] = {
                "sha256": sha_file(p),
                "mode": stat.S_IMODE(m.st_mode),
                "size": m.st_size,
            }
        else:
            raise ValueError("unsafe_asset_type")
    return items


def pack_tree(root: Path, archive: Path) -> dict:
    before = inventory(root)
    with tarfile.open(archive, "x") as output:
        for name, item in before.items():
            path = root / name
            info = tarfile.TarInfo(name)
            info.uid = info.gid = 0
            info.mtime = 0
            info.mode = item.get("mode", 0o777)
            if "link" in item:
                info.type, info.linkname = tarfile.SYMTYPE, item["link"]
                output.addfile(info)
            elif item.get("directory"):
                info.type = tarfile.DIRTYPE
                output.addfile(info)
            else:
                info.size = item["size"]
                with path.open("rb") as stream:
                    output.addfile(info, stream)
    if inventory(root) != before:
        raise ValueError("source_changed_during_pack")
    return {
        "sha256": sha_file(archive),
        "files": before,
        "root_mode": stat.S_IMODE(root.stat().st_mode),
    }


def unpack_tree(archive: Path, destination: Path, expected: dict):
    """Verify a pinned, bounded tree into a new directory. Links are created last."""
    if destination.exists() or destination.is_symlink():
        raise ValueError("destination_exists")
    if sha_file(archive) != expected["sha256"]:
        raise ValueError("archive_digest")
    entries = expected["files"]
    if not 0 < len(entries) <= 100_000:
        raise ValueError("archive_inventory_bound")
    for name in entries:
        relative(name)
        for parent in PurePosixPath(name).parents:
            if str(parent) != "." and "link" in entries.get(str(parent), {}):
                raise ValueError("archive_link_parent")
    destination.mkdir(mode=0o700, parents=True)
    seen, links, modes = set(), [], []
    total = 0
    with tarfile.open(archive, "r:") as source:
        for member in source:
            name = member.name
            relative(name)
            if name in seen or name not in entries:
                raise ValueError("archive_inventory_mismatch")
            seen.add(name)
            item = entries[name]
            path = destination / name
            path.parent.mkdir(mode=0o755, parents=True, exist_ok=True)
            if member.isdir() and item.get("directory"):
                path.mkdir(mode=0o755, exist_ok=True)
                modes.append((path, item["mode"]))
            elif member.issym() and item.get("link") == member.linkname:
                links.append((path, member.linkname))
            elif member.isfile() and "sha256" in item and member.size == item["size"]:
                total += member.size
                if member.size > 512 * MAX_FRAME or total > 8 * 1024**3:
                    raise ValueError("archive_size_bound")
                stream = source.extractfile(member)
                assert stream is not None
                with path.open("xb") as output:
                    while chunk := stream.read(MAX_FRAME):
                        output.write(chunk)
                if sha_file(path) != item["sha256"]:
                    raise ValueError("archive_file_digest")
                path.chmod(item["mode"])
            else:
                raise ValueError("archive_type_mismatch")
    if seen != set(entries):
        raise ValueError("archive_incomplete")
    for path, target in links:
        if Path(target).is_absolute() or not (path.parent / target).resolve().is_relative_to(
            destination.resolve()
        ):
            raise ValueError("archive_symlink_escape")
        path.symlink_to(target)
    # Resolve again after ALL links exist (including chained links).
    for path, _ in links:
        if not path.resolve(strict=True).is_relative_to(destination.resolve()):
            raise ValueError("archive_symlink_escape")
    for path, mode in reversed(modes):
        path.chmod(mode)
    if inventory(destination) != entries:
        raise ValueError("extracted_inventory_mismatch")
    destination.chmod(expected["root_mode"])


def frame(value: dict) -> bytes:
    raw = encoded(value)
    if len(raw) > MAX_FRAME:
        raise ValueError("frame_size_bound")
    return (
        PREFIX
        + str(len(raw)).encode()
        + b" "
        + hashlib.sha256(raw).hexdigest().encode()
        + b" "
        + raw
        + b"\n"
    )


def write_serial_frame(value: dict, device="/dev/ttyS1"):
    raw = frame(value)
    with open(device, "wb", buffering=0) as stream:
        attributes = termios.tcgetattr(stream.fileno())
        attributes[1] &= ~termios.OPOST
        termios.tcsetattr(stream.fileno(), termios.TCSANOW, attributes)
        while raw:
            written = stream.write(raw)
            if not written:
                raise OSError("serial_write_incomplete")
            raw = raw[written:]


class EvidenceStream:
    def __init__(self, *, run_id: str, scenario: str, source: str):
        self.expected = {"run_id": run_id, "scenario": scenario, "source": source}
        self.total = 0
        self.buffer = bytearray()
        self.events: list[dict] = []

    def feed(self, raw: bytes):
        self.total += len(raw)
        if self.total > MAX_STREAM:
            raise ValueError("evidence_stream_bound")
        self.buffer.extend(raw)
        while b"\n" in self.buffer:
            line, _, remaining = self.buffer.partition(b"\n")
            self.buffer = bytearray(remaining)
            # A serial console can prefix CR; do not accept arbitrary embedded frames.
            line = line.lstrip(b"\r")
            if not line.startswith(PREFIX):
                continue
            size, digest, body = line[len(PREFIX) :].split(b" ", 2)
            if (
                len(body) > MAX_FRAME
                or not size.isdigit()
                or int(size) != len(body)
                or hashlib.sha256(body).hexdigest().encode() != digest
            ):
                raise ValueError("evidence_frame_integrity")
            value = json.loads(body, object_pairs_hook=unique)
            if (
                not isinstance(value, dict)
                or type(value.get("sequence")) is not int
                or any(value.get(k) != v for k, v in self.expected.items())
                or value["sequence"] != len(self.events)
            ):
                raise ValueError("evidence_binding_or_sequence")
            if any(e.get("event") == "final" for e in self.events):
                raise ValueError("evidence_after_final")
            self.events.append(value)
        if len(self.buffer) > MAX_FRAME + 128:
            raise ValueError("evidence_line_bound")

    def result(self, exit_status: int) -> dict:
        from tools.supervised_development_staging import REQUIRED_ASSERTIONS, SCENARIOS

        row = self.assess(exit_status, REQUIRED_ASSERTIONS, "PASS", "isolated replica")
        if row["status"] == "PASS" and self.expected["scenario"] == SCENARIOS[8]:
            from tools.supervised_development_staging_oracle import valid_results

            if not valid_results(self.events):
                row.update(status="BLOCKED", error="incomplete_speech_oracle")
        if row["status"] == "PASS" and self.expected["scenario"] == SCENARIOS[19]:
            if not valid_mobile_results(self.events):
                row.update(status="BLOCKED", error="incomplete_mobile_handoffs")
        return row

    def assess(self, exit_status, requirements, success, evidence_class):
        final = self.events[-1] if self.events else {}
        passed = (
            type(exit_status) is int
            and exit_status == 0
            and not self.buffer
            and (success != "PASS" or not any("diagnostic_id" in e for e in self.events))
            and valid_scenario_events(self.events, self.expected)
            and final.get("event") == "final"
            and final.get("status") == success
            and final.get("guardian_stopped") is True
            and final.get("real_spend_microusd") == 0
            and type(final.get("real_spend_microusd")) is int
            and final.get("assertions")
            == [
                e["name"]
                for e in self.events
                if e.get("event") == "assertion" and e.get("passed") is True
            ]
            and final.get("assertion_count") == len(final.get("assertions", []))
            and len(final.get("assertions", [])) >= 5
            and self.expected["scenario"] in requirements
            and set(requirements.get(self.expected["scenario"], ())).issubset(
                final.get("assertions", [])
            )
            and all(e.get("passed") is True for e in self.events if e.get("event") == "assertion")
        )
        return {
            "status": success if passed else "BLOCKED",
            "exit_status": exit_status,
            "events": self.events,
            "bytes": self.total,
            "incomplete_tail_bytes": len(self.buffer),
            "evidence_class": evidence_class,
        }


READINESS_CHECKS = (
    "isolation",
    "accounts",
    "directories",
    "installed_environment",
    "policy_and_owner",
    "initial_stop",
    "systemd",
    "peer_identity",
)


def valid_readiness(proof, expected):
    return (
        isinstance(proof, dict)
        and proof.get("production_authority") is False
        and proof.get("status") == "PASS"
        and "simulated" not in proof
        and proof.get("worker") == 995
        and isinstance(proof.get("key_id"), str)
        and bool(re.fullmatch("[0-9a-f]{64}", proof["key_id"]))
        and isinstance(proof.get("checks"), dict)
        and set(proof["checks"]) == set(READINESS_CHECKS)
        and proof["checks"]["policy_and_owner"] == proof["key_id"]
        and all(proof["checks"].values())
        and all(proof.get(k) == v for k, v in expected.items())
    )


def valid_scenario_events(events, expected):
    """Only a complete ordered scenario stream may establish a pass."""
    if not events:
        return False
    final = events[-1]
    if (
        final.get("event") != "final"
        or final.get("error") is not None
        or type(final.get("assertion_count")) is not int
        or not isinstance(final.get("assertions"), list)
        or not all(isinstance(n, str) and n for n in final["assertions"])
        or not isinstance(final.get("task_records"), list)
        or not isinstance(final.get("simulated_calls"), list)
        or type(final.get("elapsed_seconds")) not in (int, float)
        or not 0 <= final["elapsed_seconds"] <= 2400
        or not math.isfinite(final["elapsed_seconds"])
    ):
        return False
    first = events[0]
    proof = first.get("evidence")
    if (
        first.get("event") != "assertion"
        or first.get("name") != "runtime_infrastructure_verified"
        or not valid_readiness(proof, expected)
    ):
        return False
    diagnostics = []
    for e in events[:-1]:
        kind = e.get("event")
        if kind == "diagnostic":
            if (
                type(e.get("returncode")) is not int
                or e["returncode"] != 0
                or not all(isinstance(e.get(key), str) for key in ("stdout", "stderr"))
            ):
                return False
            diagnostics.append(e.get("name"))
        elif diagnostics:
            return False
        elif kind == "assertion":
            if not isinstance(e.get("name"), str) or e.get("passed") is not True:
                return False
        elif kind == "offer":
            if not all(isinstance(e.get(k), str) and e[k] for k in ("id", "task_id", "profile")):
                return False
        elif kind == "task_result":
            if not isinstance(e.get("work"), dict) or not isinstance(e["work"].get("state"), str):
                return False
        elif kind == "mobile_verification":
            if not isinstance(e.get("evidence"), dict) or e.get("profile") not in (
                "android-presentation-v1",
                "watch-presentation-v1",
            ):
                return False
        elif kind == "coverage_gap":
            if (
                not isinstance(e.get("independent_oracle"), dict)
                or e["independent_oracle"].get("regressions_detected") is not True
            ):
                return False
        elif kind == "reporting":
            if e.get("external_spend_microusd") != 0 or e.get("simulated_spend_microusd") != 140:
                return False
        else:
            return False
    return diagnostics == ["units", "journal"]


def valid_mobile_results(events):
    """Apply the same two-task evidence contract in both modes, never transfer credit."""
    from tools.supervised_development_profiles import CHECKS, MOBILE_PATHS

    try:
        tasks = events[-1]["task_records"]
        calls = events[-1]["simulated_calls"]
        offers = [e for e in events if e["event"] == "offer"]
        results = [e["work"] for e in events if e["event"] == "task_result"]
        handoffs = [e for e in events if e["event"] == "mobile_verification"]
        checks: dict[str, list] = {}
        for e in events:
            if e["event"] == "assertion":
                checks.setdefault(e["name"], []).append(e.get("evidence"))
        ids = {t["id"] for t in tasks}
        if (
            any(len(group) != 2 for group in (tasks, calls, offers, results, handoffs))
            or len(ids) != 2
            or any(not isinstance(k, str) or not k for k in ids)
            or any({r["task_id"] for r in group} != ids for group in (calls, offers, results))
            or len({r["grant_id"] for r in results}) != 2
            or len({r["call_id"] for r in calls}) != 2
            or any(
                t["state"] != "REVIEW_REQUIRED"
                or type(t["provider_calls"]) is not int
                or t["provider_calls"] != 1
                for t in tasks
            )
            or any(
                not isinstance(c["call_id"], str)
                or not c["call_id"]
                or c["outcome"] != "completed"
                or c["actual_cost_usd"] != 0.00014
                for c in calls
            )
            or any(
                len(checks[key]) != 2
                for key in (
                    "genuine_test_owner_approval",
                    "complete_pipeline_ready_for_owner_release",
                    "independent_review_and_protected_result",
                    "task_lease_and_result_bound",
                    "one_offline_call",
                    "durable_task_deadline_preserved",
                    "guardian_stopped_after_task",
                )
            )
        ):
            return False
        for i, profile in enumerate(("android-presentation-v1", "watch-presentation-v1")):
            offer, task, event = offers[i], results[i], handoffs[i]
            proof = event["evidence"]
            stages = proof["tests"]["checks"]
            review = proof["independent_review"]
            timing = checks["durable_task_deadline_preserved"][i]
            for digest in ("environment_sha256", "output_sha256"):
                hashes = {c[digest] for c in stages}
                if len(hashes) != 1 or not re.fullmatch("[a-f0-9]{64}", hashes.pop()):
                    return False
            for c in stages[:3]:
                totals = c["test_counts"]
                if (
                    any(
                        type(totals[name]) is not int
                        for name in ("executed", "collected", "failed", "skipped")
                    )
                    or totals["executed"] <= 0
                    or totals["failed"] != 0
                    or totals["skipped"] < 0
                    or totals["collected"] != totals["executed"] + totals["skipped"]
                ):
                    return False
            if (
                offer["profile"] != profile
                or task["profile"] != profile
                or event["profile"] != profile
                or offer["id"] != task["improvement_id"]
                or not offer["task_id"] == task["task_id"] == event["task_id"]
                or not isinstance(task["grant_id"], str)
                or not task["grant_id"]
                or encoded(checks["genuine_test_owner_approval"][i])
                != encoded(
                    {"ok": True, "result": {"grant_id": task["grant_id"], "state": "queued"}}
                )
                or task["state"] != "ready_for_release"
                or task["required_checks"] != list(CHECKS[profile])
                or encoded(task) != encoded(checks["complete_pipeline_ready_for_owner_release"][i])
                or encoded(proof) != encoded(checks["independent_review_and_protected_result"][i])
                or any(type(timing[k]) is not int for k in ("started_at", "updated_at"))
                or not 0 <= timing["updated_at"] - timing["started_at"] <= 420
                or review["verified"] is not True
                or proof["changed_files"] != review["changed_files"]
                or not proof["changed_files"]
                or not set(proof["changed_files"]) <= MOBILE_PATHS[profile]
                or not hashlib.sha256(proof["diff"].encode()).hexdigest()
                == proof["diff_sha256"]
                == review["diff_sha256"]
                or proof["tests"]["passed"] is not True
                or proof["security"]["passed"] is not True
                or [c["name"] for c in stages] != list(CHECKS[profile][:-1])
                or any(
                    c["command"] != ["sealed-mobile-verifier", c["name"]]
                    or type(c["returncode"]) is not int
                    or c["returncode"] != 0
                    or type(c["duration_ms"]) is not int
                    or not 0 <= c["duration_ms"] <= 300_000
                    for c in stages
                )
            ):
                return False
        return True
    except (AttributeError, IndexError, KeyError, TypeError, ValueError):
        return False
