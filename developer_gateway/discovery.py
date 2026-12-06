"""Bounded, model-free source research owned by the existing Governor journal.

Read Git objects, never import or execute reviewed code. Findings are hypotheses,
not development authority, diagnoses, or claims that a benefit has been released.
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import subprocess
import time
from typing import Any

AREAS = {
    "android": ("Android app", ("android/jarvis-voice-client/app/src/main/java/",)),
    "ui": ("Interface and accessibility", ("android/jarvis-voice-client/app/src/main/res/",)),
    "watch": (
        "Watch",
        ("android/jarvis-voice-client/wear/", "android/jarvis-voice-client/wearprotocol/"),
    ),
    "backend": ("Backend", ("bridge/app/",)),
    "voice": (
        "Voice",
        (
            "bridge/app/realtime",
            "bridge/app/voice",
            "android/jarvis-voice-client/app/src/main/java/com/aaron/jarvisvoice/Voice",
        ),
    ),
    "memory": (
        "Memory",
        ("bridge/app/memory", "bridge/app/conversation", "bridge/app/user_context"),
    ),
    "intelligence": (
        "Intelligence",
        (
            "bridge/app/ai_engine",
            "bridge/app/dialogue",
            "bridge/app/understanding",
            "bridge/app/research",
        ),
    ),
    "integrations": (
        "Integrations",
        (
            "bridge/app/home_assistant",
            "bridge/app/external",
            "bridge/app/google",
            "bridge/app/microsoft",
        ),
    ),
    "performance": (
        "Performance",
        (
            "bridge/app/realtime",
            "bridge/app/main.py",
            "bridge/app/ai_engine.py",
            "developer_gateway/api_backend.py",
        ),
    ),
    "host": ("Host and services", ("systemd/", "developer_gateway/jarvis-developer.service")),
}
INTERVAL = 6 * 60 * 60
MAX_FILES = 24
MAX_BYTES = 4 * 1024 * 1024
MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_FINDINGS = 32
SUFFIXES = {".py", ".java", ".kt", ".xml", ".service", ".timer"}
SHA = re.compile(r"[0-9a-f]{40}")


def digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def source_files(root: Path, area: str) -> tuple[str, list[tuple[str, str, int]]]:
    """Use committed blobs only; reject caller paths, symlinks and huge inventories."""
    if area not in AREAS or not root.is_absolute() or root.is_symlink():
        raise ValueError("Invalid source review configuration")
    if any(p.is_symlink() for p in root.parents):
        raise ValueError("Invalid source review configuration")
    source = git(root, "rev-parse", "--verify", "HEAD^{commit}").decode().strip()
    if not SHA.fullmatch(source):
        raise ValueError("Invalid source identity")
    inventory = git(root, "ls-tree", "-r", "-l", "-z", source)
    if len(inventory) > 2 * 1024 * 1024:
        raise ValueError("Source inventory exceeds review limit")
    files = []
    for entry in inventory.split(b"\0"):
        if not entry:
            continue
        meta, name = entry.decode("utf-8").split("\t", 1)
        mode, kind, blob, size = meta.split()
        path = PurePosixPath(name)
        if (
            mode not in {"100644", "100755"}
            or kind != "blob"
            or not SHA.fullmatch(blob)
            or not re.fullmatch(r"[A-Za-z0-9_./-]{1,240}", name)
            or path.is_absolute()
            or any(part in {"", ".", ".."} or part.startswith(".") for part in name.split("/"))
            or not name.startswith(AREAS[area][1])
            or path.suffix not in SUFFIXES
            or "/test" in name
            or name.startswith("bridge/tests/")
        ):
            continue
        files.append((name, blob, int(size)))
    return source, sorted(files)


def git(root: Path, *args: str) -> bytes:
    env = {
        "PATH": os.defpath,
        "LANG": "C.UTF-8",
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_TERMINAL_PROMPT": "0",
        "GIT_NO_REPLACE_OBJECTS": "1",
    }
    result = subprocess.run(
        ["git", "--no-pager", "-c", "core.hooksPath=/dev/null", "-C", str(root), *args],
        capture_output=True,
        timeout=10,
        env=env,
        check=False,
    )
    if result.returncode:
        raise ValueError("Source snapshot unavailable")
    return result.stdout


def inspect(path: str, raw: bytes) -> list[dict[str, Any]]:
    """Only structural facts leave this function; source prose never becomes UI text."""
    text = raw.decode("utf-8")
    found: list[dict[str, Any]] = []

    def add(rule: str, line: int, title: str, benefit: str, priority: int, symbol: str = ""):
        found.append(
            {
                "rule": rule,
                "line": line,
                "symbol": symbol,
                "title": title,
                "benefit": benefit,
                "priority": priority,
            }
        )

    if path.endswith(".py"):
        tree = ast.parse(text)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if (node.end_lineno or node.lineno) - node.lineno >= 120:
                    add(
                        "large_function",
                        node.lineno,
                        "Simplify a large function",
                        "Make changes easier to review and reduce regression risk.",
                        35,
                        f"{node.name}:{node.lineno}",
                    )
            if isinstance(node, ast.ExceptHandler) and node.type is None:
                add(
                    "bare_exception",
                    node.lineno,
                    "Review broad error handling",
                    "Keep cancellation and unexpected failures visible.",
                    65,
                )
    if len(text.splitlines()) > 600:
        add(
            "large_file",
            1,
            "Review a large source file",
            "Find smaller, clearer boundaries for future changes.",
            25,
        )
    for number, line in enumerate(text.splitlines(), 1):
        if re.match(r"\s*(?:#|//|/\*|\*)\s*(?:TODO|FIXME)\b", line):
            add(
                "maintenance_note",
                number,
                "Review an outstanding maintenance note",
                "Check whether an unfinished change still affects this component.",
                30,
            )
    return found[:MAX_FINDINGS]


def review(root: Path, area: str, cached: dict[str, str]) -> dict[str, Any]:
    source, files = source_files(root, area)
    pending = [(p, b, s) for p, b, s in files if cached.get(p) != b]
    reviewed = []
    findings: list[dict[str, Any]] = []
    used = 0
    deadline = time.monotonic() + 30
    for path, blob, size in pending[:MAX_FILES]:
        if time.monotonic() >= deadline:
            break
        if size > MAX_FILE_BYTES:
            reviewed.append({"path": path, "blob": blob, "status": "too_large"})
            continue
        if used + size > MAX_BYTES:
            break
        used += size
        raw = git(root, "cat-file", "blob", blob)
        if len(raw) != size:
            raise ValueError("Source blob size changed")
        try:
            issues = inspect(path, raw)
            status = "reviewed"
        except (UnicodeError, SyntaxError, ValueError, RecursionError):
            issues, status = [], "unsupported"
        reviewed.append({"path": path, "blob": blob, "status": status})
        findings.extend({**issue, "path": path, "blob": blob} for issue in issues)
    return {
        "source": source,
        "area": area,
        "files": reviewed,
        "findings": findings,
        "inventory": [(p, b) for p, b, _ in files],
        "bytes_read": used,
        "remaining": len(pending) - len(reviewed),
    }


class Discovery:
    """Tables belong to Governor's existing private observer DB, not a new engine."""

    def __init__(self, db: sqlite3.Connection):
        self.db = db
        with db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS discovery_coverage (
                    area TEXT PRIMARY KEY, due REAL NOT NULL, checked REAL,
                    state TEXT NOT NULL, source TEXT, remaining INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS discovery_files (
                    area TEXT NOT NULL, path TEXT NOT NULL, blob TEXT NOT NULL, state TEXT NOT NULL,
                    PRIMARY KEY(area,path));
                CREATE TABLE IF NOT EXISTS discovery_findings (
                    id TEXT PRIMARY KEY, area TEXT NOT NULL, path TEXT NOT NULL,
                    rule TEXT NOT NULL, state TEXT NOT NULL, priority INTEGER NOT NULL,
                    created REAL NOT NULL, updated REAL NOT NULL, revision INTEGER NOT NULL,
                    fingerprint TEXT NOT NULL, evidence TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS discovery_evidence (
                    finding TEXT NOT NULL, revision INTEGER NOT NULL, evidence TEXT NOT NULL,
                    PRIMARY KEY(finding,revision));
            """)
            for area in AREAS:
                db.execute(
                    "INSERT OR IGNORE INTO discovery_coverage(area,due,state) VALUES(?,0,'not_reviewed')",
                    (area,),
                )
            # A local read-only scan can be repeated; no provider or external effect is replayed.
            db.execute("UPDATE discovery_coverage SET state='interrupted' WHERE state='reviewing'")

    def claim(self, now: float) -> str | None:
        with self.db:
            next_tick = self.db.execute(
                "SELECT value FROM observer_meta WHERE key='discovery_due'"
            ).fetchone()
            if next_tick is not None and float(next_tick[0]) > now:
                return None
            row = self.db.execute(
                "SELECT area FROM discovery_coverage WHERE due<=? AND state!='reviewing' ORDER BY due,area LIMIT 1",
                (now,),
            ).fetchone()
            if row is None:
                return None
            self.db.execute(
                "UPDATE discovery_coverage SET state='reviewing',due=? WHERE area=?",
                (now + INTERVAL, row[0]),
            )
            self.db.execute(
                "INSERT OR REPLACE INTO observer_meta VALUES('discovery_due',?)",
                (str(now + INTERVAL),),
            )
            return str(row[0])

    def cache(self, area: str) -> dict[str, str]:
        return {
            r[0]: r[1]
            for r in self.db.execute("SELECT path,blob FROM discovery_files WHERE area=?", (area,))
        }

    def failed(self, area: str, now: float) -> None:
        with self.db:
            self.db.execute(
                "UPDATE discovery_coverage SET state='unavailable',checked=?,due=? WHERE area=?",
                (now, now + INTERVAL, area),
            )

    def record(self, result: dict[str, Any], now: float) -> None:
        area = result["area"]
        with self.db:
            for file in result["files"]:
                self.db.execute(
                    "INSERT OR REPLACE INTO discovery_files VALUES(?,?,?,?)",
                    (area, file["path"], file["blob"], file["status"]),
                )
                if file["status"] == "reviewed":
                    self.db.execute(
                        "UPDATE discovery_findings SET state='not_observed',updated=? WHERE area=? AND path=? AND state='proposed'",
                        (now, area, file["path"]),
                    )
            for issue in result["findings"]:
                key = digest([area, issue["path"], issue["rule"], issue["symbol"] or issue["line"]])
                fingerprint = digest(issue)
                evidence = {
                    **issue,
                    "source_sha": result["source"],
                    "classification": "hypothesis",
                    "observed_at": now,
                }
                old = self.db.execute(
                    "SELECT revision,fingerprint,state FROM discovery_findings WHERE id=?", (key,)
                ).fetchone()
                revision = old[0] + (old[1] != fingerprint) if old else 1
                state = old[2] if old and old[2] not in {"proposed", "not_observed"} else "proposed"
                encoded = json.dumps(evidence, sort_keys=True)
                self.db.execute(
                    "INSERT INTO discovery_findings VALUES(?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET state=excluded.state,priority=excluded.priority,updated=excluded.updated,revision=excluded.revision,fingerprint=excluded.fingerprint,evidence=excluded.evidence",
                    (
                        key,
                        area,
                        issue["path"],
                        issue["rule"],
                        state,
                        issue["priority"],
                        now,
                        now,
                        revision,
                        fingerprint,
                        encoded,
                    ),
                )
                self.db.execute(
                    "INSERT OR IGNORE INTO discovery_evidence VALUES(?,?,?)",
                    (key, revision, encoded),
                )
            inventory = dict(result["inventory"])
            for cached in self.db.execute(
                "SELECT path FROM discovery_files WHERE area=?", (area,)
            ).fetchall():
                if cached[0] not in inventory:
                    self.db.execute(
                        "DELETE FROM discovery_files WHERE area=? AND path=?", (area, cached[0])
                    )
            for row in self.db.execute(
                "SELECT id,path FROM discovery_findings WHERE area=? AND state='proposed'", (area,)
            ).fetchall():
                if row["path"] not in inventory:
                    self.db.execute(
                        "UPDATE discovery_findings SET state='not_observed',updated=? WHERE id=?",
                        (now, row["id"]),
                    )
            gaps = self.db.execute(
                "SELECT count(*) FROM discovery_files WHERE area=? AND state!='reviewed'", (area,)
            ).fetchone()[0]
            status = "partial" if result["remaining"] or gaps else "reviewed"
            if not inventory:
                status = "no_sources"
            self.db.execute(
                "UPDATE discovery_coverage SET checked=?,due=?,state=?,source=?,remaining=? WHERE area=?",
                (now, now + INTERVAL, status, result["source"], result["remaining"], area),
            )

    def snapshot(self, *, limit: int = 50, offset: int = 0) -> dict[str, Any]:
        if not 1 <= limit <= 100 or not 0 <= offset <= 100000:
            raise ValueError("Invalid backlog page")
        rows = self.db.execute(
            "SELECT * FROM discovery_findings WHERE state!='not_observed' ORDER BY priority DESC,created,id LIMIT ? OFFSET ?",
            (limit, offset),
        ).fetchall()
        total = self.db.execute(
            "SELECT count(*) FROM discovery_findings WHERE state!='not_observed'"
        ).fetchone()[0]
        return {
            "items": [
                {
                    "id": r["id"],
                    "area": r["area"],
                    "state": r["state"],
                    "priority": r["priority"],
                    "revision": r["revision"],
                    "evidence": json.loads(r["evidence"]),
                    "approval_available": False,
                }
                for r in rows
            ],
            "total": total,
            "next_offset": offset + len(rows) if offset + len(rows) < total else None,
            "coverage": [
                {**dict(r), "label": AREAS[r["area"]][0]}
                for r in self.db.execute("SELECT * FROM discovery_coverage ORDER BY due,area")
            ],
            "model_calls": 0,
            "implementation_authority": False,
        }
