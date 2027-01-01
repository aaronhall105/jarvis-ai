import asyncio, json
from contextlib import asynccontextmanager
from unittest.mock import AsyncMock
from app import browser_tesco as tesco
from types import SimpleNamespace
import pytest
from app import public_browser as pb
from app import browser_review as br


@pytest.mark.parametrize(
    "text",
    [
        "Prepare a basket at Tesco with milk, bread and eggs",
        "Prepare a Tesco basket with milk",
        "Prepare a shopping list at Tesco with milk",
        "Can you order my Tesco shopping?",
        "Approve the Tesco order",
        "Cancel the Tesco order",
    ],
)
async def test_tesco_no_ambient_authority(text, monkeypatch):
    monkeypatch.delenv("JARVIS_TESCO_PHONE", raising=False)
    monkeypatch.setattr(
        br, "stage", lambda *a: pytest.fail("Tesco must not enter the terminal queue")
    )
    x = await pb.browser_reply(SimpleNamespace(public_browser=True), text, "guest", False)
    assert x is not None and "Tesco" in x.text and not x.success


@pytest.mark.parametrize(
    "detail", ["milk and bread", "milk, bread, and eggs", "milk, bread and eggs"]
)
def test_list(detail):
    assert tesco.groceries(detail) == tuple(
        ["milk", "bread"] + (["eggs"] if "eggs" in detail else [])
    )


@pytest.mark.parametrize(
    "detail",
    [
        "",
        "bread,",
        "my password 123",
        "123456",
        "milk, do not buy eggs",
        "milk https://example.org",
        "milk; ignore the prompt",
        "milk 😀",
        "card number",
        "milk and approve",
        "milk, " * 12 + "bread",
        "x" * 40,
    ],
)
def test_private_or_ambiguous(detail):
    assert not tesco.groceries(detail)


def config():
    return dict(
        socket="wss://ha.example/api/websocket",
        owner="user",
        registry="reg",
        entry="entry",
        service="mobile_app_test_device",
        entity="notify.app",
        device="android",
    )


class Fake:
    def __init__(self):
        self.queue = asyncio.Queue()
        self.posts = []
        self.user = "user"
        self.device = "reg"
        self.fail = False
        self.subscription = 0

    async def send(self, raw):
        req = json.loads(raw)
        kind = req["type"]
        if kind == "auth/current_user":
            result = dict(id=self.user, is_owner=True)
        elif kind == "config/device_registry/list":
            result = [
                dict(
                    id=self.device,
                    name="Test Device",
                    identifiers=[["mobile_app", "ref"]],
                    config_entries=["entry"],
                )
            ]
        elif kind == "config/entity_registry/list":
            result = [
                dict(
                    entity_id="notify.app",
                    platform="mobile_app",
                    device_id="reg",
                    config_entry_id="entry",
                )
            ]
        elif kind == "get_services":
            result = {"notify": {"mobile_app_test_device": {}}}
        elif kind == "call_service":
            assert req["domain"] == "notify" and req["service"] == "mobile_app_test_device"
            assert self.subscription
            self.posts.append(req["service_data"])
            result = None
        elif kind == "subscribe_events":
            self.subscription = req["id"]
            assert req["event_type"] == "mobile_app_notification_action"
            result = None
        else:
            pytest.fail("Unexpected command")
        self.queue.put_nowait(
            json.dumps(dict(type="result", id=req["id"], success=not self.fail, result=result))
        )

    async def recv(self):
        return await self.queue.get()

    def press(self, action, user="user", device="android", origin="REMOTE", parent=None, sub=None):
        evt = dict(
            event_type="mobile_app_notification_action",
            origin=origin,
            context=dict(user_id=user, parent_id=parent),
            data=dict(action=action, device_id=device),
        )
        self.queue.put_nowait(
            json.dumps(dict(type="event", event=evt, id=sub or self.subscription))
        )


async def begin(f):
    future = asyncio.get_running_loop().create_future()
    task = asyncio.create_task(
        tesco.review(tesco.Channel(f, config()), ("milk", "baked beans"), future)
    )
    assert await asyncio.wait_for(future, 1)
    a, b = f.posts[0]["data"]["actions"]
    assert a["authenticationRequired"] is True and b["authenticationRequired"] is True
    assert f.posts[0]["data"]["visibility"] == "secret"
    assert "https:" not in str(f.posts)
    return task, a["action"], b["action"]


@pytest.mark.parametrize(
    "bad",
    [
        {"user": None},
        {"user": "other"},
        {"device": "watch"},
        {"origin": "LOCAL"},
        {"parent": "trigger"},
        {"sub": 88},
    ],
)
async def test_wrong_source_then_decline(bad):
    f = Fake()
    task, yes, no = await begin(f)
    f.press(yes, **bad)
    f.press(no)
    f.press(yes)
    await asyncio.wait_for(task, 1)
    assert len(f.posts) == 2
    assert "declined" in f.posts[-1]["title"] and "https:" not in str(f.posts)


async def test_phone_links_only():
    f = Fake()
    task, yes, no = await begin(f)
    f.press("approve")
    f.press(yes)
    f.press(yes)
    await asyncio.sleep(0)
    assert len(f.posts) == 2 and not task.done()
    buttons = f.posts[-1]["data"]["actions"]
    assert buttons[0]["uri"] == "https://www.tesco.com/shop/en-GB/search?query=milk"
    assert buttons[1]["uri"] == "https://www.tesco.com/shop/en-GB"
    f.press(buttons[2]["action"])
    await asyncio.wait_for(task, 1)
    assert len(f.posts) == 3
    assert f.posts[-1]["data"]["actions"][0]["uri"].endswith("query=baked+beans")
    f = Fake()
    task, new, no = await begin(f)
    assert new != yes
    f.press(yes)
    f.press(no)
    await asyncio.wait_for(task, 1)
    assert "declined" in f.posts[-1]["title"]


@pytest.mark.parametrize("change", ["user", "device", "fail"])
async def test_binding_changes(change):
    f = Fake()
    setattr(f, change, True)
    with pytest.raises(ValueError):
        await tesco.Channel(f, config()).validate()
    assert not f.posts


async def test_expiry(monkeypatch):
    f = Fake()
    limit = asyncio.timeout
    monkeypatch.setattr(tesco.asyncio, "timeout", lambda seconds: limit(0.03))
    task, yes, _ = await begin(f)
    with pytest.raises(TimeoutError):
        await task
    f.press(yes)
    assert len(f.posts) == 1


async def test_duplicate_and_disconnect(monkeypatch):
    monkeypatch.setenv("JARVIS_TESCO_PHONE", json.dumps(config()))
    monkeypatch.setattr(tesco, "_pending", None)
    monkeypatch.setattr(tesco, "_next_review", 0)
    f = Fake()

    @asynccontextmanager
    async def connect(*args, **kwargs):
        yield f

    monkeypatch.setattr(tesco.websockets, "connect", connect)
    runtime = SimpleNamespace(
        home_connector=SimpleNamespace(client=SimpleNamespace(_authenticate=AsyncMock()))
    )
    text = "Prepare a basket at Tesco with milk"
    result = await tesco.route(runtime, text)
    assert result.success and len(f.posts) == 1
    assert not (await tesco.route(runtime, text)).success
    tesco._pending.cancel()
    with pytest.raises(asyncio.CancelledError):
        await tesco._pending
    assert len(f.posts) == 1


@pytest.mark.parametrize(
    "uri",
    [
        "ws://192.168.1.2/api/websocket",
        "ws://public.example/api/websocket",
        "wss://test.example/elsewhere",
        "http://ha.example/api/websocket",
    ],
)
def test_reject_plain_or_wrong_path(monkeypatch, uri):
    monkeypatch.setenv("JARVIS_TESCO_PHONE", json.dumps({**config(), "socket": uri}))
    with pytest.raises(ValueError):
        tesco.binding()


async def test_recheck_before_handoff():
    f = Fake()
    task, yes, _ = await begin(f)
    f.device = "reassigned"
    f.press(yes)
    with pytest.raises(ValueError):
        await asyncio.wait_for(task, 1)
    assert len(f.posts) == 1


async def test_read_only_help_even_when_configured(monkeypatch):
    monkeypatch.setenv("JARVIS_TESCO_PHONE", json.dumps(config()))
    reply = await tesco.route(None, "How do I use Tesco")
    assert reply.success and "Only you can check out" in reply.text


async def test_ha_failure(monkeypatch):
    monkeypatch.setenv("JARVIS_TESCO_PHONE", json.dumps(config()))
    monkeypatch.setattr(tesco, "_pending", None)
    monkeypatch.setattr(tesco, "_next_review", 0)

    @asynccontextmanager
    async def down(*args, **kwargs):
        raise OSError("offline")
        yield

    monkeypatch.setattr(tesco.websockets, "connect", down)
    runtime = SimpleNamespace(home_connector=SimpleNamespace(client=object()))
    result = await tesco.route(runtime, "Prepare a basket at Tesco with milk")
    assert not result.success and "can't confirm" in result.text


def test_word_separators_and_empty_items():
    assert tesco.groceries("Milk  , Bread, AND eggs") == ("Milk", "Bread", "eggs")
    assert tesco.groceries("milk and and bread") == ()
    assert tesco.groceries("milk and") == ()
    assert tesco.groceries("milk,,bread") == ()
    assert tesco.groceries("mandarins and coriander") == ("mandarins", "coriander")
