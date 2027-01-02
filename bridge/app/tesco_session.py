"""Single-use local grocery session. The browser never accepts general commands."""

from __future__ import annotations

import asyncio
from dataclasses import asdict
import json
import os
from pathlib import Path
import re
import secrets
import stat

from app.tesco_catalogue import Offer, Stop, TescoBrowser

ROOT = Path("/run/jarvis-owner-tesco")
SESSION = re.compile(r"session-[a-f0-9]{32}")


def trusted_directory(root):
    info = root.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_mode & 0o077:
        return False
    if info.st_uid == os.geteuid():
        return True
    # Production Core is root. The browser must remain unprivileged. Only
    # allow its pinned private directory when mounted read-only into Core.
    return bool(
        root == ROOT
        and os.geteuid() == 0
        and info.st_uid == 1001
        and os.statvfs(root).f_flag & os.ST_RDONLY
    )


def shopping_restricted() -> bool:
    """Keep an operator stop effective independently of the transient browser."""
    marker = Path(os.getenv("JARVIS_DATA_DIR", "/app/data")) / "tesco-shopping.restricted"
    try:
        marker.lstat()  # The marker is content-free. Never follow links or read it.
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def available(root=ROOT):
    # An operator must provision an isolated directory accessible only to the owner worker and Core.
    try:
        if shopping_restricted() or not trusted_directory(root):
            return None
        sessions = [
            p
            for p in root.iterdir()
            if SESSION.fullmatch(p.name) and stat.S_ISSOCK(p.lstat().st_mode)
        ]
        if len(sessions) == 1:
            return sessions[0]
    except OSError:
        pass
    return None


async def send(writer, value):
    writer.write(json.dumps(value, allow_nan=False).encode("ascii") + b"\n")
    await writer.drain()


async def receive(reader):
    raw = await reader.readline()
    if not raw or len(raw) > 32768:
        raise Stop("unknown")
    return json.loads(raw)


class Remote:
    """The only information sent to the browser is a search term or a reviewed product."""

    def __init__(self, path):
        self.path = path
        self.writer = None

    async def command(self, op, value=None, fresh=None):
        await send(self.writer, [op, value])
        message = await receive(self.reader)
        if message == ["recheck"] and fresh is not None:
            await fresh()
            await send(self.writer, ["current"])
            message = await receive(self.reader)
        status, result = message
        if status != "ok":
            raise Stop(result if status == "stop" else "unknown")
        return result

    async def begin(self):
        if available(self.path.parent) != self.path:
            raise Stop("signin")
        self.reader, self.writer = await asyncio.open_unix_connection(self.path, limit=32769)
        await self.command("begin")

    async def search(self, term):
        return [Offer(**o) for o in await self.command("search", term)]

    async def basket(self):
        return await self.command("basket")

    async def add(self, product, fresh):
        await self.command("add", asdict(product), fresh)

    async def close(self):
        if self.writer:
            self.writer.close()
            await self.writer.wait_closed()


async def serve_once(page, root=ROOT):
    """Offer a dedicated owner-signed-in page for up to ten minutes, without exporting its session."""
    browser = TescoBrowser(page)
    path = root / ("session-" + secrets.token_hex(16))
    active = None
    done = asyncio.Event()

    async def handle(reader, writer):
        nonlocal active
        if active is not None:
            writer.close()
            return
        active = asyncio.current_task()
        try:
            if await receive(reader) != ["begin", None]:
                return
            await browser.check()
            await send(writer, ["ok", None])
            offers = {}
            used = set()

            async def recheck():
                await send(writer, ["recheck"])
                if await asyncio.wait_for(receive(reader), 12) != ["current"]:
                    raise Stop("changed")

            for _ in range(45):
                op, value = await receive(reader)
                if (
                    op == "search"
                    and isinstance(value, str)
                    and re.fullmatch(r"[A-Za-z][A-Za-z0-9 '%-]{0,38}", value)
                ):
                    if len(offers) >= 10 or used or value in offers:
                        raise Stop("review")
                    choices = await browser.search(value)
                    offers[value] = choices
                    result = [asdict(x) for x in choices]
                elif op == "basket" and value is None:
                    result = await browser.basket()
                elif op == "add" and isinstance(value, dict):
                    product = Offer(**value)
                    if product.sku in used or not any(
                        product in group for group in offers.values()
                    ):
                        raise Stop("review")
                    used.add(product.sku)
                    await browser.add(product, recheck)
                    result = None
                else:
                    raise Stop("review")
                await send(writer, ["ok", result])
        except Exception as exc:
            if isinstance(exc, Stop) and not reader.at_eof():
                try:
                    await send(writer, ["stop", str(exc)])
                except OSError:
                    pass
        finally:
            writer.close()
            done.set()

    try:
        if root.lstat().st_mode & 0o077 or root.is_symlink() or root.stat().st_uid != os.geteuid():
            raise Stop("signin")
        await browser.begin()
        server = await asyncio.start_unix_server(handle, path=path, limit=32769)
        async with server:
            await asyncio.wait_for(done.wait(), 600)
    finally:
        if active and not active.done():
            active.cancel()
            await asyncio.gather(active, return_exceptions=True)
        path.unlink(missing_ok=True)
        await browser.close()
