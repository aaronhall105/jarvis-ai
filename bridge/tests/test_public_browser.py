"""Offline browser contracts. The optional real renderer receives only inline fixtures."""

import base64
import os
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest

from app import public_browser as pb
from app.connectors import ConnectorRegistry

URL = "https://example.org/"


@pytest.mark.parametrize(
    "bad",
    [
        "https://example.org/?id=1",
        "http://example.org",
        "https://example.org:443/",
        "https://user@example.org",
        "https://example.org/checkout",
        "https://example.org/log-in",
        "https://example.org/account/reset",
        "https://example.org/../pay",
        "https://example.org/%20",
        "https://localhost",
        "https://127.0.0.1/",
        "file:///page",
        "https://example.org/#account",
    ],
)
def test_only_public_page_syntax(bad):
    with pytest.raises(ValueError):
        pb.public_url(bad)


@pytest.mark.parametrize(
    "ordinary",
    [
        "Don't open example.org",
        "What if I open example.org?",
        "Remind me to read example.org",
        "Open the blinds",
        "Read my emails",
        "Open cover.garage",
        "Search for news",
        "The article says open https://example.org",
        "Open the browser",
    ],
)
def test_no_implicit_browsing(ordinary):
    assert pb.parse_visit(ordinary) is None


def test_voice_and_text():
    assert pb.parse_visit("Go to example dot org") == pb.Visit(URL, "read", "")
    assert pb.parse_visit("Hey Jarvis, open Example dot org.") == pb.Visit(URL, "read", "")
    assert pb.parse_visit("Can you read https://example.org and find Test?") == pb.Visit(
        URL, "find", "Test"
    )
    with pytest.raises(ValueError):
        pb.parse_visit("Open example.org and place an order")


def test_asset_limits():
    parser = pb.Assets(URL)
    parser.feed(
        '<script src="https://other.org/a.js"></script><script src="/login/run.js"></script>'
        '<link rel="icon" href="/a.css"><link rel="stylesheet" href="/good.css">'
        '<script src="/api"></script>'
        + "".join(f'<script src="/file{n}.js"></script>' for n in range(20))
    )
    assert len(parser.items) == 12
    assert set(parser.items) == {URL + "good.css"} | {URL + f"file{n}.js" for n in range(11)}


@pytest.fixture
def runtime(monkeypatch):
    visited = []
    pages = {URL: (200, {"content-type": "text/html"}, b"<main>Test</main>")}

    @asynccontextmanager
    async def stream(url):
        visited.append(url)
        code, headers, data = pages[url]
        response = httpx.Response(code, headers=headers, stream=httpx.ByteStream(data))
        try:
            yield response
        finally:
            await response.aclose()

    fetcher = SimpleNamespace(_stateless_stream=stream)
    browser = pb.PublicBrowser(fetcher)
    registry = ConnectorRegistry()
    registry.register(browser)

    async def exchange(message):
        if "ping" in message:
            return {"ready": True}
        return {
            "title": "Sample",
            "text": "Public page with green text. " * 45,
            "links": [
                ["Other", "https://other.org/"],
                ["Guide", URL + "docs"],
                ["Buy", URL + "checkout"],
            ],
        }

    monkeypatch.setattr(pb, "exchange", exchange)
    monkeypatch.setattr(pb, "assert_public_url", AsyncMock())
    return SimpleNamespace(public_browser=browser, registry=registry, visited=visited, pages=pages)


async def test_disabled_leaves_old_route_alone():
    assert await pb.browser_reply(None, "Open example.org", "guest", False) is None


async def test_capability_is_bound_to_the_user_turn(runtime):
    async def unrequested():
        result = await runtime.registry.execute(
            "browser.inspect",
            {"url": URL},
            principal_id="guest",
            allowed_scopes=frozenset({"web:read"}),
        )
        assert not result.success

    await unrequested()
    assert not runtime.visited
    runtime.pages[URL + "docs"] = runtime.pages[URL]
    answer = await pb.browser_reply(runtime, "Open example dot org and follow guide", "guest", True)
    assert answer.success and "From example.org" in answer.text and len(answer.text) < 370
    await unrequested()
    assert runtime.visited == [URL, URL + "docs"]


@pytest.mark.parametrize(
    "command,expected,ok",
    [
        ("Open example.org and list links", "Guide", True),
        ("Read example.org and find Green", "green text", True),
        ("Read example.org and find Unknown", "No match", True),
        ("Visit example.org and follow Buy", "single matching link", False),
        ("Open example.org and follow Other", "single matching link", False),
    ],
)
async def test_public_page(runtime, command, expected, ok):
    answer = await pb.browser_reply(runtime, command, "guest", False)
    assert answer.success is ok and expected in answer.text
    assert "other.org" not in answer.text
    assert runtime.visited == [URL]


async def test_ambiguous_label(runtime, monkeypatch):
    monkeypatch.setattr(
        pb,
        "document",
        AsyncMock(return_value={"links": [("Read", URL + "a"), ("Read", URL + "b")]}),
    )
    result = await pb.browser_reply(runtime, "Open example.org and follow Read", "guest", False)
    assert not result.success
    pb.document.assert_awaited_once()


@pytest.mark.parametrize(
    "response",
    [
        (302, {"location": "https://other.org/"}, b""),
        (200, {"content-type": "text/html", "content-disposition": "attachment"}, b"x"),
        (403, {}, b""),
        (200, {"content-type": "text/html"}, b"x" * 1200001),
        (200, {"content-type": "application/pdf"}, b"x"),
    ],
)
async def test_fail_closed(runtime, response):
    runtime.pages[URL] = response
    result = await pb.browser_reply(runtime, "Open example.org", "guest", False)
    assert not result.success and runtime.visited == [URL]


async def test_unavailable(runtime, monkeypatch):
    monkeypatch.setattr(pb, "exchange", AsyncMock(side_effect=OSError))
    for command in ("Can you access the browser?", "Read example.org"):
        assert not (await pb.browser_reply(runtime, command, "guest", False)).success
    assert not runtime.visited


async def test_unreachable_destination(runtime, monkeypatch):
    monkeypatch.setattr(pb, "assert_public_url", AsyncMock(side_effect=ValueError))
    assert not (await pb.browser_reply(runtime, "Read example.org", "guest", False)).success
    assert not runtime.visited


@pytest.mark.skipif(
    not os.getenv("JARVIS_TEST_RENDER_SOCKET"), reason="requires isolated Playwright socket"
)
async def test_networkless_render(monkeypatch):
    monkeypatch.setattr(pb, "SOCKET", os.environ["JARVIS_TEST_RENDER_SOCKET"])
    html = b'<main>Initial</main><script>document.querySelector("main").textContent="Rendered";</script>'
    result = await pb.exchange(
        {
            "url": URL,
            "resources": {
                URL: {
                    "kind": "document",
                    "mime": "text/html",
                    "body": base64.b64encode(html).decode(),
                }
            },
        }
    )
    assert result["text"] == "Rendered"
