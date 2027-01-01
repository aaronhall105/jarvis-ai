import asyncio
from unittest.mock import AsyncMock

import pytest

from app import browser_tesco as tesco
from app import main
from app.owner_shopping import shopping_snapshot


async def test_missing_owner_no_request(monkeypatch):
    reader = AsyncMock()
    monkeypatch.setattr(main, "home_assistant", reader)
    with pytest.raises(main.HTTPException) as exc:
        await main.mobile_owner_shopping(None)
    assert exc.value.status_code in (403, 503)
    reader.rest_request.assert_not_called()


@pytest.mark.parametrize(
    "items,expected",
    [
        ([], []),
        (None, None),
        ([{"status": "unknown", "summary": "bad"}], None),
        ([{"status": "needs_action", "summary": ""}], None),
        ([{"status": "completed"}], []),
        ([{"status": "needs_action", "summary": "Tea", "description": "private"}], ["Tea"]),
    ],
)
async def test_shared_list_read_only(items, expected):
    client = AsyncMock()
    client.rest_request.return_value = {
        "service_response": {"todo.shopping_list": {"items": items}}
    }
    result = await shopping_snapshot(client)
    assert result["shared"] == expected
    client.rest_request.assert_awaited_once_with(
        "POST",
        "/api/services/todo/get_items?return_response",
        json_data={"entity_id": "todo.shopping_list", "status": ["needs_action"]},
    )


async def test_tesco_view_expires_and_survives_list_outage(monkeypatch):
    client = AsyncMock()
    client.rest_request.side_effect = TimeoutError()
    monkeypatch.setattr(tesco, "_preview", (tesco.time.monotonic() + 30, "approved", ("Tea",)))
    assert await shopping_snapshot(client) == {
        "shared": None,
        "tesco": {"items": ["Tea"], "state": "approved"},
    }
    monkeypatch.setattr(tesco, "_preview", (tesco.time.monotonic() - 1, "approved", ("Tea",)))
    assert tesco.owner_list() is None


async def test_rejected_proposal_does_not_remain(monkeypatch):
    channel = AsyncMock()

    async def decline(_):
        assert tesco.owner_list() == {"items": ["Tea"], "state": "waiting"}
        return "decline"

    channel.decision.side_effect = decline
    monkeypatch.setattr(tesco, "_preview", None)
    await tesco.review(channel, ("Tea",), asyncio.get_running_loop().create_future())
    assert tesco.owner_list() is None


def test_pairing_hint_is_bound_and_never_a_bearer():
    from app.owner_pairing import setup_page

    address = "https://test.synthetic.ts.net:18811"
    secret = "example" * 8
    page = setup_page(address, secret)
    assert page and "jarvis://owner/connect?" in page and secret not in page
    assert setup_page(address, "short") is None
    assert setup_page(address + "/bad", secret) is None
    assert setup_page("https://elsewhere.example:18811", secret) is None
    assert setup_page(address, secret + "changed") != page
