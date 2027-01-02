"""Owner session lifecycle. No browser location, cookies or input carried here."""

import asyncio
import json
import re
import stat
from pathlib import Path

from app.tesco_session import ROOT, shopping_restricted, trusted_directory

PROOF = re.compile("[0-9a-f]{48}")
STATES = {"idle", "starting", "owner", "checking", "ready", "stopped", "restricted", "unavailable"}


async def control(action: str, proof: str = "", root: Path = ROOT) -> dict:
    if (
        action not in {"status", "start", "cancel", "release"}
        or (action in {"release", "cancel"} and not PROOF.fullmatch(proof))
        or (action in {"start", "status"} and proof)
    ):
        raise ValueError("Invalid session transition")
    if action != "cancel" and shopping_restricted():
        return {"state": "restricted"}
    try:
        if not trusted_directory(root) or not stat.S_ISSOCK((root / "control").lstat().st_mode):
            return {"state": "unavailable"}
        async with asyncio.timeout(3):
            reader, writer = await asyncio.open_unix_connection(root / "control", limit=512)
            try:
                writer.write(json.dumps([action, proof]).encode() + b"\n")
                await writer.drain()
                response = json.loads(await reader.readline())
            finally:
                writer.close()
                await writer.wait_closed()
        state = response["state"]
        if state not in STATES:
            raise ValueError
        result = {"state": state}
        if (
            action == "start"
            and state == "starting"
            and PROOF.fullmatch(response.get("proof", ""))
            and PROOF.fullmatch(response.get("screen", ""))
        ):
            result["proof"] = response["proof"]
            result["screen"] = response["screen"]
        return result
    except (ValueError, KeyError, TypeError, OSError, TimeoutError):
        return {"state": "unavailable"}
