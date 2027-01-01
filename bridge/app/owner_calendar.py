"""Owner-only day view. Never mirror private events to the household implicitly."""

import asyncio
import re
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from app.home_assistant import HomeAssistantClient
from app.microsoft_integration import CALENDAR_PROVIDER, GRAPH_API, MicrosoftConnector

LONDON = ZoneInfo("Europe/London")
_LOCK = asyncio.Lock()


class Appointment(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    destination: str = Field(pattern=r"^(outlook|calendar\.[a-z0-9_]+)$", max_length=160)
    title: str = Field(min_length=1, max_length=160)
    start: datetime
    end: datetime
    request_id: UUID


def day_bounds(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, LONDON)
    return start, start + timedelta(days=1)


def event(row: dict[str, Any], source: str) -> dict[str, Any]:
    outlook = source == "outlook"

    def moment(key: str) -> str:
        raw = row[key]
        if outlook:
            if raw["timeZone"] != "UTC":
                raise ValueError
            raw = raw["dateTime"]
        value = datetime.fromisoformat(raw)
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC if outlook else LONDON)
        return value.astimezone(LONDON).isoformat(timespec="seconds")

    return dict(
        source=source,
        title=str(row.get("subject" if outlook else "summary") or "Busy")[:256],
        start=moment("start"),
        end=moment("end"),
        all_day=bool(row.get("isAllDay")) if outlook else len(row["start"]) == 10,
    )


async def graph(
    ms: MicrosoftConnector,
    principal: str,
    *,
    payload: dict[str, Any] | None = None,
    params: dict[str, str] | None = None,
) -> dict[str, Any]:
    token = await ms.tokens.access_token(principal, calendar=True)
    write = payload is not None
    response = await ms.client.request(
        "POST" if write else "GET",
        GRAPH_API + ("/me/events" if write else "/me/calendarView"),
        params=params,
        json=payload,
        headers={"Authorization": "Bearer " + token, "Prefer": 'outlook.timezone="UTC"'},
    )
    if response.status_code != (201 if write else 200):
        raise ValueError
    result = response.json()
    if not isinstance(result, dict):
        raise ValueError
    return result


async def schedule(
    client: HomeAssistantClient,
    ms: MicrosoftConnector,
    principal: str,
    day: date,
    *,
    month: bool = False,
) -> dict[str, Any]:
    if not 1 < day.year < 9999:
        raise HTTPException(422, "Date outside supported range")
    start, end = day_bounds(day.replace(day=1) if month else day)
    if month:
        end = (start + timedelta(days=32)).replace(day=1)
    sources: list[dict[str, Any]] = []
    rows: list[dict[str, Any]] = []

    async def household() -> None:
        try:
            async with asyncio.timeout(6):
                states = await client.get_states()
                targets = [
                    s for s in states if re.fullmatch(r"calendar\.[a-z0-9_]+", s["entity_id"])
                ]
                ids = [
                    s["entity_id"] for s in targets if s["state"] not in ("unknown", "unavailable")
                ]
                data = (
                    await client.rest_request(
                        "POST",
                        "/api/services/calendar/get_events?return_response",
                        json_data={
                            "entity_id": ids,
                            "start_date_time": start.isoformat(),
                            "end_date_time": end.isoformat(),
                        },
                    )
                    if ids
                    else {}
                )
                for item in targets:
                    key = item["entity_id"]
                    attrs = item["attributes"]
                    ok = False
                    try:
                        entries = data["service_response"][key]["events"]
                        if key in ids and isinstance(entries, list):
                            converted = [event(r, key) for r in entries]
                            rows.extend(converted)
                            ok = True
                    except (ValueError, KeyError, TypeError):
                        pass
                    sources.append(
                        dict(
                            id=key,
                            name=attrs.get("friendly_name") or key,
                            readable=ok,
                            writable=ok and bool(int(attrs.get("supported_features") or 0) & 1),
                        )
                    )
        except Exception:
            sources.append(
                dict(id="unavailable", name="Home Assistant", readable=False, writable=False)
            )

    async def outlook() -> None:
        src: dict[str, Any] = dict(
            id="outlook", name="Outlook", readable=False, writable=False, linked=False
        )
        sources.append(src)
        try:
            async with asyncio.timeout(7):
                account = await ms.accounts.account(
                    principal_id=principal, provider=CALENDAR_PROVIDER
                )
                if not account or not account["authenticated"]:
                    return
                src["linked"] = True
                data = await graph(
                    ms,
                    principal,
                    params={
                        "startDateTime": start.isoformat(),
                        "endDateTime": end.isoformat(),
                        "$select": "subject,start,end,isAllDay,isCancelled",
                        "$top": "250",
                    },
                )
                entries = data["value"]
                if not isinstance(entries, list):
                    return
                converted = [event(r, "outlook") for r in entries if not r.get("isCancelled")]
                rows.extend(converted)
                complete = not data.get("@odata.nextLink")
                src.update(readable=True, writable=complete, partial=not complete)
        except Exception:
            return

    await asyncio.gather(household(), outlook())
    rows.sort(key=lambda r: datetime.fromisoformat(r["start"]).timestamp())
    view: dict[str, Any] = dict(day=day.isoformat(), sources=sources, events=rows)
    if month:
        view["month"] = day.strftime("%Y-%m")
    return view


async def create(
    client: HomeAssistantClient, ms: MicrosoftConnector, principal: str, req: Appointment
) -> dict[str, Any]:
    if req.start.tzinfo is None or req.end.tzinfo is None or any(ord(c) < 32 for c in req.title):
        raise HTTPException(422, "Choose valid dates and a title")
    start, end = req.start.astimezone(UTC), req.end.astimezone(UTC)
    if not timedelta(0) < end - start <= timedelta(days=7) or start.microsecond or end.microsecond:
        raise HTTPException(422, "Check the event duration")
    day = start.astimezone(LONDON).date()

    def present(view: dict[str, Any]) -> bool:
        return any(
            r["source"] == req.destination
            and r["title"] == req.title
            and datetime.fromisoformat(r["start"]).astimezone(UTC) == start
            and datetime.fromisoformat(r["end"]).astimezone(UTC) == end
            for r in view["events"]
        )

    async with _LOCK:
        before = await schedule(client, ms, principal, day)
        if not any(s["id"] == req.destination and s["writable"] for s in before["sources"]):
            raise HTTPException(409, "Calendar unavailable or read only")
        if present(before):
            raise HTTPException(409, "This event already exists")
        try:
            async with asyncio.timeout(6):
                if req.destination == "outlook":

                    def utc(value: datetime) -> dict[str, str]:
                        return dict(dateTime=value.replace(tzinfo=None).isoformat(), timeZone="UTC")

                    await graph(
                        ms,
                        principal,
                        payload={
                            "subject": req.title,
                            "start": utc(start),
                            "end": utc(end),
                            "transactionId": str(req.request_id),
                            "isReminderOn": False,
                        },
                    )
                else:
                    await client.rest_request(
                        "POST",
                        "/api/services/calendar/create_event",
                        json_data={
                            "entity_id": req.destination,
                            "summary": req.title,
                            "start_date_time": start.isoformat(),
                            "end_date_time": end.isoformat(),
                        },
                    )
        except Exception:
            raise HTTPException(502, "Event outcome unknown. Check before retrying.") from None
        after = await schedule(client, ms, principal, day)
        if not present(after):
            raise HTTPException(502, "Refresh before retrying")
        return after
