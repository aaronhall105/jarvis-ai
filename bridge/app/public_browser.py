"""Explicit public-page reads only. Never pass page text to the agent planner."""

from __future__ import annotations

import asyncio
import base64
import json
import re
import unicodedata
from contextvars import ContextVar
from dataclasses import dataclass
from html.parser import HTMLParser
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx

from app.connectors.base import (
    CapabilityMetadata,
    CapabilityRequest,
    Connector,
    ConnectorResult,
    ProviderStatus,
)
from app.openai_web_search import SafeWebFetcher, assert_public_url

SOCKET = "/run/jarvis-render/render.sock"
INSPECT = CapabilityMetadata(
    "browser.inspect",
    "browser",
    "Read a public web page",
    "Render a user-selected public HTTPS page without account access or actions.",
    required_scopes=frozenset({"web:read"}),
    timeout_seconds=26,
)
_ALLOWED = re.compile(
    r"https://(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}"
    r"(?:/[a-z0-9._~/-]*)?",
    re.I | re.ASCII,
)
_SENSITIVE = re.compile(
    r"(?:^|[./_-])(?:log-out|sign-in|log-in|sign-out|logout|login|signout|signin|auth|oauth|unsubscribe|subscribe|"
    r"reset|confirm|verify|token|checkout|purchase|payments?|delete|remove|register|"
    r"buy|order|pay|submit|cancel|activate|approve|admin|account|cart|basket|password)(?:[./_-]|$)",
    re.I,
)
_COMMAND = re.compile(
    r"(?:(?:hey )?jarvis[, ]+)?(?:(?:please|can you|could you) )?"
    r"(?:browse|go to|visit|open|read|inspect|look at)(?: the (?:website|page))? "
    r"(?P<url>(?:https?://)?[a-z0-9.-]+(?: dot [a-z0-9-]+)*(?:/[^\s]*)?)"
    r"(?: and (?:(?P<op>follow|find|expand) (?P<term>[^\n]{1,80})|(?P<links>list links)))?",
    re.I | re.ASCII,
)
_CAPABILITY = re.compile(r"can you (?:access|use|control) (?:the |a |my )?browser", re.I)
_UNAVAILABLE = "I can't use the public browser right now. I haven't opened a page."


def public_url(value: str, origin: str | None = None) -> str:
    if not isinstance(value, str) or len(value) > 1024 or not _ALLOWED.fullmatch(value):
        raise ValueError("Expected a public HTTPS address without credentials or parameters")
    parsed = urlsplit(value)
    if not parsed.hostname or len(parsed.hostname) > 253 or (origin and parsed.hostname != origin):
        raise ValueError("Only links on the same host are allowed")
    if any(label in ("..", ".") for label in parsed.path.split("/")) or _SENSITIVE.search(
        parsed.path
    ):
        raise ValueError("Use a public reading page")
    return f"https://{parsed.hostname}{parsed.path or '/'}"


@dataclass(frozen=True)
class Visit:
    url: str
    operation: str
    term: str


def parse_visit(text: str) -> Visit | None:
    cleaned = " ".join(text.split()).rstrip(".!?")
    if len(cleaned) > 1200:
        return None
    match = _COMMAND.fullmatch(cleaned)
    if not match:
        if re.match(
            r"^(?:(?:hey )?jarvis[, ]+)?(?:(?:please|can you|could you) )?(?:open|go to|browse|read|visit|inspect|look at)(?: the (?:website|page))? (?:https?://|[a-z0-9-]+\.[a-z])",
            cleaned,
            re.I,
        ):
            raise ValueError("Use a single public address")
        return None
    value = re.sub(" dot ", ".", match["url"], flags=re.I)
    if value.lower().startswith("http://"):
        raise ValueError("HTTPS required")
    if "." not in value and not value.lower().startswith("https://"):
        return None
    if not value.lower().startswith("https://"):
        # Leave Home Assistant entity references with the household router.
        if re.match(
            r"^(?:light|cover|lock|switch|scene|sensor|automation|script|climate|fan|camera|button|valve|person)\.",
            value,
            re.I,
        ):
            return None
        value = "https://" + value
    term = (match["term"] or "").strip(' "“”')
    if match["op"] and not term:
        raise ValueError("Please give the full link name")
    return Visit(
        public_url(value), (match["op"] or ("links" if match["links"] else "read")).lower(), term
    )


class Assets(HTMLParser):
    """Only declared same-host JS and CSS can be preloaded by Core."""

    def __init__(self, url: str):
        super().__init__()
        self.url = url
        self.items: dict[str, str] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag not in ("script", "link") or len(self.items) >= 12:
            return
        fields = dict(attrs)
        if tag == "link" and fields.get("rel") != "stylesheet":
            return
        source = fields.get("href" if tag == "link" else "src")
        if not source or len(source) > 1024:
            return
        kind = "stylesheet" if tag == "link" else "script"
        try:
            target = public_url(urljoin(self.url, source), urlsplit(self.url).hostname)
        except ValueError:
            return
        if target.endswith((".js", ".mjs") if tag == "script" else (".css",)):
            self.items[target] = kind


async def exchange(message: dict[str, Any]) -> dict[str, Any]:
    reader, writer = await asyncio.open_unix_connection(SOCKET, limit=512_000)
    try:
        writer.write(json.dumps(message).encode() + b"\n")
        await writer.drain()
        reply = json.loads(await reader.readline())
        if not isinstance(reply, dict) or "error" in reply:
            raise ValueError("Renderer unavailable")
        return reply
    finally:
        writer.close()
        await writer.wait_closed()


async def fetch_resource(
    fetcher: SafeWebFetcher, url: str, kind: str, limit: int
) -> tuple[str, dict[str, str]]:
    host = urlsplit(url).hostname
    for _ in range(4):
        url = public_url(url, host)
        await assert_public_url(url)
        # Same pinned, cookie-free client as web.fetch. It validates each connection.
        async with fetcher._stateless_stream(url) as response:
            if response.status_code in (301, 302, 303, 307, 308) and kind == "document":
                location = response.headers.get("location")
                if not location:
                    raise ValueError("Missing redirect")
                url = urljoin(url, location)
                continue
            if (
                response.status_code != 200
                or response.headers.get("content-encoding", "identity").lower() != "identity"
            ):
                raise ValueError("Unsupported page response")
            if "attachment" in response.headers.get("content-disposition", "").lower():
                raise ValueError("Downloads are disabled")
            mime = response.headers.get("content-type", "").split(";")[0].strip().lower()
            types = {
                "document": {"text/html"},
                "script": {"application/javascript", "text/javascript"},
                "stylesheet": {"text/css"},
            }
            if mime not in types[kind]:
                raise ValueError("Unsupported media type")
            buf = bytearray()
            async for chunk in response.aiter_raw(chunk_size=65536):
                if len(buf) + len(chunk) > limit:
                    raise ValueError("Resource too large")
                buf.extend(chunk)
            return url, {
                "kind": kind,
                "body": base64.b64encode(buf).decode("ascii"),
                "mime": mime + "; charset=utf-8",
            }
    raise ValueError("Too many redirects")


def plain(value: Any, size: int) -> str:
    if not isinstance(value, str):
        raise ValueError("Invalid browser response")
    normal = " ".join(value.split())
    return "".join(
        c for c in normal if c not in "<>[]" and not unicodedata.category(c).startswith("C")
    )[:size]


async def document(fetcher: SafeWebFetcher, url: str, *, expand: str = "") -> dict[str, Any]:
    final, main = await fetch_resource(fetcher, url, "document", 1_200_000)
    parser = Assets(final)
    await asyncio.to_thread(parser.feed, base64.b64decode(main["body"]).decode("utf-8", "replace"))
    resources = {final: main}
    slots = asyncio.Semaphore(3)

    async def preload(asset: str, kind: str) -> None:
        if asset == final:
            return
        try:
            async with slots, asyncio.timeout(2):
                _, item = await fetch_resource(fetcher, asset, kind, 140_000)
            resources[asset] = item
        except (httpx.HTTPError, ValueError, RuntimeError, OSError):
            return

    async with asyncio.TaskGroup() as group:
        for asset, kind in parser.items.items():
            group.create_task(preload(asset, kind))
    data = await exchange({"url": final, "resources": resources, "expand": expand})
    links = []
    for name, href in data["links"][:80]:
        try:
            target = public_url(href, urlsplit(final).hostname)
        except ValueError:
            continue
        label = plain(name, 100)
        if label and target != final:
            links.append((label, target))
    text = plain(data["text"], 24000)
    if not text and not links:
        raise ValueError("No readable text")
    return {"url": final, "title": plain(data["title"], 180), "text": text, "links": links}


@dataclass(frozen=True)
class PageReply:
    text: str
    success: bool = False


class PublicBrowser(Connector):
    def __init__(self, fetcher: SafeWebFetcher):
        super().__init__(
            provider_id="browser", name="Playwright public browser", capabilities=(INSPECT,)
        )
        self.fetcher = fetcher
        self._visit: ContextVar[Visit | None] = ContextVar("browser_visit", default=None)
        self._slot = asyncio.Lock()

    async def status(self) -> ProviderStatus:
        try:
            async with asyncio.timeout(1):
                ok = (await exchange({"ping": 1})).get("ready") is True
        except (ValueError, OSError, RuntimeError):
            ok = False
        return ProviderStatus(
            provider_id=self.provider_id,
            name=self.name,
            configured=True,
            authenticated=ok,
            healthy=ok,
            scopes=frozenset({"web:read"}) if ok else frozenset(),
            health_reason=None if ok else "Renderer unavailable",
            executable_capabilities=(INSPECT.capability_id,) if ok else (),
        )

    async def execute(
        self, capability: CapabilityMetadata, request: CapabilityRequest
    ) -> ConnectorResult:
        visit = self._visit.get()
        if not visit or capability != INSPECT or request.payload != {"url": visit.url}:
            return ConnectorResult.failed("A direct public browser request is required")
        if self._slot.locked():
            return ConnectorResult.failed("Browser busy")
        async with self._slot:
            try:
                async with asyncio.timeout(24):
                    if visit.operation == "expand":
                        doc = await document(self.fetcher, visit.url, expand=visit.term)
                    else:
                        doc = await document(self.fetcher, visit.url)
                    if visit.operation == "follow":
                        targets = {
                            href
                            for name, href in doc["links"]
                            if name.casefold() == visit.term.casefold()
                        }
                        if len(targets) != 1:
                            return ConnectorResult.failed("No unique matching link")
                        doc = await document(self.fetcher, targets.pop())
                    if visit.operation == "links":
                        excerpt = (
                            ", ".join(name for name, _ in doc["links"][:8])
                            or "No readable same-site links found."
                        )
                    elif visit.operation == "find":
                        match = re.search(re.escape(visit.term), doc["text"], re.I)
                        excerpt = (
                            doc["text"][max(0, match.start() - 110) : match.end() + 220]
                            if match
                            else "No match in the visible text I checked."
                        )
                    else:
                        excerpt = doc["text"][:700]
                    return ConnectorResult.succeeded(
                        {"url": doc["url"], "title": doc["title"], "excerpt": excerpt}
                    )
            except (ValueError, KeyError, TypeError, RuntimeError, OSError, httpx.HTTPError):
                return ConnectorResult.failed("Could not read a public page")

    async def aclose(self) -> None:
        # The external runtime owns the shared fetcher.
        pass

    async def answer(self, registry: Any, visit: Visit, principal: str, voice: bool) -> PageReply:
        """The planner cannot create this per-turn permission or consume page content."""
        permit = self._visit.set(visit)
        try:
            execution = await registry.execute(
                INSPECT.capability_id,
                {"url": visit.url},
                principal_id=principal,
                allowed_scopes=frozenset({"web:read"}),
                refresh_health=True,
            )
        finally:
            self._visit.reset(permit)
        if not execution.success:
            if execution.error == "No unique matching link":
                return PageReply("I couldn't identify a single matching link on that site.")
            return PageReply(
                "I couldn't verify that public page. Try a direct link to a readable page."
            )
        data = execution.data
        url = public_url(data["url"], urlsplit(visit.url).hostname)
        excerpt = plain(data["excerpt"], 320 if voice else 800)
        title = plain(data["title"], 100)
        source = urlsplit(url).hostname if voice else url
        return PageReply(f"From {source} — {title}\n{excerpt}", True)


async def browser_reply(runtime: Any, text: str, principal: str, voice: bool) -> PageReply | None:
    """Handle only standalone, explicit page reads, never a model-supplied URL."""
    browser = getattr(runtime, "public_browser", None)
    if browser is None:
        return None
    from app.browser_requests import browser_task

    task = await browser_task(runtime, text, principal, voice)
    if task is not None:
        return task
    try:
        visit = parse_visit(text)
    except ValueError:
        return PageReply(
            "Please give me a public HTTPS page without account details or query parameters."
        )
    about = _CAPABILITY.fullmatch(text.strip().rstrip("?.!"))
    if visit is None and about is None:
        return None
    if about:
        if not (await browser.status()).available:
            return PageReply(_UNAVAILABLE)
        return PageReply(
            "I can search the web, read public HTTPS pages, expand sections and compare prices. "
            "Private tasks require a connected site and owner review. I can't approve a purchase in chat.",
            True,
        )
    if visit is None:
        return None
    return await browser.answer(runtime.registry, visit, principal, voice)
