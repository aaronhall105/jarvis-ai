from datetime import date, datetime, timedelta, UTC
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
import httpx
from fastapi import HTTPException
from app.owner_shopping import ShoppingChange, edit_shopping
from app.owner_calendar import Appointment, create, day_bounds, schedule
from app import main


class List:
    def __init__(self):
        self.rows = {"a": "Tea", "b": "Coffee"}
        self.writes = 0
        self.ignore = False

    async def rest_request(self, method, path, json_data):
        assert method == "POST" and json_data["entity_id"] == "todo.shopping_list"
        if "get_items" in path:
            return {
                "service_response": {
                    "todo.shopping_list": {
                        "items": [
                            dict(summary=v, uid=k, status="needs_action")
                            for k, v in self.rows.items()
                        ]
                    }
                }
            }
        self.writes += 1
        if self.ignore:
            return
        item = json_data["item"]
        if path.endswith("/add_item"):
            self.rows["c"] = item
        elif "rename" in json_data:
            self.rows[item] = json_data["rename"]
        else:
            del self.rows[item]


@pytest.mark.parametrize("op", ["add", "rename", "complete", "remove"])
async def test_list_verified(op):
    client = List()
    change = ShoppingChange(
        operation=op,
        name="Milk" if op in ("add", "rename") else "",
        **({} if op == "add" else dict(uid="a", previous="Tea")),
    )
    result = await edit_shopping(client, change)
    assert result["shared"] == list(client.rows.values())
    assert "Coffee" in result["shared"]
    with pytest.raises(HTTPException):
        await edit_shopping(client, change)
    assert client.writes == 1


async def test_list_no_false_success_or_stale_edit():
    client = List()
    client.ignore = True
    with pytest.raises(HTTPException) as e:
        await edit_shopping(client, ShoppingChange(operation="complete", uid="a", previous="Tea"))
    assert e.value.status_code == 502
    with pytest.raises(HTTPException):
        await edit_shopping(client, ShoppingChange(operation="remove", uid="b", previous="Tea"))
    assert client.writes == 1


def new(dest="calendar.shared"):
    return Appointment(
        title="Walk",
        destination=dest,
        request_id=uuid4(),
        start=datetime(2027, 5, 3, 10, tzinfo=UTC),
        end=datetime(2027, 5, 3, 11, tzinfo=UTC),
    )


async def test_auth_required(monkeypatch):
    client = AsyncMock()
    monkeypatch.setattr(main, "home_assistant", client)
    for call in [
        main.mobile_edit_list(ShoppingChange(operation="add", name="Tea"), None),
        main.mobile_calendar(date.today(), None),
        main.mobile_create_event(new(), None),
    ]:
        with pytest.raises(HTTPException) as err:
            await call
        assert err.value.status_code in {403, 503}
    client.rest_request.assert_not_called()
    client.get_states.assert_not_called()


@pytest.mark.parametrize("day,hours", [(date(2027, 3, 28), 23), (date(2027, 10, 31), 25)])
def test_london(day, hours):
    a, b = day_bounds(day)
    assert b.astimezone(UTC) - a.astimezone(UTC) == timedelta(hours=hours)


class Calendar:
    def __init__(self):
        self.rows = []
        self.writes = 0

    async def get_states(self):
        return [
            dict(
                entity_id="calendar." + name, state="off", attributes=dict(supported_features=value)
            )
            for name, value in [("shared", 1), ("holidays", 0)]
        ]

    async def rest_request(self, method, path, json_data):
        if "get_events" in path:
            return {
                "service_response": {
                    "calendar.shared": {"events": self.rows},
                    "calendar.holidays": {"events": []},
                }
            }
        assert path.endswith("create_event") and json_data["entity_id"] == "calendar.shared"
        self.writes += 1
        self.rows.append(
            dict(
                start=json_data["start_date_time"],
                end=json_data["end_date_time"],
                summary=json_data["summary"],
            )
        )


async def test_calendar_write_and_duplicate():
    ha = Calendar()
    ms = AsyncMock()
    ms.accounts.account.return_value = None
    result = await create(ha, ms, "one", new())
    assert result["events"][0]["start"].endswith("11:00:00+01:00")
    for key in ("calendar.shared", "calendar.holidays", "calendar.other", "outlook"):
        with pytest.raises(HTTPException):
            await create(ha, ms, "one", new(key))
    assert ha.writes == 1
    ms.client.request.assert_not_called()


async def test_outlook_only_and_partial():
    ha = Calendar()
    items = []

    async def graph(method, url, **kw):
        assert url.startswith("https://graph.microsoft.com/v1.0/me/")
        if method == "GET":
            return httpx.Response(200, json={"value": items})
        body = kw["json"]
        assert "attendees" not in body and "transactionId" in body
        items.append(body)
        return httpx.Response(201, json={"id": "test"})

    ms = SimpleNamespace(
        accounts=AsyncMock(), tokens=AsyncMock(), client=SimpleNamespace(request=graph)
    )
    ms.accounts.account.return_value = {"authenticated": 1}
    result = await create(ha, ms, "one", new("outlook"))
    assert result["events"][0]["title"] == "Walk" and ha.writes == 0
    ms.tokens.access_token.assert_awaited_with("one", calendar=True)
    ms.tokens.access_token.side_effect = TimeoutError()
    result = await schedule(ha, ms, "one", date.today())
    assert not next(s for s in result["sources"] if s["id"] == "outlook")["readable"]
    assert next(s for s in result["sources"] if s["id"] == "calendar.shared")["readable"]


@pytest.mark.parametrize(
    "day,first,after",
    [
        ("2028-02-29", "2028-02-01T00:00:00+00:00", "2028-03-01T00:00:00+00:00"),
        ("2027-03-15", "2027-03-01T00:00:00+00:00", "2027-04-01T00:00:00+01:00"),
        ("2027-10-31", "2027-10-01T00:00:00+01:00", "2027-11-01T00:00:00+00:00"),
        ("2027-12-31", "2027-12-01T00:00:00+00:00", "2028-01-01T00:00:00+00:00"),
    ],
)
async def test_month_view_single_read_per_source(day, first, after):
    ha = Calendar()
    ha.rows = [dict(summary="Fixture", start=first, end=after)]
    ha.rest_request = AsyncMock(wraps=ha.rest_request)
    ms = AsyncMock()
    ms.accounts.account.return_value = {"authenticated": 1}
    ms.client.request.return_value = httpx.Response(
        200, json={"value": [], "@odata.nextLink": "more"}
    )
    result = await schedule(ha, ms, "fixture", date.fromisoformat(day), month=True)
    assert result["month"] == day[:7] and result["day"] == day and len(result["events"]) == 1
    assert (
        ha.writes == 0 and ha.rest_request.await_count == 1 and ms.client.request.await_count == 1
    )
    params = ms.client.request.await_args.kwargs["params"]
    household = ha.rest_request.await_args.kwargs["json_data"]
    assert params["startDateTime"] == household["start_date_time"] == first
    assert params["endDateTime"] == household["end_date_time"] == after
    assert next(s for s in result["sources"] if s["id"] == "outlook")["partial"]
    single = await schedule(ha, ms, "fixture", date.fromisoformat(day))
    assert "month" not in single and single["day"] == day


async def test_month_requires_mobile_access(monkeypatch):
    fake = AsyncMock()
    monkeypatch.setattr(main, "home_assistant", fake)
    with pytest.raises(HTTPException) as err:
        await main.mobile_calendar(date.today(), None, True)
    assert err.value.status_code in (403, 503)
    fake.get_states.assert_not_called()
