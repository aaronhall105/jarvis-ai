"""Optional Samsung Food matching via the documented Whisk mobile transfer API."""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import secrets
import unicodedata
from time import monotonic as _now

import httpx
from fastapi import HTTPException

_ENDPOINT = "https://graph.whisk.com/v1/lists/transfers"
_LANDING = re.compile(re.escape(_ENDPOINT) + r"/[0-9a-f]{32}/landing")
_transport: httpx.AsyncBaseTransport | None = None
# Same-process tickets only. Restart or a different worker requires a fresh review.
_tickets: dict[str, tuple[str, bytes, float]] = {}


def _credential() -> str:
    secret = os.getenv("JARVIS_FOOD_TRANSFER_TOKEN", "").strip()
    return secret if secret.isascii() and secret.isprintable() and " " not in secret else ""


def _digest(snapshot: dict) -> bytes | None:
    rows, ids = snapshot.get("shared"), snapshot.get("ids")
    if not isinstance(rows, list) or not isinstance(ids, list):
        return None
    if not 1 <= len(rows) <= 100 or len(rows) != len(ids):
        return None
    if not all(isinstance(uid, str) and uid.strip() for uid in ids) or len(set(ids)) != len(ids):
        return None
    for name in rows:
        if (
            not isinstance(name, str)
            or not name.strip()
            or len(name) > 160
            or any(unicodedata.category(c) in {"Cc", "Cf", "Cs", "Zl", "Zp"} for c in name)
        ):
            return None
    return hashlib.sha256(json.dumps([ids, rows]).encode()).digest()


def offer(owner: str, snapshot: dict) -> str | None:
    if not _credential() or (digest := _digest(snapshot)) is None:
        return None
    now = _now()
    for key, (_, _, deadline) in list(_tickets.items()):
        if now >= deadline:
            del _tickets[key]
    if len(_tickets) >= 128:
        return None
    ticket = secrets.token_hex(24)
    _tickets[ticket] = (owner, digest, now + 180)
    return ticket


def claim(owner: str, command: dict) -> tuple[str, bytes, float]:
    key = command.get("ticket")
    if (
        set(command) != {"ticket"}
        or not isinstance(key, str)
        or not re.fullmatch("[0-9a-f]{48}", key)
    ):
        raise HTTPException(400, "Invalid review")
    review = _tickets.get(key)
    if not review or review[0] != owner or review[2] <= _now():
        raise HTTPException(409, "Review again")
    # Consume on the event loop before the first await, including on failure.
    return _tickets.pop(key)


async def transfer(review: tuple[str, bytes, float], snapshot: dict) -> str:
    if _digest(snapshot) != review[1] or review[2] <= _now():
        raise HTTPException(409, "Review again")
    token = _credential()
    if not token:
        raise HTTPException(503, "Matching is unavailable")
    try:
        async with (
            asyncio.timeout(12),
            httpx.AsyncClient(
                transport=_transport, trust_env=False, follow_redirects=False, timeout=10
            ) as client,
        ):
            async with client.stream(
                "POST",
                _ENDPOINT,
                json={"rawItems": snapshot["shared"]},
                headers={"Authorization": "Token " + token, "Accept-Encoding": "identity"},
            ) as response:
                response.raise_for_status()
                body = bytearray()
                async for chunk in response.aiter_bytes():
                    if len(body) + len(chunk) > 16384:
                        raise ValueError
                    body.extend(chunk)
                result = json.loads(body)
                link = result.get("landingUrl") if isinstance(result, dict) else None
                if isinstance(link, str) and _LANDING.fullmatch(link):
                    return link
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        pass
    raise HTTPException(502, "Could not verify matching link")
