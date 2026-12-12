"""Bounded staging artifacts and evidence. No installation or execution authority."""

from __future__ import annotations

import hashlib
import json
import os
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
    items = {}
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
        self.events = []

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
            if any(value.get(k) != v for k, v in self.expected.items()) or value.get(
                "sequence"
            ) != len(self.events):
                raise ValueError("evidence_binding_or_sequence")
            if any(e.get("event") == "final" for e in self.events):
                raise ValueError("evidence_after_final")
            self.events.append(value)
        if len(self.buffer) > MAX_FRAME + 128:
            raise ValueError("evidence_line_bound")

    def result(self, exit_status: int) -> dict:
        from tools.supervised_development_staging import REQUIRED_ASSERTIONS

        final = self.events[-1] if self.events else {}
        passed = (
            exit_status == 0
            and not self.buffer
            and final.get("event") == "final"
            and final.get("status") == "PASS"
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
            and self.expected["scenario"] in REQUIRED_ASSERTIONS
            and set(REQUIRED_ASSERTIONS.get(self.expected["scenario"], ())).issubset(
                final.get("assertions", [])
            )
            and all(e.get("passed") is True for e in self.events if e.get("event") == "assertion")
        )
        return {
            "status": "PASS" if passed else "BLOCKED",
            "exit_status": exit_status,
            "events": self.events,
            "bytes": self.total,
            "incomplete_tail_bytes": len(self.buffer),
            "evidence_class": "isolated replica",
        }
