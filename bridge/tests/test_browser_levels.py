"""Synthetic sites only. Never supply real account or checkout information."""

from types import SimpleNamespace
from unittest.mock import AsyncMock
import pytest
from app import public_browser as pb
from app.connectors import ConnectorRegistry
from app import browser_owner as owner, browser_review as br
import base64, os, time, asyncio


@pytest.fixture
def runtime():
    registry = ConnectorRegistry()
    browser = pb.PublicBrowser(None)
    registry.register(browser)
    search = AsyncMock(
        return_value={
            "success": True,
            "data": {
                "searched": True,
                "answer": "Today’s report",
                "sources": [{"url": "https://example.org/", "title": "Report"}],
            },
        }
    )
    return SimpleNamespace(public_browser=browser, registry=registry, search=search)


async def test_headlines(runtime):
    reply = await pb.browser_reply(runtime, "What's today's top news?", "guest", False)
    assert reply.success
    assert reply.text == "Today’s report\nSources include https://example.org/"
    runtime.search.assert_awaited_once()


async def test_no_evidence(runtime):
    runtime.search.return_value["data"]["sources"] = []
    assert not (
        await pb.browser_reply(runtime, "Search the web for UK news", "guest", False)
    ).success


async def test_preview_not_purchase(runtime, monkeypatch, tmp_path):
    from app import browser_review as br

    monkeypatch.setattr(br, "INBOX", tmp_path / "requests")
    answer = await pb.browser_reply(
        runtime, "Prepare a basket at Market with two apples", "guest", False
    )
    assert "review" in answer.text and "sent" in answer.text
    runtime.search.assert_not_called()
    assert len(br.pending()) == 1
    assert not (
        await pb.browser_reply(runtime, "Approve browser request 123", "guest", False)
    ).success


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(br, "INBOX", tmp_path / "inbox")
    monkeypatch.setattr(owner, "VAULT", tmp_path / "vault")

    class Fake:
        profile = owner.Profile(
            "market", "https://example.org", "fixture", "x" * 20, int(time.time()) + 3600
        )

        def __init__(self):
            self.sent = []
            self.mutate = None
            self.until = int(time.time()) + 240

        async def request(self, route, payload, key=""):
            self.sent.append(route)
            if route == "read":
                return dict(
                    status="read", request_hash=owner.fingerprint(payload), result="fixture"
                )
            if route == "preview":
                row = dict(
                    status="preview",
                    quote_id="quote",
                    revision="v1",
                    expires=self.until,
                    action=payload["task"],
                    account=self.profile.account,
                    request_hash=owner.fingerprint(payload),
                    total_minor=432,
                    currency="GBP",
                    recurring=False,
                    recipient="market",
                    details={
                        "items": [{"name": "apple", "quantity": 2}],
                        "fields": {"title": "test"},
                        "body": "draft",
                    },
                )
                if len(self.sent) > 1 and self.mutate:
                    row.update(self.mutate)
                return row
            if route == "commit":
                assert key == payload["review_id"]
                return dict(status="accepted", review_id=key)
            return dict(**payload, status="confirmed", receipt_id="R1")

    return Fake()


def queue(task="order"):
    proposal = br.Proposal("market", task, "two apples")
    br.stage(proposal)
    br.stage(proposal)
    (row,) = br.pending()
    return row


def accept(question):
    return (
        question.split("Type ")[1].split(" to send")[0]
        if question.startswith("Type ")
        else question.split("type ")[1].strip()
    )


@pytest.mark.parametrize("task", sorted(owner.WRITES))
async def test_one_commit_after_approval(site, task):
    row = queue(task)
    assert "Confirmed" in await owner.review(site, *row, accept)
    assert site.sent == ["preview", "preview", "commit", "receipt"]
    with pytest.raises(ValueError):
        await owner.review(site, *row, accept)
    assert site.sent.count("commit") == 1


@pytest.mark.parametrize("task", sorted(owner.READS))
async def test_private_read(site, task):
    row = queue(task)
    assert "completed" in await owner.review(site, *row, accept)
    assert site.sent == ["read"]


@pytest.mark.parametrize("wrong", ["yes", "approve", "APPROVE", "", "APPROVE all", "Reject"])
async def test_no_blanket_consent(site, wrong):
    await owner.review(site, *queue(), lambda q: accept(q) if q.startswith("Type") else wrong)
    assert site.sent == ["preview"]


@pytest.mark.parametrize(
    "delta",
    [
        {"recipient": "other"},
        {"details": {"items": [{"name": "banana", "quantity": 1}]}},
        {"total_minor": 433},
        {"account": "another"},
        {"revision": "v2"},
        {"expires": 1},
        {"recurring": True},
        {"currency": "USD"},
    ],
)
async def test_quote_change_never_commits(site, delta):
    site.mutate = delta
    with pytest.raises(ValueError):
        await owner.review(site, *queue(), accept)
    assert "commit" not in site.sent


async def test_expired_or_declined(site, monkeypatch):
    row = queue()
    br.claim(row[0], row[2], row[1], "declined")
    with pytest.raises(ValueError):
        await owner.review(site, *row, accept)
    monkeypatch.setattr(time, "time", lambda: row[1] + 601)
    assert br.pending() == []
    with pytest.raises(ValueError):
        await owner.review(site, *row, accept)
    assert site.sent == []


async def test_timeout_unknown_never_retries(site):
    row = queue()
    orig = site.request

    async def fail(route, *args):
        response = await orig(route, *args)
        if route == "receipt":
            raise TimeoutError
        return response

    site.request = fail
    assert "unknown" in await owner.review(site, *row, accept)
    assert site.sent.count("commit") == 1 and not br.pending()


def test_sealed_credentials(site):
    owner.save_profile(site.profile, "a synthetic vault phrase")
    path = owner.profile_path("market")
    assert site.profile.bearer.encode() not in path.read_bytes()
    assert owner.load_profile("market", "a synthetic vault phrase") == site.profile
    from cryptography.fernet import InvalidToken

    with pytest.raises(InvalidToken):
        owner.load_profile("market", "wrong vault password")
    with pytest.raises(ValueError):
        owner.profile_path("../outside")


@pytest.mark.parametrize(
    "text",
    [
        "Don't prepare a basket at Market with apples",
        "What if I ordered something?",
        "Approve this order",
        "Confirm browser order",
        "I did not ask to order this",
    ],
)
def test_no_ambient_authority(text):
    assert br.parse(text) is None


async def test_compare(runtime, monkeypatch):
    mock = AsyncMock(
        side_effect=[
            pb.PageReply("Title\nProduct £1.49", True),
            pb.PageReply("Title\nProduct £2.49", True),
        ]
    )
    monkeypatch.setattr(runtime.public_browser, "answer", mock)
    result = await pb.browser_reply(
        runtime, "Compare prices on example.org and example.net", "guest", False
    )
    assert "£1.49" in result.text and "£2.49" in result.text and result.success


@pytest.mark.skipif(not os.getenv("JARVIS_TEST_RENDER_SOCKET"), reason="needs isolated Firefox")
async def test_offline_disclosure(monkeypatch):
    monkeypatch.setattr(pb, "SOCKET", os.environ["JARVIS_TEST_RENDER_SOCKET"])
    url = "https://example.org/"
    html = b'<main><details><summary>FAQ</summary>More information</details><button type="submit">Buy</button></main>'
    msg = {
        "url": url,
        "resources": {
            url: {"kind": "document", "mime": "text/html", "body": base64.b64encode(html).decode()}
        },
    }
    assert "More information" in (await pb.exchange(dict(msg, expand="FAQ")))["text"]
    with pytest.raises(ValueError):
        await pb.exchange(dict(msg, expand="Buy"))


@pytest.mark.skipif(not os.getenv("JARVIS_TEST_RENDER_SOCKET"), reason="needs isolated Firefox")
async def test_private_draft_without_submission(site, monkeypatch):
    import httpx
    from dataclasses import replace

    monkeypatch.setattr(pb, "SOCKET", os.environ["JARVIS_TEST_RENDER_SOCKET"])
    monkeypatch.setattr(owner, "assert_public_url", AsyncMock())
    calls = []

    def handle(req):
        calls.append(req.method)
        assert (
            req.url.path == "/settings"
            and req.headers["Authorization"] == "Bearer " + site.profile.bearer
        )
        return httpx.Response(
            200,
            headers={"content-type": "text/html"},
            stream=httpx.ByteStream(
                b'<form method="post"><label>Title<input type="text"></label></form><script>document.body.innerHTML=""</script>'
            ),
        )

    monkeypatch.setattr(owner, "_PinnedPublicTransport", lambda: httpx.MockTransport(handle))
    profile = replace(site.profile, page_path="/settings")
    assert "No submission" in await owner.private_page(
        profile, br.Proposal("market", "form", "Title=Test")
    )
    assert calls == ["GET"]


async def test_owner_private_read_cancel(site):
    assert "Not submitted" in await owner.review(site, *queue("read orders"), lambda _: "yes")
    assert not site.sent


async def test_concurrent_reviews(site):
    r = queue()
    result = await asyncio.gather(
        *(owner.review(site, *r, accept) for _ in range(2)), return_exceptions=True
    )
    assert sum(isinstance(x, ValueError) for x in result) == 1
    assert site.sent.count("commit") == 1


async def test_pinned_transport_contract(site, monkeypatch):
    """Use the real provider adapter with an isolated HTTP transport."""
    import httpx
    import json

    mock = site.request
    routes = []

    async def route(req):
        assert req.url.host == "example.org" and req.method == "POST"
        action = req.url.path.rsplit("/", 1)[-1]
        routes.append(action)
        data = json.loads(req.content)
        if action == "commit":
            assert req.headers["If-Match"] == '"v1"'
            assert req.headers["Idempotency-Key"] == data["review_id"]
        result = await mock(action, data, req.headers.get("Idempotency-Key", ""))
        result.update(version=owner.VERSION, account=site.profile.account)
        return httpx.Response(
            200,
            headers={"content-type": "application/json"},
            stream=httpx.ByteStream(json.dumps(result).encode()),
        )

    monkeypatch.setattr(owner, "assert_public_url", AsyncMock())
    monkeypatch.setattr(owner, "_PinnedPublicTransport", lambda: httpx.MockTransport(route))
    assert "Confirmed" in await owner.review(owner.Provider(site.profile), *queue(), accept)
    assert routes == ["preview", "preview", "commit", "receipt"]


async def test_expiry_during_approval(site, monkeypatch):
    start = time.time()

    def wait(prompt):
        if "APPROVE " in prompt:
            monkeypatch.setattr(time, "time", lambda: start + 630)
        return accept(prompt)

    with pytest.raises(ValueError):
        await owner.review(site, *queue(), wait)
    assert "commit" not in site.sent


@pytest.mark.parametrize(
    "request_text",
    [
        "Prepare a basket",
        "Please draft my order at Market",
        "Can you prepare a form at Market with",
        "Draft the account change",
        "Prepare a payment",
        "Prepare a cancellation",
    ],
)
async def test_incomplete_proposal_needs_clarification(runtime, request_text, monkeypatch):
    def unexpected_stage(*args):
        pytest.fail("An incomplete request must not stage a proposal")

    monkeypatch.setattr(br, "stage", unexpected_stage)
    reply = await pb.browser_reply(runtime, request_text, "guest", True)
    assert reply is not None and not reply.success
    assert "No action taken" in reply.text
    runtime.search.assert_not_awaited()


async def test_unrelated_draft_stays_in_conversation(runtime):
    assert await pb.browser_reply(runtime, "Draft a formal letter", "guest", False) is None
