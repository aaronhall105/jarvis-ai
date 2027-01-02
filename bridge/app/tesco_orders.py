"""One owner, one explicit list, one bounded attempt. No generic browser RPC."""

from __future__ import annotations

import asyncio
import re
import secrets
import time
from typing import Any

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
import websockets

from app import browser_tesco, tesco_session
from app.owner_shopping import shopping_snapshot
from app.tesco_catalogue import Stop, cheapest, normal


class Prepare(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ticket: str = Field(pattern=r"^[0-9a-f]{48}$")


def lines(snapshot: dict) -> tuple[tuple[str, str], ...]:
    values, ids = snapshot.get("shared"), snapshot.get("ids")
    if not values or not ids or len(values) != len(ids) or len(values) > 10:
        return ()
    if not all(ids) or len(set(ids)) != len(ids):
        return ()
    if any(
        not re.fullmatch(r"[A-Za-z][A-Za-z0-9 '%-]{0,38}", v) or browser_tesco._UNSAFE.search(v)
        for v in values
    ):
        return ()
    if len({normal(v) for v in values}) != len(values):
        return ()
    return tuple(zip(ids, values))


async def notify(client: Any, complete: bool) -> None:
    cfg = browser_tesco.binding()
    async with websockets.connect(
        cfg["socket"], open_timeout=5, close_timeout=2, max_size=30000000, proxy=None
    ) as ws:
        await client._authenticate(ws)
        channel = browser_tesco.Channel(ws, cfg)
        await channel.validate()
        await channel.notify(
            "Jarvis shopping",
            "Your basket is ready to review."
            if complete
            else "Your shopping needs attention. Check before trying again.",
            [dict(browser_tesco.button("URI", "Review in Jarvis"), uri="jarvis://owner/shopping")],
            600,
        )


class Orders:
    """Only a trusted owner session can supply a provider. No session IDs from chat."""

    def __init__(self):
        self.provider = None
        self.owner = ""
        self.rows = ()
        self.ticket = ""
        self.until = 0.0
        self.state = "unlinked"
        self.products = []
        self.task = None
        self.notification = "none"

    async def shutdown(self):
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)

    def bind(self, owner, provider):
        if not owner or self.provider is not None or self.task is not None:
            raise RuntimeError("Session already active")
        self.provider = provider
        self.owner = owner
        self.state = "idle"

    def view(self, owner, snapshot):
        if not owner or (self.owner and self.owner != owner):
            return {"state": "unlinked"}
        if isinstance(self.provider, tesco_session.Remote):
            # A completed result stays visible for the full review window.
            # A new socket never clears a restriction or an uncertain result.
            refresh = self.state == "idle" or (
                self.state == "ready" and self.until <= time.monotonic()
            )
            session = tesco_session.available() if refresh or self.state == "signin" else None
            if (refresh or (self.state == "signin" and session)) and session != self.provider.path:
                self.__init__()
        if self.provider is None:
            session = tesco_session.available()
            if session is not None:
                self.bind(owner, tesco_session.Remote(session))
        if self.provider is None or self.owner != owner:
            return {"state": "unlinked"}
        current = lines(snapshot)
        if self.state == "idle":
            if not current:
                self.ticket = ""
                return {"state": "review"}
            if current != self.rows or not self.ticket or self.until <= time.monotonic():
                self.ticket = secrets.token_hex(24)
                self.until = time.monotonic() + 120
                self.rows = current
            return {"state": "idle", "ticket": self.ticket}
        state = self.state
        if state == "ready" and (current != self.rows or self.until <= time.monotonic()):
            state = "changed"
        if self.until <= time.monotonic() and self.state != "working":
            self.products = []
            self.rows = ()
        return dict(
            state=state,
            notification=self.notification,
            products=list(self.products),
            subtotal=sum(p["pence"] for p in self.products),
        )

    async def start(self, owner, ticket, client):
        snapshot = await shopping_snapshot(client, editable=True)
        # No await between the final ticket check and consumption.
        if (
            self.provider is None
            or owner != self.owner
            or self.state != "idle"
            or not self.ticket
            or not secrets.compare_digest(ticket, self.ticket)
            or time.monotonic() >= self.until
            or lines(snapshot) != self.rows
        ):
            raise HTTPException(409, "Refresh the list and check the basket.")
        self.ticket = ""
        self.state = "working"
        self.task = asyncio.create_task(self.run(client))
        return {"state": "working"}

    async def run(self, client):
        async def fresh():
            if lines(await shopping_snapshot(client, editable=True)) != self.rows:
                raise Stop("changed")

        provider = self.provider
        try:
            async with asyncio.timeout(300):
                await fresh()
                await provider.begin()
                selected = []
                for _, item in self.rows:
                    selected.append(cheapest(item, await provider.search(item)))
                if len({x.sku for x in selected}) != len(selected):
                    raise Stop("review")
                # Resolve the whole list before the first write.
                before = await provider.basket()
                if any(x.sku in before for x in selected):
                    raise Stop("review")
                expected = dict(before)
                for product in selected:
                    await fresh()
                    if await provider.basket() != expected:
                        raise Stop("changed")
                    await provider.add(product, fresh)
                    expected[product.sku] = 1
                    if await provider.basket() != expected:
                        raise Stop("unknown")
                    self.products.append(
                        dict(name=product.name, pence=product.pence, clubcard=product.clubcard)
                    )
                await fresh()
                self.state = "ready"
        except Stop as exc:
            self.state = (
                str(exc)
                if str(exc) in {"changed", "review", "restricted", "signin", "unknown"}
                else "unknown"
            )
        except Exception:
            self.state = "unknown"
        finally:
            if self.state == "working":
                self.state = "unknown"
            self.until = time.monotonic() + 600
            try:
                await asyncio.wait_for(provider.close(), timeout=5)
            except Exception:
                self.state = "unknown"
        try:
            async with asyncio.timeout(12):
                await notify(client, self.state == "ready")
            self.notification = "accepted"
        except Exception:
            self.notification = "unknown"


orders = Orders()
