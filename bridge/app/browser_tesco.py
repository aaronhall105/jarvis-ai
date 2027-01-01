"""Owner review of a Tesco list. No cart, checkout, provider credentials or write tool."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import secrets
import time
import unicodedata
from typing import Any
from urllib.parse import quote_plus, urlsplit

import websockets

from app.public_browser import PageReply

_ITEMS = re.compile(
    r"(?:prepare|draft|make) (?:my |a |the )?(?:tesco (?:basket|shopping list|order)"
    r"|(?:basket|shopping list|order) (?:at|for|on) tesco) (?:with|for) (.+)",
    re.I | re.ASCII,
)
_UNSAFE = re.compile(
    r"\b(?:account|address|password|secret|card|token|passcode|pin|credentials|email|phone|"
    r"code|pay|payment|https?|www|approve|confirm|submit|cancel|order|checkout|ignore|"
    r"buy|send|do not|never|don't|dont|unless|if|tomorrow|later|instead|except|not|without)\b"
    r"|(?:\d[ -]*){6}",
    re.I | re.ASCII,
)
_HELP = (
    "For a Tesco list, say “Prepare a basket at Tesco with milk, bread and eggs”. "
    "Review the list on your phone. Only you can check out at Tesco."
)
_BLOCK = "I can't approve or change a Tesco order in chat. No purchase has been made by Jarvis."
_UNAVAILABLE = "I can't confirm a Tesco review on the owner's phone. I haven't placed an order."
_STORE = "https://www.tesco.com/shop/en-GB"
_EVENT = "mobile_app_notification_action"
_pending: asyncio.Task[None] | None = None
_next_review = 0.0
_preview: tuple[float, str, tuple[str, ...]] | None = None


def owner_list() -> dict[str, Any] | None:
    """Short-lived display only. The existing bound phone decision remains authoritative."""
    global _preview
    if _preview is None:
        return None
    until, state, items = _preview
    if time.monotonic() >= until:
        _preview = None
        return None
    return {"state": state, "items": list(items)}


def groceries(raw: str) -> tuple[str, ...]:
    if len(raw) > 150 or not raw.isascii() or _UNSAFE.search(raw):
        return ()
    parts = []
    for index, value in enumerate(raw.split(",")):
        words = value.split()
        if index and words and words[0].lower() == "and":
            words = words[1:]
        item: list[str] = []
        for word in words:
            if word.lower() == "and":
                parts.append(" ".join(item))
                item = []
            else:
                item.append(word)
        parts.append(" ".join(item))
    items = tuple(parts)
    if not 1 <= len(items) <= 10 or not all(
        re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 '%-]{0,38}", s) and re.search("[a-zA-Z]", s)
        for s in items
    ):
        return ()
    return items


def binding() -> dict[str, str]:
    cfg = json.loads(os.environ["JARVIS_TESCO_PHONE"])
    if not isinstance(cfg, dict) or not all(
        isinstance(cfg.get(k), str) and cfg[k]
        for k in ("owner", "registry", "entry", "device", "entity", "service", "socket")
    ):
        raise ValueError("Missing phone registration")
    url = urlsplit(cfg["socket"])
    if (
        url.path != "/api/websocket"
        or url.query
        or url.fragment
        or url.username
        or not url.hostname
        or (
            url.scheme != "wss"
            and not (
                url.scheme == "ws"
                and ipaddress.ip_address(url.hostname) in ipaddress.ip_network("100.64.0.0/10")
            )
        )
        or not re.fullmatch("mobile_app_[a-z0-9_]+", cfg["service"])
    ):
        raise ValueError("Expected private overlay or TLS and a registered phone")
    return cfg


def slug(name: str) -> str:
    text = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    return "mobile_app_" + re.sub("[^a-z0-9]+", "_", text).strip("_")


class Channel:
    def __init__(self, ws: Any, cfg: dict[str, str]):
        self.ws = ws
        self.cfg = cfg
        self.seq = 0
        self.subscription = 0
        self.tag = "jarvis-list-" + secrets.token_hex(12)

    async def command(self, kind: str, **args: Any) -> Any:
        self.seq += 1
        await self.ws.send(json.dumps(dict(id=self.seq, type=kind, **args)))
        while True:
            msg = json.loads(await self.ws.recv())
            if msg.get("type") == "result" and msg.get("id") == self.seq:
                if msg.get("success") is not True:
                    raise ValueError("Home Assistant command failed")
                return msg.get("result")

    async def validate(self) -> None:
        cfg = self.cfg
        user = await self.command("auth/current_user")
        if user["id"] != cfg["owner"] or user.get("is_owner") is not True:
            raise ValueError("Owner changed")
        devices = await self.command("config/device_registry/list")
        matching = [
            d
            for d in devices
            if any(i[0] == "mobile_app" for i in d.get("identifiers", []))
            and slug(d.get("name") or "") == cfg["service"]
        ]
        (device,) = matching
        if (
            device["id"] != cfg["registry"]
            or device.get("disabled_by")
            or cfg["entry"] not in device["config_entries"]
        ):
            raise ValueError("Phone changed")
        entities = await self.command("config/entity_registry/list")
        (target,) = [e for e in entities if e["entity_id"] == cfg["entity"]]
        if (
            target.get("disabled_by")
            or target["platform"] != "mobile_app"
            or target.get("device_id") != cfg["registry"]
            or target.get("config_entry_id") != cfg["entry"]
            or cfg["service"] not in (await self.command("get_services"))["notify"]
        ):
            raise ValueError("Phone unavailable")

    async def subscribe(self) -> None:
        await self.command("subscribe_events", event_type=_EVENT)
        self.subscription = self.seq

    async def notify(
        self, title: str, body: str, actions: list[dict[str, Any]], seconds: int
    ) -> None:
        data = dict(
            tag=self.tag,
            visibility="secret",
            local_only=True,
            timeout=seconds,
            ttl=seconds,
            actions=actions,
            alert_once=True,
            sticky=any(a["action"] == "URI" for a in actions),
        )
        await self.command(
            "call_service",
            domain="notify",
            service=self.cfg["service"],
            service_data=dict(title=title, message=body, data=data),
        )

    async def decision(self, choices: dict[str, str]) -> str:
        while True:
            msg = json.loads(await self.ws.recv())
            if (
                not self.subscription
                or msg.get("type") != "event"
                or msg.get("id") != self.subscription
            ):
                continue
            event = msg.get("event", {})
            data = event.get("data", {})
            ctx = event.get("context", {})
            if (
                event.get("event_type") != _EVENT
                or event.get("origin") != "REMOTE"
                or not isinstance(ctx, dict)
                or ctx.get("user_id") != self.cfg["owner"]
                or ctx.get("parent_id") is not None
                or not isinstance(data, dict)
                or data.get("device_id") != self.cfg["device"]
            ):
                continue
            action = data.get("action")
            if isinstance(action, str) and action in choices:
                return choices[action]


def button(key: str, title: str) -> dict[str, Any]:
    return dict(action=key, title=title, authenticationRequired=True)


async def handoff(channel: Channel, items: tuple[str, ...]) -> None:
    # The sole output is another phone notification. Links open only on manual taps.
    async with asyncio.timeout(600):
        for i, item in enumerate(items):
            actions = [
                dict(
                    button("URI", "Find item"),
                    uri=_STORE + "/search?query=" + quote_plus(item),
                ),
                dict(button("URI", "Tesco"), uri=_STORE),
            ]
            more = "NEXT_" + secrets.token_hex(24)
            if i + 1 < len(items):
                actions.append(button(more, "Next item"))
            await channel.validate()
            await channel.notify(
                f"Tesco {i + 1}/{len(items)} · {item}",
                "List approved. No order placed. Choose items and check out yourself.\n"
                + ", ".join(items),
                actions,
                600,
            )
            if i + 1 < len(items):
                await channel.decision({more: "next"})


async def review(channel: Channel, items: tuple[str, ...], ready: asyncio.Future[bool]) -> None:
    global _preview
    yes = "LIST_" + secrets.token_hex(24)
    no = "NO_" + secrets.token_hex(24)
    deadline = time.monotonic() + 120
    async with asyncio.timeout(120):
        await channel.validate()
        await channel.subscribe()
        await channel.notify(
            "Tesco · list only · no purchase",
            "Proposed items: "
            + ", ".join(items)
            + ". Approve only to see shopping links. Expires in 2 minutes.",
            [button(yes, "Approve list"), button(no, "Decline")],
            120,
        )
        if ready.done():
            return
        ready.set_result(True)
        _preview = (deadline, "waiting", items)
        try:
            decision = await channel.decision({yes: "approve", no: "decline"})
        finally:
            _preview = None
    if decision == "approve":
        _preview = (time.monotonic() + 600, "approved", items)
        asyncio.get_running_loop().call_later(600, owner_list)
        await handoff(channel, items)
    else:
        async with asyncio.timeout(8):
            await channel.validate()
            await channel.notify("Tesco · declined", "Nothing was ordered.", [], 15)


async def deliver(client: Any, items: tuple[str, ...], ready: asyncio.Future[bool]) -> None:
    try:
        cfg = binding()
        async with websockets.connect(
            cfg["socket"], open_timeout=5, close_timeout=2, max_size=30000000, proxy=None
        ) as ws:
            await client._authenticate(ws)
            await review(Channel(ws, cfg), items, ready)
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        RuntimeError,
        websockets.WebSocketException,
    ):
        # Never include payloads, HA responses, action values or personal details in logs.
        return
    finally:
        if not ready.done():
            ready.set_result(False)


async def route(runtime: Any, raw: str) -> PageReply | None:
    global _pending, _next_review
    if not re.search(r"\btesco\b", raw, re.I):
        return None
    if re.match(r"^(?:search |browse |compare prices |find online |read https?://)", raw, re.I):
        return None
    if re.fullmatch(r"(?:how (?:do|can) i (?:use|shop (?:with|at)) tesco|tesco help)", raw, re.I):
        return PageReply(_HELP, True)
    match = _ITEMS.fullmatch(raw)
    if not match:
        if re.search(
            r"\b(?:purchase|buy|order|orders|checkout|basket|approval|submit|groceries|shopping|place|decline|approve|confirm|cancel|pay|authorise|payment|account|check out)\b",
            raw,
            re.I,
        ):
            return PageReply(_BLOCK + " " + _HELP)
        return None
    items = groceries(match[1])
    if not items:
        return PageReply(
            "Please give up to ten simple Tesco grocery items without private details. No action taken."
        )
    if not os.environ.get("JARVIS_TESCO_PHONE"):
        return PageReply(_UNAVAILABLE)
    if (_pending and not _pending.done()) or time.monotonic() < _next_review:
        return PageReply("A Tesco review is pending or was just requested. No new request sent.")
    _next_review = time.monotonic() + 60
    ready: asyncio.Future[bool] = asyncio.get_running_loop().create_future()
    client = getattr(getattr(runtime, "home_connector", None), "client", None)
    if client is None:
        return PageReply(_UNAVAILABLE)
    _pending = asyncio.create_task(deliver(client, items, ready))
    try:
        if await asyncio.wait_for(ready, 9):
            return PageReply(
                "Home Assistant accepted the Tesco list for phone review. Approve the list within two minutes. You still place the order at Tesco.",
                True,
            )
    except TimeoutError:
        _pending.cancel()
    except asyncio.CancelledError:
        _pending.cancel()
        raise
    return PageReply(_UNAVAILABLE)
