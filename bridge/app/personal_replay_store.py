"""Persistent replay protection for signed personal requests."""

import sqlite3
from pathlib import Path


class PersonalReplayStore:

    def __init__(self, database_path):
        self.database_path = Path(database_path)

        self.database_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        with self._connect() as connection:
            connection.execute(
                """
                CREATE TABLE IF NOT EXISTS request_nonces (
                    nonce TEXT PRIMARY KEY,
                    expires_at INTEGER NOT NULL
                )
                """
            )

            connection.execute(
                """
                CREATE INDEX IF NOT EXISTS
                    request_nonces_expiry
                ON request_nonces(expires_at)
                """
            )

    def _connect(self):
        return sqlite3.connect(
            str(self.database_path),
            timeout=5,
        )

    def claim(self, nonce, expires_at, now):
        if expires_at < now:
            return False

        try:
            with self._connect() as connection:
                connection.execute("BEGIN IMMEDIATE")

                connection.execute(
                    """
                    DELETE FROM request_nonces
                    WHERE expires_at < ?
                    """,
                    (now,),
                )

                existing = connection.execute(
                    """
                    SELECT 1 FROM request_nonces
                    WHERE nonce = ?
                    """,
                    (nonce,),
                ).fetchone()

                if existing is not None:
                    return False

                count = connection.execute(
                    "SELECT COUNT(*) FROM request_nonces"
                ).fetchone()[0]

                if count >= 10000:
                    return False

                connection.execute(
                    """
                    INSERT INTO request_nonces
                    (nonce, expires_at)
                    VALUES (?, ?)
                    """,
                    (nonce, expires_at),
                )

            return True

        except sqlite3.Error:
            return False
