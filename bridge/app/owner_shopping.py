"""Owner-only shopping projection. No arbitrary entity or service input."""

from __future__ import annotations

import asyncio
from typing import Any, Literal
from fastapi import HTTPException
from pydantic import BaseModel, Field, ConfigDict

from app import browser_tesco
from app.home_assistant import HomeAssistantClient, HomeAssistantError


async def shopping_snapshot(
    client: HomeAssistantClient, *, editable: bool = False
) -> dict[str, Any]:
    ids: list[str] = []
    shared: list[str] | None = None
    try:
        async with asyncio.timeout(8):
            response = await client.rest_request(
                "POST",
                "/api/services/todo/get_items?return_response",
                json_data={"entity_id": "todo.shopping_list", "status": ["needs_action"]},
            )
        rows = response["service_response"]["todo.shopping_list"]["items"]
        if not isinstance(rows, list):
            raise ValueError
        items: list[str] = []
        for row in rows:
            if row["status"] == "completed":
                continue
            summary = row["summary"]
            if (
                row["status"] != "needs_action"
                or not isinstance(summary, str)
                or not summary.strip()
            ):
                raise ValueError
            items.append(summary.strip())
            uid = row.get("uid")
            ids.append(uid if isinstance(uid, str) else "")
        shared = items
    except (HomeAssistantError, KeyError, ValueError, TypeError, TimeoutError):
        # Unknown and empty are different. Do not return exception text or stale rows.
        pass
    result: dict[str, Any] = {"shared": shared, "tesco": browser_tesco.owner_list()}
    if editable and shared is not None:
        result["ids"] = ids
    return result


class ShoppingChange(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation: Literal["add", "rename", "complete", "remove"]
    uid: str = Field(default="", max_length=256)
    previous: str = Field(default="", max_length=512)
    name: str = Field(default="", max_length=160)


_shopping_lock = asyncio.Lock()


async def edit_shopping(client: HomeAssistantClient, change: ShoppingChange) -> dict[str, Any]:
    op = change.operation
    needs_name = op in {"add", "rename"}
    if (
        needs_name != bool(change.name)
        or any(ord(ch) < 32 for ch in change.name)
        or (op == "add" and (change.uid or change.previous))
        or (op != "add" and not (change.uid and change.previous))
    ):
        raise HTTPException(422, "Invalid list change")
    async with _shopping_lock:
        before = await shopping_snapshot(client, editable=True)
        names = before["shared"]
        if names is None:
            raise HTTPException(503, "List unavailable")
        ids = before["ids"]
        if needs_name and any(n.casefold() == change.name.casefold() for n in names):
            raise HTTPException(409, "Item already present")
        payload = {"entity_id": "todo.shopping_list", "item": change.name}
        service = "add_item"
        if op != "add":
            if (
                ids.count(change.uid) != 1
                or change.uid in names
                or names[ids.index(change.uid)] != change.previous
            ):
                raise HTTPException(409, "List changed")
            payload["item"] = change.uid
            service = "remove_item" if op == "remove" else "update_item"
            if op == "rename":
                payload["rename"] = change.name
            if op == "complete":
                payload["status"] = "completed"
        try:
            async with asyncio.timeout(6):
                await client.rest_request(
                    "POST", "/api/services/todo/" + service, json_data=payload
                )
        except (HomeAssistantError, TimeoutError):
            raise HTTPException(502, "Unknown result. Refresh the list.") from None
        after = await shopping_snapshot(client, editable=True)
        if after["shared"] is not None:
            pairs = list(zip(after["ids"], after["shared"], strict=True))
            if op == "add":
                confirmed = any(
                    uid and uid not in ids and name == change.name for uid, name in pairs
                )
            elif op == "rename":
                confirmed = (change.uid, change.name) in pairs
            else:
                confirmed = change.uid not in after["ids"]
            if confirmed:
                return after
        raise HTTPException(502, "Could not verify the updated list")
