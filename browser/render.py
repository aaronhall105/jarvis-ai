"""Networkless Playwright renderer. One fresh Firefox process per document."""

import asyncio
import base64
import json
import os
import socket
import stat
from pathlib import Path

from playwright.async_api import async_playwright

SOCKET = Path("/run/jarvis-render/render.sock")
MAX_INPUT = 4_200_000


async def render(playwright, message):
    url = message["url"]
    resources = message["resources"]
    if not url.startswith("https://") or url not in resources or len(resources) > 13:
        raise ValueError("Unexpected document")
    browser = await playwright.firefox.launch(headless=True, timeout=8000)
    try:
        context = await browser.new_context(
            accept_downloads=False,
            service_workers="block",
            locale="en-GB",
            timezone_id="Europe/London",
            permissions=[],
            viewport={"width": 1280, "height": 800},
        )
        page = await context.new_page()
        page.set_default_timeout(3500)

        async def intercept(route):
            req = route.request
            item = resources.get(req.url)
            if req.method != "GET" or not item or req.resource_type != item["kind"]:
                await route.abort()
                return
            if req.resource_type == "document" and req.frame != page.main_frame:
                await route.abort()
                return
            await route.fulfill(
                status=200,
                content_type=item["mime"],
                headers={
                    "Content-Security-Policy": (
                        "default-src 'none'; script-src 'self' 'unsafe-inline'; "
                        "style-src 'self' 'unsafe-inline'; form-action 'none'; "
                        "base-uri 'none'; frame-src 'none'; object-src 'none'; "
                        "connect-src 'none'; worker-src 'none'"
                    ),
                    "X-Content-Type-Options": "nosniff",
                },
                body=base64.b64decode(item["body"], validate=True),
            )

        await context.route("**/*", intercept)
        await page.goto(url, wait_until="load", timeout=6000)
        await page.mouse.wheel(0, 700)
        await page.wait_for_timeout(350)
        if page.url.split("#")[0] != url or len(context.pages) != 1:
            raise ValueError("Page navigated unexpectedly")
        # Fixed extraction only. No selector or JavaScript is supplied by the caller.
        return await page.evaluate("""() => {
            const root = document.querySelector('main, [role=main], article') || document.body;
            const links = Array.from(document.links).filter(a => a.getClientRects().length)
                .slice(0,80).map(a => [a.innerText.trim().slice(0,100),a.href.slice(0,1024)]);
            return {title:document.title.slice(0,180),text:root.innerText.slice(0,24000),links};
        }""")
    finally:
        await browser.close()


async def serve():
    if os.getuid() == 0 or any(name != "lo" for _, name in socket.if_nameindex()):
        raise RuntimeError("A non-root networkless container is required")
    if SOCKET.exists():
        if not stat.S_ISSOCK(SOCKET.lstat().st_mode):
            raise RuntimeError("Unexpected socket path")
        SOCKET.unlink()
    async with async_playwright() as pw:
        # Never advertise readiness when Firefox cannot run.
        probe = await pw.firefox.launch(headless=True)
        await probe.close()
        slot = asyncio.Lock()

        async def handle(reader, writer):
            try:
                async with asyncio.timeout(15):
                    line = await asyncio.wait_for(reader.readline(), timeout=2)
                    request = json.loads(line)
                    if request == {"ping": 1}:
                        response = {"ready": True}
                    elif slot.locked():
                        response = {"error": "busy"}
                    else:
                        async with slot:
                            response = await render(pw, request)
                    writer.write(json.dumps(response, ensure_ascii=False).encode() + b"\n")
                    await writer.drain()
            except Exception:
                # Never include URLs, text or browser exceptions in logs.
                if not writer.is_closing():
                    writer.write(b'{"error":"render_failed"}\n')
            finally:
                writer.close()

        server = await asyncio.start_unix_server(handle, path=SOCKET, limit=MAX_INPUT, backlog=4)
        SOCKET.chmod(0o660)
        async with server:
            await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(serve())
