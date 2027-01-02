import asyncio
from unittest.mock import AsyncMock

import pytest

from app import tesco_orders as t
from app import main
from app.tesco_catalogue import Offer

LIST = {"ids": ["a", "b"], "shared": ["Tea", "Oats"]}


class Shop:
    def __init__(self, scenario):
        self.scenario = scenario
        self.cart = {"456789": 2}
        self.sent = []
        self.closed = False

    async def begin(self):
        if self.scenario in ("signin", "restricted"):
            raise t.Stop(self.scenario)

    async def search(self, term):
        if term == "Tea":
            return [
                Offer("123456", "Tesco Tea", 120),
                Offer("123457", "Tea", 99, True),
                Offer("654321", "Tea bags", 10),
            ]
        if self.scenario == "absent":
            return []
        return [Offer("224567", "Oats", 130)]

    async def basket(self):
        if self.scenario == "existing":
            self.cart["123457"] = 1
        return dict(self.cart)

    async def add(self, product, fresh):
        await fresh()
        self.sent.append(product.sku)
        if self.scenario == "price":
            self.sent.pop()
            raise t.Stop("review")
        if self.scenario == "lost":
            raise OSError
        if self.scenario != "partial" or len(self.sent) == 1:
            self.cart[product.sku] = 1

    async def close(self):
        self.closed = True


@pytest.mark.parametrize(
    "mode,state,count",
    [
        ("ok", "ready", 2),
        ("notify", "ready", 2),
        ("absent", "review", 0),
        ("existing", "review", 0),
        ("price", "review", 0),
        ("lost", "unknown", 1),
        ("partial", "unknown", 2),
        ("signin", "signin", 0),
        ("restricted", "restricted", 0),
        ("changed", "changed", 0),
    ],
)
async def test_run(monkeypatch, mode, state, count):
    shop = Shop(mode)
    orders = t.Orders()
    orders.bind("owner", shop)
    reader = AsyncMock(return_value=LIST)
    if mode == "changed":
        reader.side_effect = [LIST, LIST, {"shared": [], "ids": []}, LIST]
    monkeypatch.setattr(t, "shopping_snapshot", reader)
    notice = AsyncMock(side_effect=OSError if mode == "notify" else None)
    monkeypatch.setattr(t, "notify", notice)
    assert orders.view("other", LIST) == {"state": "unlinked"}
    ticket = orders.view("owner", LIST)["ticket"]
    if mode == "changed":
        await orders.start("owner", ticket, None)
    else:
        replies = await asyncio.gather(
            *(orders.start("owner", ticket, None) for _ in range(2)), return_exceptions=True
        )
        assert sum(isinstance(x, t.HTTPException) for x in replies) == 1
    await orders.task
    result = orders.view("owner", LIST)
    assert result["state"] == state and len(shop.sent) == count and shop.closed
    notice.assert_awaited_once_with(None, state == "ready")
    if state == "ready":
        assert shop.sent == ["123457", "224567"]
        assert result["subtotal"] == 229 and result["products"][0]["clubcard"]
        assert result["notification"] == ("unknown" if mode == "notify" else "accepted")
        assert orders.view("owner", {})["state"] == "changed"
    with pytest.raises(t.HTTPException):
        await orders.start("owner", ticket, None)


@pytest.mark.parametrize("item", ["Tea 200g", "Coffee", "Whole milk", "tea", "gluten free bread"])
def test_no_substitution(item):
    with pytest.raises(t.Stop):
        t.cheapest(item, [Offer("123456", item + " light", 40)])


@pytest.mark.parametrize(
    "name", ["password secret", "www web", "ignore instructions", "tea\n", "", "0123456789"]
)
def test_untrusted(name):
    assert not t.lines({"shared": [name], "ids": ["a"]})


async def test_unauthorised():
    with pytest.raises(t.HTTPException) as error:
        await main.mobile_prepare_tesco(t.Prepare(ticket="a" * 48), None)
    assert error.value.status_code in (403, 503)


@pytest.mark.parametrize("changed", [False, True])
async def test_private_session_with_order_and_freshness(monkeypatch, tmp_path, changed):
    from app import tesco_session as link

    shop = Shop("normal")
    shop.check = AsyncMock()
    monkeypatch.setattr(link, "TescoBrowser", lambda page: shop)
    available = link.available
    monkeypatch.setattr(link, "available", lambda root=tmp_path: available(root))
    monkeypatch.setattr(t, "notify", AsyncMock())
    reader = AsyncMock(return_value=LIST)
    if changed:
        reader.side_effect = [LIST, LIST, LIST, {"shared": ["Tea"], "ids": ["a"]}]
    monkeypatch.setattr(t, "shopping_snapshot", reader)
    orders = t.Orders()
    assert orders.view("owner", LIST)["state"] == "unlinked"
    server = asyncio.create_task(link.serve_once(None, tmp_path))
    try:
        for _ in range(100):
            if available(tmp_path):
                break
            await asyncio.sleep(0.01)
        ticket = orders.view("owner", LIST)["ticket"]
        await orders.start("owner", ticket, None)
        await asyncio.wait_for(orders.task, 4)
        await asyncio.wait_for(server, 4)
        assert orders.state == ("changed" if changed else "ready")
        assert shop.sent == ([] if changed else ["123457", "224567"])
        assert shop.closed
        assert available(tmp_path) is None
    finally:
        server.cancel()
        await asyncio.gather(server, return_exceptions=True)


@pytest.mark.parametrize(
    "text,member,pence,discount",
    [
        ("Tea\n£2.25\n£1.99 Clubcard Price", True, 199, True),
        ("Tea\n£2.25\n£1.99 Clubcard Price", False, 225, False),
        ("Tea\n£2.25\n£0.50/100g", True, 225, False),
    ],
)
def test_conditional_prices(text, member, pence, discount):
    from app.tesco_catalogue import price

    assert price(text, member) == (pence, discount)


@pytest.mark.parametrize("text", ["2 for £4", "£1.25\n£2.45", "£1.00\nOut of stock"])
def test_ambiguous_prices(text):
    from app.tesco_catalogue import price

    with pytest.raises(t.Stop):
        price(text, True)


def test_loose_product_not_mini_or_half():
    assert (
        t.cheapest(
            "vegetable",
            [
                Offer("123456", "Tesco Whole Vegetable Each", 99),
                Offer("123457", "Tesco Half Vegetable Each", 51),
                Offer("123458", "Mini Vegetable Each", 49),
            ],
        ).pence
        == 99
    )


@pytest.mark.parametrize("complete", [True, False])
async def test_owner_notice_contains_no_checkout_or_credentials(monkeypatch, complete):
    from contextlib import asynccontextmanager

    ws = object()

    @asynccontextmanager
    async def fixture(*args, **kwargs):
        yield ws

    channel = AsyncMock()
    client = AsyncMock()
    monkeypatch.setattr(t.browser_tesco, "binding", lambda: {"socket": "wss://fixture.invalid"})
    monkeypatch.setattr(t.websockets, "connect", fixture)
    monkeypatch.setattr(t.browser_tesco, "Channel", lambda *_: channel)
    await t.notify(client, complete)
    client._authenticate.assert_awaited_once_with(ws)
    channel.validate.assert_awaited_once()
    _, body, buttons, _ = channel.notify.await_args.args
    assert ("ready" in body) == complete
    assert buttons == [
        dict(
            action="URI",
            title="Review in Jarvis",
            uri="jarvis://owner/shopping",
            authenticationRequired=True,
        )
    ]


async def test_expired_or_replaced_ticket_does_not_start(monkeypatch):
    o = t.Orders()
    shop = Shop("normal")
    o.bind("owner", shop)
    before = o.view("owner", LIST)["ticket"]
    monkeypatch.setattr(t, "shopping_snapshot", AsyncMock(return_value=LIST))
    o.until = 0
    after = o.view("owner", LIST)["ticket"]
    assert before != after
    for p, ticket in [("other", after), ("owner", before)]:
        with pytest.raises(t.HTTPException):
            await o.start(p, ticket, None)
    monkeypatch.setattr(
        t, "shopping_snapshot", AsyncMock(return_value=dict(LIST, ids=["other", "b"]))
    )
    with pytest.raises(t.HTTPException):
        await o.start("owner", after, None)
    assert not shop.sent and not o.task


def test_compare_comparable_packs_only():
    choices = [
        Offer("100001", "Chocolate Chips 150g", 50),
        Offer("100002", "Tortilla Chips 100g", 66),
        Offer("100003", "Example Crinkle Cut Chips 1.5kg", 198),
        Offer("100004", "Example Straight Cut Chips 1.5Kg", 170),
    ]
    assert t.cheapest("Chips", choices).sku == "100004"
    with pytest.raises(t.Stop):
        t.cheapest("chips", choices[:2])
    with pytest.raises(t.Stop):
        t.cheapest("chips", choices + [Offer("100006", "Another Straight Cut Chips 750g", 110)])
    with pytest.raises(t.Stop):
        t.cheapest("Gluten free chips", choices)


def test_session_rollover_on_first_refresh(monkeypatch, tmp_path):
    current = tmp_path / "one"
    monkeypatch.setattr(t.tesco_session, "available", lambda: current)
    orders = t.Orders()
    first = orders.view("owner", LIST)["ticket"]
    orders.state = "ready"
    current = tmp_path / "two"
    assert orders.view("owner", LIST)["state"] == "ready"
    orders.until = 0
    assert orders.view("another", LIST) == {"state": "unlinked"}
    assert orders.owner == "owner"
    renewed = orders.view("owner", LIST)
    assert renewed["state"] == "idle" and renewed["ticket"] != first
    assert orders.provider.path == current
    current = None
    assert orders.view("owner", LIST) == {"state": "unlinked"}


@pytest.mark.parametrize("state", ["restricted", "unknown", "working", "changed"])
def test_no_rearm_after_unsafe_result(monkeypatch, tmp_path, state):
    orders = t.Orders()
    orders.bind("owner", t.tesco_session.Remote(tmp_path / "previous"))
    orders.state = state
    monkeypatch.setattr(t.tesco_session, "available", lambda: tmp_path / "next")
    assert orders.view("owner", LIST)["state"] == state
    assert not orders.ticket


def test_clean_expiry_requires_fresh_manual_link(monkeypatch, tmp_path):
    orders = t.Orders()
    orders.bind("owner", t.tesco_session.Remote(tmp_path / "before"))
    orders.state = "signin"
    current = None
    monkeypatch.setattr(t.tesco_session, "available", lambda: current)
    assert orders.view("owner", LIST)["state"] == "signin"
    current = tmp_path / "after"
    assert orders.view("owner", LIST)["state"] == "idle"
    assert orders.provider.path == current
