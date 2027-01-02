"""Owner food transfers use an in-memory HA fixture and an offline HTTP transport."""

import asyncio
import json
from unittest.mock import AsyncMock

import httpx
import pytest
from fastapi import HTTPException

from app import main

LANDING = "https://graph.whisk.com/v1/lists/transfers/" + "1" * 32 + "/landing"


async def test_mobile_owner_required(monkeypatch):
    monkeypatch.setattr(main, "shopping_snapshot", AsyncMock())
    with pytest.raises(HTTPException) as err:
        await main.mobile_food_transfer({"ticket": "1" * 48}, None)
    assert err.value.status_code in (403, 503)
    main.shopping_snapshot.assert_not_called()


@pytest.fixture
def setup_food(monkeypatch):
    from app import food_transfer as food

    snapshot = {"shared": ["2 l milk", "Tea"], "ids": ["x", "y"], "tesco": {"private": 1}}
    sent = []

    def send(req):
        sent.append(req)
        return httpx.Response(200, json={"landingUrl": LANDING, "private": True})

    monkeypatch.setenv("JARVIS_FOOD_TRANSFER_TOKEN", "synthetic")
    monkeypatch.setattr(main, "_require_mobile_integration_principal", lambda token: token)
    monkeypatch.setattr(
        main, "shopping_snapshot", AsyncMock(side_effect=lambda *a, **kw: snapshot.copy())
    )
    monkeypatch.setattr(
        main.tesco_control, "control", AsyncMock(return_value={"state": "restricted"})
    )
    monkeypatch.setattr(main.tesco_orders.orders, "view", lambda *_: {"state": "unlinked"})
    monkeypatch.setattr(food, "_tickets", {})
    monkeypatch.setattr(food, "_transport", httpx.MockTransport(send))
    return snapshot, sent


async def review():
    response = await main.mobile_owner_shopping("owner", True)
    assert "no-store" in response.headers["Cache-Control"]
    return json.loads(response.body)


async def test_no_credential_no_offer(setup_food, monkeypatch):
    monkeypatch.delenv("JARVIS_FOOD_TRANSFER_TOKEN")
    assert "foodTicket" not in await review()
    assert not setup_food[1]


async def test_confirmed_review_sends_text_once(setup_food):
    snapshot, sent = setup_food
    command = {"ticket": (await review())["foodTicket"]}
    assert not sent
    with pytest.raises(HTTPException):
        await main.mobile_food_transfer(command, "other")
    results = await asyncio.gather(
        *(main.mobile_food_transfer(command, "owner") for _ in range(2)), return_exceptions=True
    )
    assert sorted(r.status_code for r in results) == [200, 409]
    response = next(r for r in results if r.status_code == 200)
    assert json.loads(response.body) == {"landingUrl": LANDING}
    assert "no-store" in response.headers["Cache-Control"]
    (req,) = sent
    assert str(req.url) == "https://graph.whisk.com/v1/lists/transfers"
    assert req.method == "POST" and req.headers["authorization"] == "Token synthetic"
    assert json.loads(req.content) == {"rawItems": snapshot["shared"]}
    assert "cookie" not in req.headers


@pytest.mark.parametrize("case", ["edit", "replace", "expire", "disabled", "inject", "outage"])
async def test_never_share_a_changed_or_invalid_review(setup_food, monkeypatch, case):
    from app import food_transfer as food

    snapshot, sent = setup_food
    command = {"ticket": (await review())["foodTicket"]}
    if case == "edit":
        snapshot["shared"][0] = "changed"
    elif case == "replace":
        snapshot["ids"][1] = "z"
    elif case == "expire":
        monkeypatch.setattr(food, "_now", lambda: float("inf"))
    elif case == "disabled":
        monkeypatch.delenv("JARVIS_FOOD_TRANSFER_TOKEN")
    elif case == "inject":
        command["rawItems"] = ["new"]
    else:
        snapshot["shared"] = None
    with pytest.raises(HTTPException) as err:
        await main.mobile_food_transfer(command, "owner")
    assert err.value.status_code in (400, 409, 503)
    assert not sent


@pytest.mark.parametrize("case", ["redirect", "timeout", "bad", "oversize", "limit", "invalid"])
async def test_provider_failure_never_retries_or_returns_untrusted_link(
    setup_food, monkeypatch, case
):
    from app import food_transfer as food

    _, sent = setup_food

    def provider(req):
        sent.append(req)
        if case == "timeout":
            raise httpx.ReadTimeout("private")
        if case == "redirect":
            return httpx.Response(307, headers={"Location": "https://other.invalid/path"})
        if case == "oversize":
            return httpx.Response(200, json={"landingUrl": LANDING, "data": "A" * 66000})
        if case == "invalid":
            return httpx.Response(200, content=b"invalid")
        return httpx.Response(
            429 if case == "limit" else 200, json={"landingUrl": LANDING + "?private"}
        )

    monkeypatch.setattr(food, "_transport", httpx.MockTransport(provider))
    command = {"ticket": (await review())["foodTicket"]}
    for expected in (502, 409):
        with pytest.raises(HTTPException) as err:
            await main.mobile_food_transfer(command, "owner")
        assert err.value.status_code == expected and "private" not in str(err.value)
    assert len(sent) == 1
