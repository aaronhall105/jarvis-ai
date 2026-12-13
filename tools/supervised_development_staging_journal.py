"""Durable staging checkpoints, not production approvals or execution authority.

SQLite FULL synchronization makes each intent/result and its hash-chain head one
atomic commit. The root caller holds the staging installation flock. Restarted
callers must authenticate again and match the complete immutable campaign identity.
Unfinished execution is never retried or inferred successful from process absence.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import re
import sqlite3
import uuid

from tools.supervised_development_staging_io import encoded, unique
import json


class InterruptedStage(RuntimeError):
    pass


def sync_directory(path):
    fd = os.open(path.resolve(strict=True), os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


class Journal:
    def __init__(self, path: Path, identity: dict, *, create=False, read_only=False):
        self.path = path
        self.identity = identity
        if read_only and (create or any(path.parent.glob(path.name + "-*"))):
            raise RuntimeError("unsafe_retained_journal_state")
        if create:
            if path.exists() or path.is_symlink():
                raise RuntimeError("journal_already_exists")
            temporary = path.with_name(".journal-init-" + uuid.uuid4().hex)
            fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
            os.close(fd)
            db = sqlite3.connect(temporary)
            try:
                db.execute("PRAGMA synchronous=FULL")
                db.executescript("""
                    BEGIN IMMEDIATE;
                    CREATE TABLE meta (name TEXT PRIMARY KEY, value TEXT NOT NULL);
                    CREATE TABLE events (seq INTEGER PRIMARY KEY, payload TEXT NOT NULL, digest TEXT NOT NULL UNIQUE);
                    CREATE TRIGGER immutable_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'immutable_event'); END;
                    CREATE TRIGGER immutable_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'immutable_event'); END;
                    COMMIT;
                """)
                with db:
                    db.execute(
                        "INSERT INTO meta VALUES ('identity', ?)", (encoded(identity).decode(),)
                    )
                    db.execute("INSERT INTO meta VALUES ('head', ?)", ("0" * 64,))
            finally:
                db.close()
            with temporary.open("rb") as f:
                os.fsync(f.fileno())
            # No effects may run until publication AND parent fsync finish.
            os.rename(temporary, path)
            sync_directory(path.parent)
        if path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
            raise RuntimeError("unsafe_staging_journal")
        if read_only:
            self.db = sqlite3.connect(path.as_uri() + "?mode=ro&immutable=1", uri=True)
            self.db.execute("PRAGMA query_only=ON")
        else:
            self.db = sqlite3.connect(path, timeout=10, isolation_level=None)
            self.db.execute("PRAGMA synchronous=FULL")
            self.db.execute("PRAGMA journal_mode=DELETE")
        if self.db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise RuntimeError("staging_journal_corrupt")
        row = self.db.execute("SELECT value FROM meta WHERE name='identity'").fetchone()
        if row is None or row[0] != encoded(identity).decode():
            raise RuntimeError("staging_campaign_identity_changed")
        self.verify()

    def close(self):
        self.db.close()

    def verify(self):
        previous = "0" * 64
        values: list[dict] = []
        states: dict[str, dict] = {}
        for index, (seq, raw, digest) in enumerate(
            self.db.execute("SELECT seq,payload,digest FROM events ORDER BY seq"), 1
        ):
            value = json.loads(raw, object_pairs_hook=unique)
            if (
                seq != index
                or value["previous"] != previous
                or hashlib.sha256(raw.encode()).hexdigest() != digest
                or raw != encoded(value).decode()
            ):
                raise RuntimeError("staging_checkpoint_chain_changed")
            if value["identity"] != hashlib.sha256(encoded(self.identity)).hexdigest():
                raise RuntimeError("checkpoint_identity_changed")
            if value["event"] in ("INTENT", "COMMITTED", "INTERRUPTED"):
                stage = value["stage"]
                prior = states.get(stage)
                if value["event"] == "INTENT":
                    if prior is not None:
                        raise RuntimeError("duplicate_stage_intent")
                elif prior is None or prior["event"] != "INTENT":
                    raise RuntimeError("invalid_stage_transition")
                elif value["input"] != prior["input"]:
                    raise RuntimeError("stage_input_changed")
                states[stage] = value
            elif value["event"] in ("LAUNCH_INTENT", "PREPARATION_RESUME"):
                prior = states.get(value["stage"])
                if prior is None or prior["event"] != "INTENT" or value["input"] != prior["input"]:
                    raise RuntimeError("event_without_stage_intent")
                if any(
                    e["event"] == "LAUNCH_INTENT" and e["stage"] == value["stage"] for e in values
                ):
                    raise RuntimeError("launch_intent_prevents_preparation_replay")
            elif value["event"] != "AUTHENTICATED_SESSION":
                raise RuntimeError("unknown_checkpoint_event")
            values.append(value)
            previous = digest
        head = self.db.execute("SELECT value FROM meta WHERE name='head'").fetchone()
        if head is None or head[0] != previous:
            raise RuntimeError("staging_checkpoint_head_changed")
        return values, states

    def append(self, event, stage, input_value, result=None):
        if event not in (
            "INTENT",
            "COMMITTED",
            "INTERRUPTED",
            "AUTHENTICATED_SESSION",
            "LAUNCH_INTENT",
            "PREPARATION_RESUME",
        ):
            raise ValueError("unknown_checkpoint_event")
        if not re.fullmatch(r"[a-z0-9_-]{1,100}", stage):
            raise ValueError("invalid_checkpoint_stage")
        self.db.execute("BEGIN IMMEDIATE")
        try:
            values, states = self.verify()
            prior = states.get(stage)
            if event in ("LAUNCH_INTENT", "PREPARATION_RESUME"):
                if prior is None or prior["event"] != "INTENT" or prior["input"] != input_value:
                    raise RuntimeError("event_without_stage_intent")
                if any(e["event"] == "LAUNCH_INTENT" and e["stage"] == stage for e in values):
                    raise RuntimeError("launch_intent_prevents_preparation_replay")
            if event == "INTENT" and prior is not None:
                raise RuntimeError("duplicate_stage_intent")
            if event in ("COMMITTED", "INTERRUPTED") and (
                prior is None or prior["event"] != "INTENT" or prior["input"] != input_value
            ):
                raise RuntimeError("invalid_stage_transition")
            value = {
                "event": event,
                "stage": stage,
                "input": input_value,
                "result": result,
                "identity": hashlib.sha256(encoded(self.identity)).hexdigest(),
                "previous": self.db.execute("SELECT value FROM meta WHERE name='head'").fetchone()[
                    0
                ],
            }
            raw = encoded(value)
            if len(raw) > 2 * 1024**2:
                raise RuntimeError("checkpoint_size_bound")
            digest = hashlib.sha256(raw).hexdigest()
            self.db.execute(
                "INSERT INTO events VALUES (?,?,?)", (len(values) + 1, raw.decode(), digest)
            )
            self.db.execute("UPDATE meta SET value=? WHERE name='head'", (digest,))
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def session(self, boot_id, *, actor_uid):
        if actor_uid != 1000 or str(uuid.UUID(boot_id)) != boot_id:
            raise RuntimeError("fresh_owner_authentication_required")
        self.append(
            "AUTHENTICATED_SESSION", "session", {"boot_id": boot_id, "actor_uid": actor_uid}
        )

    def stage(self, name):
        return self.verify()[1].get(name)

    def launch(self, name):
        return next(
            (e for e in self.verify()[0] if e["stage"] == name and e["event"] == "LAUNCH_INTENT"),
            None,
        )

    def perform(self, name, inputs, effect, verify):
        previous = self.stage(name)
        if previous:
            if previous["input"] != inputs:
                raise RuntimeError("stage_input_changed")
            if previous["event"] == "COMMITTED":
                verify(previous["result"])
                return previous["result"]
            if previous["event"] == "INTERRUPTED":
                raise InterruptedStage("interrupted_stage_requires_new_reviewed_campaign:" + name)
            raise InterruptedStage("uncertain_stage_never_replayed:" + name)
        self.append("INTENT", name, inputs)
        result = effect()
        verify(result)
        self.append("COMMITTED", name, inputs, result)
        return result

    def interrupted(self, name, evidence):
        previous = self.stage(name)
        if previous is None or previous["event"] != "INTENT":
            raise RuntimeError("no_interrupted_intent")
        self.append("INTERRUPTED", name, previous["input"], evidence)
