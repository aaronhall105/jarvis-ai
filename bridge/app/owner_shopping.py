"""Owner-only shopping projection. No arbitrary entity or service input."""

from __future__ import annotations

import asyncio
from typing import Any

from app import browser_tesco
from app.home_assistant import HomeAssistantClient, HomeAssistantError


async def shopping_snapshot(client: HomeAssistantClient) -> dict[str, Any]:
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
        shared = items
    except (HomeAssistantError, KeyError, ValueError, TypeError, TimeoutError):
        # Unknown and empty are different. Do not return exception text or stale rows.
        pass
    return {"shared": shared, "tesco": browser_tesco.owner_list()}
