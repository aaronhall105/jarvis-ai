"""Standalone HTTPS personal memory service."""

import json
import os
import re
from pathlib import Path

import uvicorn
from fastapi import FastAPI

from app.config import Settings
from app.memory_engine import MemoryEngine
from app.personal_memory_setup import configure_personal_memory


def create_app():
    os.umask(0o077)

    root = Path("/personal")
    data = root / "data"
    config = root / "config"

    secret = (
        config / "signing-secret"
    ).read_text().strip()

    if not re.fullmatch(r"[a-f0-9]{64}", secret):
        raise RuntimeError("Invalid signing credential")

    accounts = json.loads(
        (config / "accounts.json").read_text()
    )

    # Initial deployment permits reads only.
    for account in accounts.values():
        if account.get("permissions") != ["memory.read"]:
            raise RuntimeError(
                "Only read permissions are currently permitted"
            )

    settings = Settings(
        _env_file=None,
        jarvis_personal_memory_enabled=True,
        jarvis_personal_memory_secret=secret,
        jarvis_personal_memory_accounts=json.dumps(accounts),
    )

    memory = MemoryEngine(
        database_path=str(data / "memory.db")
    )

    app = FastAPI(
        title="Jarvis Personal Memory",
        version="0.3.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    if not configure_personal_memory(
        app, settings, memory, data
    ):
        raise RuntimeError("Memory configuration failed")

    @app.get("/health")
    async def health():
        return {
            "service": "jarvis-personal-memory",
            "version": "0.3.0",
            "status": "healthy",
            "persistent_storage": True,
            "access": "read-only",
        }

    return app


def main():
    uvicorn.run(
        create_app(),
        host="0.0.0.0",
        port=8443,
        ssl_certfile="/tls/server.crt",
        ssl_keyfile="/tls/server.key",
        proxy_headers=False,
        access_log=True,
    )


if __name__ == "__main__":
    main()
