"""Assist can propose an owner review. It has no authority over accounts or dispatch."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from collections.abc import Iterator

INBOX = Path("/dev/shm/jarvis-browser-review")
TTL = 600
ALIAS = r"[a-z0-9][a-z0-9-]{0,39}"
_REVIEW = re.compile(
    rf"(?:(?:prepare|draft) (?:a |my |the )?(?P<kind>basket|form|message|payment|cancellation|account change|order)"
    rf" (?:at|for|on) (?P<site>{ALIAS}) (?:with|for) (?P<detail>.{{1,350}})"
    rf"|(?:check|show|read|review) (?:my )?(?P<read>orders|account|basket|bookings) (?:at|on|from) (?P<account>{ALIAS}))",
    re.I | re.ASCII,
)


@dataclass(frozen=True)
class Proposal:
    site: str
    task: str
    detail: str


def parse(text: str) -> Proposal | None:
    match = _REVIEW.fullmatch(text)
    if not match:
        return None
    site = (match["site"] or match["account"]).lower()
    return Proposal(
        site,
        ("read " + match["read"] if match["read"] else match["kind"]).lower(),
        match["detail"] or "",
    )


@contextmanager
def database() -> Iterator[sqlite3.Connection]:
    INBOX.mkdir(mode=0o700, exist_ok=True)
    if INBOX.is_symlink() or INBOX.stat().st_mode & 0o077 or INBOX.stat().st_uid != os.geteuid():
        raise PermissionError("Private storage required")
    with closing(sqlite3.connect(INBOX / "pending.sqlite", timeout=2)) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute(
            "CREATE TABLE IF NOT EXISTS reviews(id TEXT PRIMARY KEY, created INTEGER NOT NULL, body TEXT NOT NULL, state TEXT NOT NULL)"
        )
        db.execute(
            "DELETE FROM reviews WHERE created<=? OR created>?",
            (int(time.time()) - TTL, int(time.time())),
        )
        yield db


def stage(proposal: Proposal) -> str:
    if (proposal.detail and not proposal.detail.isprintable()) or re.search(
        r"(?:https?://|@|password|passcode|secret|token|cookie|card number|\\|\d(?:[ -]?\d){11})",
        proposal.detail,
        re.I,
    ):
        return "Keep private details out of Assist. Nothing was sent."
    body = json.dumps(asdict(proposal), sort_keys=True)
    try:
        with database() as db:
            existing = db.execute(
                "SELECT id,state FROM reviews WHERE body IN (?,?)",
                (body, hashlib.sha256(body.encode()).hexdigest()),
            ).fetchone()
            if existing and existing[1] != "waiting":
                return "That request was already reviewed. Check its outcome privately before trying again."
            if existing:
                key = existing[0]
            else:
                if db.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] >= 24:
                    return "The private review queue is full. Nothing was sent."
                key = secrets.token_hex(6)
                db.execute(
                    "INSERT INTO reviews VALUES(?,?,?,?)", (key, int(time.time()), body, "waiting")
                )
    except (OSError, sqlite3.Error):
        return "Private review is unavailable. Nothing was sent."
    return f"Local request {key} is waiting for private owner review. It expires within ten minutes. Nothing was sent to the site."


def pending() -> list[tuple[str, int, Proposal]]:
    with database() as db:
        return [
            (k, created, Proposal(**json.loads(body)))
            for k, created, body in db.execute(
                "SELECT id,created,body FROM reviews WHERE state='waiting' ORDER BY created"
            )
        ]


def claim(key: str, proposal: Proposal, created: int, state: str) -> None:
    if state not in ("claimed", "declined"):
        raise ValueError("Invalid transition")
    with database() as db:
        body = json.dumps(asdict(proposal), sort_keys=True)
        changed = db.execute(
            "UPDATE reviews SET state=?,body=? WHERE id=? AND created=? AND body=? AND state='waiting'",
            (state, hashlib.sha256(body.encode()).hexdigest(), key, created, body),
        )
        if changed.rowcount != 1:
            raise ValueError("Request expired or unavailable")
