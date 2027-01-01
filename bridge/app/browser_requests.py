"""Deterministic Assist routes. Web evidence has no authority to invoke tools."""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urlsplit

from app import browser_review
from app.public_browser import PageReply, Visit, parse_visit, plain, public_url

_SEARCH = re.compile(
    r"(?:search (?:the web|online|the internet) for|research online|find online|compare prices for) (.{2,240})",
    re.I,
)
_NEWS = re.compile(
    r"(?:(?:what(?:'s|s| is| are)|give me|tell me|read me) )?(?:the )?(?:today(?:'s|s)? |latest |current )?(?:top |latest )?(?:news|headlines)(?: today)?",
    re.I,
)
_PRIVATE = re.compile(
    r"\b(?:password|passcode|access token|session cookie|secret key|my (?:mail|emails?|orders?|messages|calendar|account|bank|location|address)|credit card|auth code|CVV)\b",
    re.I,
)
_PRICE = re.compile(
    r"(?<![\w.])(?:[£$€]\s?\d+(?:,\d{3})*(?:\.\d{2})?|(?:GBP|USD|EUR) \d+(?:\.\d{2})?)(?![\d.,]\d)"
)
_BUSY = "I couldn't verify live sources. I haven't guessed an answer."


async def search(runtime: Any, query: str, voice: bool) -> PageReply:
    if _PRIVATE.search(query) or "@" in query or "://" in query:
        return PageReply("Please use a public search topic without private details or links.")
    try:
        async with asyncio.timeout(24):
            result = await runtime.search(query, limit=5)
        if not result.get("success"):
            return PageReply(_BUSY)
        evidence = result["data"]
        if evidence["searched"] is not True:
            return PageReply(_BUSY)
        sources = []
        for row in evidence["sources"][:8]:
            try:
                link = public_url(row["url"].split("#")[0].split("?")[0])
            except (AttributeError, KeyError, ValueError, TypeError):
                continue
            source = (
                urlsplit(link).hostname
                if voice or link.rstrip("/") != row["url"].rstrip("/")
                else link
            )
            if source and source not in sources:
                sources.append(source)
        answer = plain(evidence["answer"], 400 if voice else 1100)
        if not answer or not sources:
            return PageReply(_BUSY)
        return PageReply(answer + "\nSources include " + ", ".join(sources[:3]), True)
    except (TimeoutError, ValueError, RuntimeError, KeyError, TypeError, AttributeError, OSError):
        return PageReply(_BUSY)


async def browser_task(runtime: Any, text: str, principal: str, voice: bool) -> PageReply | None:
    if len(text) > 1200:
        return None
    raw = " ".join(text.split()).replace("’", "'").rstrip("?.!")
    raw = re.sub(
        r"^(?:hey )?(?:jarvis[, ]+)?(?:(?:please|can you|could you) )?", "", raw, flags=re.I
    )
    from app.browser_tesco import route

    tesco = await route(runtime, raw)
    if tesco is not None:
        return tesco
    review = browser_review.parse(raw)
    if review:
        return PageReply(await asyncio.to_thread(browser_review.stage, review))
    if re.match(
        r"^(?:approve|confirm|authorise|authorize|accept|cancel|reject) (?:this |that |the )?(?:browser|purchase|checkout|order|payment|transaction|basket|form submission)\b",
        raw,
        re.I,
    ):
        return PageReply(
            "I can't authorise actions in chat. Use the private owner review. Nothing was sent."
        )
    if re.match(
        r"^(?:buy|purchase|place (?:an? |the |my )?order|check ?out|pay for|submit (?:the |my )?form|sign in to|log in to|order (?:the |my )?shopping)\b",
        raw,
        re.I,
    ):
        return PageReply(
            "I haven't taken action. Ask me to prepare a basket or a form at a connected site for private review."
        )
    if re.match(
        r"^(?:prepare|draft) (?:a |the |my )?(?:basket|order|payment|form|cancellation|account change)\b",
        raw,
        re.I,
    ):
        return PageReply(
            "Which site and what details should I use? For example, say ‘Prepare a basket at Market with two apples’. No action taken."
        )
    if _NEWS.fullmatch(raw):
        return await search(
            runtime, "Today's top news. Check publication dates and cite current sources.", voice
        )
    match = _SEARCH.fullmatch(raw)
    if match:
        return await search(
            runtime, raw if raw.lower().startswith("compare prices") else match[1], voice
        )
    compare = re.fullmatch(r"compare prices (?:on|at|between) (\S+) (?:and|with) (\S+)", raw, re.I)
    if compare:
        try:
            targets = [parse_visit("Read " + site) for site in compare.groups()]
            if not all(targets) or targets[0] == targets[1]:
                raise ValueError
        except ValueError:
            return PageReply("Please supply two different public product pages.")
        rows = []
        found = 0

        async def read_prices(visit: Visit) -> str:
            nonlocal found
            reply = await runtime.public_browser.answer(runtime.registry, visit, principal, False)
            host = urlsplit(visit.url).hostname
            if not reply.success:
                return f"{host} could not be checked."
            prices = list(dict.fromkeys(_PRICE.findall(reply.text.partition("\n")[2])))
            if not prices:
                return f"No clear price in the excerpt from {host}."
            found += 1
            return f"{host} shows " + ", ".join(prices[:4]) + "."

        try:
            async with asyncio.timeout(26):
                for visit in targets:
                    if visit:
                        rows.append(await read_prices(visit))
        except TimeoutError:
            rows.append("The comparison timed out.")
        return PageReply(
            " ".join(rows) + " Check product variants, delivery and the final total.", found == 2
        )
    return None
