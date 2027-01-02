"""Run in the existing Playwright image, network disabled. No real pages or data."""

import asyncio
import tempfile
from pathlib import Path
from app import tesco_session
from urllib.parse import urlsplit

from playwright.async_api import async_playwright
from app.tesco_catalogue import BASE, IDENTITY, Stop, TescoBrowser, cheapest


async def scenario(browser, mode):
    context = await browser.new_context(user_agent=IDENTITY, service_workers="block")
    page = await context.new_page()
    clicks = []
    await page.expose_function("sent", lambda: clicks.append(True))

    async def fixture(route):
        path = urlsplit(route.request.url).path.split("/")[-1]
        signed = '<a href="#">Sign out</a>' if mode != "signin" else ""
        detail = "<h1>Tesco Tea</h1>"
        tag = '<a href="/shop/en-GB/products/123456">Tesco Tea</a>'
        price = "2.99" if mode == "changed" and path == "123456" else "1.99"
        body = f'<p>£{price}</p><input aria-label="Quantity" value="1"><button aria-label="add 1 Tesco Tea" onclick="window.sent(); this.remove()">Add</button>'
        if path == "search":
            content = "<ul><li>" + tag + body + "</li></ul>"
        elif path == "123456":
            content = "<section><div>" + detail + "</div>" + body + "</section>"
        elif path == "trolley":
            content = "<h1>Your basket</h1>"
            if clicks:
                content += "<ul><li>" + tag + '<input aria-label="Quantity" value="1"></li></ul>'
            elif mode != "loading":
                content += "<p>Your basket is empty</p>"
        elif path == "":
            content = ""
        else:
            return await route.abort()
        if mode == "challenge" and path == "search":
            content = "<p>Access denied</p>"
        await route.fulfill(
            status=429 if mode == "rate" and path == "search" else 200,
            content_type="text/html; charset=utf-8",
            body=signed + "<main>" + content + "</main>",
        )

    await context.route("**/*", fixture)
    await page.goto(BASE)
    if mode == "socket":
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            serving = asyncio.create_task(tesco_session.serve_once(page, root))
            try:
                for _ in range(200):
                    if serving.done():
                        await serving
                    socket = tesco_session.available(root)
                    if socket:
                        break
                    await asyncio.sleep(0.025)
                assert socket
                client = tesco_session.Remote(socket)
                try:
                    await client.begin()
                    chosen = cheapest("Tea", await client.search("Tea"))
                    assert await client.basket() == {}
                    await client.add(chosen, lambda: asyncio.sleep(0))
                    assert await client.basket() == {"123456": 1}
                finally:
                    await client.close()
                await asyncio.wait_for(serving, 4)
                assert len(clicks) == 1
                print("passed socket", flush=True)
            finally:
                serving.cancel()
                await asyncio.gather(serving, return_exceptions=True)
        return
    shop = TescoBrowser(page)
    outcome = "done"
    try:
        await shop.begin()
        selected = cheapest("Tea", await shop.search("Tea"))
        assert selected.pence == 199
        assert await shop.basket() == {}
        await shop.add(selected, lambda: asyncio.sleep(0))
        assert await shop.basket() == {"123456": 1}
        if mode == "repeat":
            await shop.add(selected, lambda: asyncio.sleep(0))
    except Stop as exc:
        outcome = str(exc)
    except Exception:
        if not shop.halted:
            raise
        outcome = "restricted"
    finally:
        await shop.close()
    assert (
        outcome
        == {
            "ok": "done",
            "changed": "changed",
            "signin": "signin",
            "challenge": "restricted",
            "rate": "restricted",
            "loading": "review",
            "repeat": "unknown",
        }[mode]
    ), (mode, outcome)
    assert len(clicks) == int(mode in ("ok", "repeat"))
    print("passed", mode, flush=True)


async def run():
    async with async_playwright() as pw:
        browser = await pw.firefox.launch()
        try:
            for mode in (
                "socket",
                "ok",
                "changed",
                "signin",
                "challenge",
                "rate",
                "loading",
                "repeat",
            ):
                await scenario(browser, mode)
        finally:
            await browser.close()


if __name__ == "__main__":
    asyncio.run(run())
