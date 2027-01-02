"""Visible UK groceries only. No sign-in automation, storage export, checkout or retailer API."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import re
from urllib.parse import quote_plus, urlsplit, urljoin


class Stop(Exception):
    pass


@dataclass(frozen=True)
class Offer:
    sku: str
    name: str
    pence: int
    clubcard: bool = False


def normal(text: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9%]+", " ", text.casefold()).split())


def cheapest(item: str, choices: list[Offer]) -> Offer:
    # Never trade off a requested size, dietary qualifier, product type or brand.
    # Compare identical goods by pack price, not teaser/unit prices.
    matches = []
    comparable_sizes = set()
    for choice in choices:
        label = normal(choice.name)
        if not normal(item).startswith("tesco "):
            label = label.removeprefix("tesco ")
        label = label.removesuffix(" each")
        # A whole, single loose item is comparable to the plain name. Never
        # discard other qualifiers (half, mini, organic, multipack, etc.).
        if (
            choice.name.casefold().endswith(" each")
            and label.startswith("whole ")
            and not normal(item).startswith("whole ")
        ):
            label = label.removeprefix("whole ")
        requested = normal(item).removesuffix(" each")
        if requested == "chips" and label != requested:
            # Generic UK potato chips only. Never rank baking chips, snack bags,
            # flavoured products or different pack sizes as interchangeable.
            pack = re.fullmatch(
                r"(?:[a-z' -]+ )?(?:straight cut|crinkle cut|steak cut) chips (\d+(?:\.\d+)?)\s*(kg|g)",
                choice.name.strip().casefold(),
            )
            if not pack or re.search(
                r"\b(chocolate|tortilla|sweet|seasoned|flavou?red|spicy|chilli|cheese|salted|garlic)\b",
                label,
            ):
                continue
            comparable_sizes.add((pack[1], pack[2]))
        elif label != requested:
            continue
        elif requested == "chips":
            comparable_sizes.add(("unknown", "unknown"))
        if not re.fullmatch(r"[0-9]{6,12}", choice.sku) or not 0 < choice.pence <= 100000:
            raise Stop("review")
        matches.append(choice)
    if not matches or len(comparable_sizes) > 1:
        raise Stop("review")
    return min(matches, key=lambda x: (x.pence, x.clubcard, x.sku))


BASE = "https://www.tesco.com/shop/en-GB/"
IDENTITY = "Jarvis/1.0 (automated browser; Playwright; personal grocery shopping)"
BLOCK = re.compile(
    r"access denied|security challenge|checking your browser|unusual traffic|"
    r"captcha|are you a robot|too many requests|verify (?:that )?you|"
    r"prove you.re human|temporarily unavailable|access blocked",
    re.I,
)
PRODUCT = re.compile(r"/(?:shop|groceries)/en-GB/products/([0-9]{6,12})")
SIGN_OUT = re.compile(r"^(?:sign|log) out$", re.I)


def sku(href):
    url = urlsplit(urljoin(BASE, href))
    match = PRODUCT.fullmatch(url.path)
    if not match or url.scheme != "https" or url.netloc != "www.tesco.com":
        raise Stop("review")
    return match[1]


def price(text, member):
    # Only an individual, unconditional pack price. Never extrapolate multi-buy deals.
    regular = set()
    discounts = set()
    for line in text.splitlines():
        value = line.strip()
        standard = re.fullmatch(r"£(\d{1,4})\.(\d{2})", value)
        club = re.fullmatch(r"£(\d{1,4})\.(\d{2}) Clubcard Price", value, re.I)
        if standard or club:
            amount = standard or club
            (regular if standard else discounts).add(int(amount[1]) * 100 + int(amount[2]))
        elif re.search(
            "out of stock|not available|currently unavailable|substitution", value, re.I
        ):
            raise Stop("review")
        elif "£" in value and not re.fullmatch(
            r"\(?£\d+\.\d{2}/(?:each|kg|100g|100ml|litre)\)?", value
        ):
            raise Stop("review")
    if len(regular) != 1 or len(discounts) > 1:
        raise Stop("review")
    standard = regular.pop()
    best = min(discounts | {standard}) if member else standard
    return best, best < standard


class TescoBrowser:
    """Takes exclusive ownership of one dedicated, already authenticated Playwright page."""

    def __init__(self, page):
        self.page = page
        self.halted = False
        self.sent = set()
        self.watcher = None

    def halt(self, *_):
        if not self.halted:
            self.halted = True
            asyncio.create_task(self.page.context.close())

    def guard(self):
        if self.halted or self.page.is_closed():
            raise Stop("restricted")

    def response(self, response):
        if (
            response.status in (403, 429)
            or response.status >= 500
            or (response.request.is_navigation_request() and response.status >= 400)
        ):
            self.halt()

    async def watch(self):
        try:
            await self.page.get_by_text(BLOCK).first.wait_for(state="visible", timeout=0)
            self.halt()
        except Exception:
            return

    async def navigation(self, route):
        request = route.request
        if request.is_navigation_request() and request.frame == self.page.main_frame:
            url = urlsplit(request.url)
            if (
                request.method != "GET"
                or url.scheme != "https"
                or url.netloc != "www.tesco.com"
                or not re.fullmatch(
                    r"/(?:shop|groceries)/en-GB/(?:search|products/[0-9]{6,12}|trolley|basket)",
                    url.path,
                )
            ):
                await route.abort()
                self.halt()
                return
        await route.fallback()

    async def begin(self):
        self.guard()
        p = self.page
        if len(p.context.pages) != 1 or await p.evaluate("navigator.userAgent") != IDENTITY:
            raise Stop("signin")
        p.set_default_timeout(6000)
        await p.route("**/*", self.navigation)
        p.context.on("page", self.halt)
        for event in ("dialog", "crash", "download", "popup"):
            p.on(event, self.halt)
        p.on("response", self.response)
        self.watcher = asyncio.create_task(self.watch())
        await self.check()

    async def check(self):
        self.guard()
        p = self.page
        if (
            await p.get_by_text(BLOCK).first.is_visible()
            or await p.locator(
                'iframe[title*="captcha" i]:visible,iframe[title*="challenge" i]:visible'
            ).count()
        ):
            self.halt()
            raise Stop("restricted")
        url = urlsplit(p.url)
        if (
            url.scheme != "https"
            or url.netloc != "www.tesco.com"
            or not re.fullmatch(
                r"/(?:shop|groceries)/en-GB(?:/|/search|/products/\d{6,12}|/trolley|/basket)?",
                url.path,
            )
        ):
            raise Stop("signin")
        if not any(
            [
                await p.get_by_role(role, name=SIGN_OUT).first.is_visible()
                for role in ("button", "link")
            ]
        ):
            raise Stop("signin")
        if await p.locator('[aria-busy="true"]:visible').count():
            raise Stop("review")
        self.guard()

    async def visit(self, path):
        self.guard()
        url = BASE + path
        response = await self.page.goto(url, wait_until="domcontentloaded", timeout=18000)
        await self.check()
        if response is None or response.status != 200 or self.page.url != url:
            raise Stop("review")

    async def member(self):
        # Do not assume that displaying an offer means it applies to this account.
        return await self.page.get_by_text("Clubcard linked", exact=True).first.is_visible()

    async def search(self, term):
        await self.visit("search?query=" + quote_plus(term))
        page = self.page
        # Limit work to the currently visible result cards. No crawling.
        links = page.locator('main a:visible[href*="/products/"]')
        member = await self.member()
        offers = []
        for link in (await links.all())[:40]:
            label = (await link.inner_text()).strip()
            if not label or len(label) > 120 or not re.fullmatch(r"[A-Za-z0-9 .'%-]+", label):
                continue
            card = link.locator("xpath=ancestor::*[self::li or self::article][1]")
            if (
                await card.count() != 1
                or not await card.get_by_role(
                    "button", name="add 1 " + label, exact=True
                ).is_visible()
            ):
                continue
            try:
                amount, club = price(await card.inner_text(), member)
            except Stop:
                continue
            offers.append(Offer(sku(await link.get_attribute("href")), label, amount, club))
        await self.check()
        return offers

    async def basket(self):
        await self.visit("trolley")
        main = self.page.get_by_role("main")
        if (
            await main.count() != 1
            or not await main.get_by_role(
                "heading", name=re.compile(r"^(your |my )?(basket|trolley)\b", re.I)
            ).first.is_visible()
            or await main.get_by_text(
                re.compile(r"^(?:show more|view all|load more|next page)", re.I)
            ).first.is_visible()
        ):
            raise Stop("review")
        result = {}
        quantities = main.get_by_label("Quantity", exact=True)
        for field in await quantities.all():
            row = field.locator("xpath=ancestor::*[self::li or self::article][1]")
            ids = {
                sku(await a.get_attribute("href"))
                for a in await row.locator('a:visible[href*="/products/"]').all()
            }
            if len(ids) != 1 or not await field.is_visible():
                raise Stop("review")
            key = ids.pop()
            quantity = await field.input_value()
            if key in result or not re.fullmatch("[1-9][0-9]?", quantity):
                raise Stop("review")
            result[key] = int(quantity)
        every = {
            sku(await a.get_attribute("href"))
            for a in await main.locator('a:visible[href*="/products/"]').all()
        }
        if set(result) != every or (
            not result
            and not await main.get_by_text(
                re.compile(r"(basket|trolley) is (currently )?empty", re.I)
            ).first.is_visible()
        ):
            raise Stop("review")
        await self.check()
        return result

    async def add(self, product, fresh):
        if product.sku in self.sent or not re.fullmatch(r"\d{6,12}", product.sku):
            raise Stop("unknown")
        await self.visit("products/" + product.sku)
        await fresh()
        await self.check()
        if self.page.url != BASE + "products/" + product.sku:
            raise Stop("changed")
        card = self.page.get_by_role("heading", level=1, name=product.name, exact=True).locator(
            "../.."
        )
        button = card.get_by_role("button", name="add 1 " + product.name, exact=True)
        field = card.get_by_label("Quantity", exact=True)
        if (
            await card.count() != 1
            or not await card.is_visible()
            or await button.count() != 1
            or not await button.is_visible()
            or not await button.is_enabled()
            or (await button.inner_text()).strip() != "Add"
            or not await field.is_visible()
            or await field.input_value() != "1"
            or price(await card.inner_text(), await self.member())
            != (product.pence, product.clubcard)
        ):
            raise Stop("changed")
        self.guard()
        self.sent.add(product.sku)
        await button.click(timeout=3000)
        await button.wait_for(state="hidden")
        await self.check()

    async def close(self):
        if self.watcher:
            self.watcher.cancel()
        await self.page.context.close()
