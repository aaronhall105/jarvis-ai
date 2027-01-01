"""Private, interactive owner console. No HTTP endpoint, model tools or chat approvals."""

from __future__ import annotations

import asyncio
import base64
import getpass
import hashlib
import json
import os
import re
import secrets
import sys
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

import httpx
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

from app.browser_review import ALIAS, Proposal, TTL, claim, pending
from app.openai_web_search import _PinnedPublicTransport, assert_public_url
from app.public_browser import exchange, public_url, plain

VAULT = Path("/app/config/browser-owner")
VERSION = "jarvis-owner-v1"
WRITES = {"basket", "form", "order", "message", "payment", "account change", "cancellation"}
READS = {"read orders", "read account", "read basket", "read bookings"}
_ID = re.compile(r"[A-Za-z0-9_-]{1,96}")


def require(ok: bool) -> None:
    if not ok:
        raise ValueError("Owner verification failed")


def canonical(obj: Any) -> bytes:
    return json.dumps(
        obj, ensure_ascii=True, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()


def fingerprint(obj: Any) -> str:
    return hashlib.sha256(canonical(obj)).hexdigest()


def private_dir() -> None:
    VAULT.mkdir(mode=0o700, exist_ok=True)
    require(
        not VAULT.is_symlink()
        and VAULT.stat().st_uid == os.geteuid()
        and VAULT.stat().st_mode & 0o077 == 0
    )


def profile_path(alias: str) -> Path:
    require(re.fullmatch(ALIAS, alias) is not None)
    return VAULT / (alias + ".sealed")


@dataclass(frozen=True, repr=False)
class Profile:
    alias: str
    origin: str
    account: str
    bearer: str
    expires: int
    page_path: str = ""

    def validate(self) -> None:
        profile_path(self.alias)
        require(public_url(self.origin) == self.origin + "/" and "/" not in self.origin[8:])
        require(
            bool(_ID.fullmatch(self.account))
            and 12 <= len(self.bearer) <= 4096
            and self.bearer.isascii()
            and self.bearer.isprintable()
            and " " not in self.bearer
        )
        require(time.time() < self.expires)
        if self.page_path:
            require(re.fullmatch(r"/[a-zA-Z0-9/_-]{0,256}", self.page_path) is not None)
            require(
                not re.search(
                    r"(?i)(?:logout|verify|confirm|delete|unsubscribe|activate|pay|checkout|submit|purchase|cancel|token|reset)",
                    self.page_path,
                )
            )


def cipher(password: str, salt: bytes) -> Fernet:
    require(16 <= len(password) <= 512)
    raw = Scrypt(salt=salt, length=32, n=2**15, r=8, p=1).derive(password.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


def save_profile(profile: Profile, password: str) -> None:
    profile.validate()
    private_dir()
    salt = secrets.token_bytes(16)
    data = salt + cipher(password, salt).encrypt(canonical(asdict(profile)))
    with profile_path(profile.alias).open("xb") as fp:
        fp.write(data)


def load_profile(alias: str, password: str) -> Profile:
    private_dir()
    blob = profile_path(alias).read_bytes()
    profile = Profile(**json.loads(cipher(password, blob[:16]).decrypt(blob[16:])))
    require(profile.alias == alias)
    profile.validate()
    return profile


def unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    require(len(result) == len(pairs))
    return result


class Provider:
    """Fixed, reviewed API contract. No URL, credentials or headers come from page content."""

    def __init__(self, profile: Profile):
        self.profile = profile

    async def request(self, route: str, payload: dict[str, Any], key: str = "") -> dict[str, Any]:
        self.profile.validate()
        require(route in ("read", "preview", "commit", "receipt"))
        require((route == "commit") == bool(key))
        url = self.profile.origin + "/jarvis/v1/" + route
        await assert_public_url(url)
        headers = {
            "Authorization": "Bearer " + self.profile.bearer,
            "Accept-Encoding": "identity",
            "Accept": "application/json",
            "Content-Type": "application/json",
        }
        if key:
            headers.update({"Idempotency-Key": key, "If-Match": '"' + payload["revision"] + '"'})
        async with (
            asyncio.timeout(12),
            httpx.AsyncClient(
                transport=_PinnedPublicTransport(),
                trust_env=False,
                follow_redirects=False,
                timeout=8,
            ) as client,
        ):
            async with client.stream(
                "POST", url, content=canonical(payload), headers=headers
            ) as res:
                require(
                    res.status_code == 200
                    and res.headers.get("content-type", "").split(";")[0] == "application/json"
                )
                require(res.headers.get("content-encoding", "identity") == "identity")
                body = bytearray()
                async for part in res.aiter_raw():
                    require(len(body) + len(part) <= 32768)
                    body.extend(part)
        data = json.loads(body, object_pairs_hook=unique)
        require(
            isinstance(data, dict)
            and data.get("version") == VERSION
            and data.get("account") == self.profile.account
        )
        return data


def check_quote(quote: dict[str, Any], request: dict[str, Any]) -> None:
    require(
        quote.get("account") == request["account"]
        and quote.get("request_hash") == fingerprint(request)
    )
    require(quote.get("status") == "preview" and quote.get("action") == request["task"])
    require(
        all(
            isinstance(quote.get(k), str) and bool(_ID.fullmatch(quote[k]))
            for k in ("quote_id", "revision")
        )
    )
    require(
        type(quote.get("expires")) is int and time.time() < quote["expires"] <= time.time() + TTL
    )
    require(isinstance(quote.get("recipient"), str) and bool(quote["recipient"].strip()))
    require(isinstance(quote.get("details"), dict) and bool(quote["details"]))
    require(type(quote.get("total_minor")) is int and 0 <= quote["total_minor"] <= 10**10)
    require(
        isinstance(quote.get("currency"), str)
        and re.fullmatch("[A-Z]{3}", quote["currency"]) is not None
    )
    require(quote.get("recurring") is False and len(canonical(quote)) <= 6500)
    if request["task"] in ("order", "basket"):
        items = quote["details"].get("items")
        require(isinstance(items, list) and bool(items))
        for item in items:
            require(
                isinstance(item, dict)
                and bool(item.get("name"))
                and type(item.get("quantity")) is int
                and item["quantity"] > 0
            )
    if request["task"] == "message":
        require(bool(quote["details"].get("body")))
    if request["task"] == "form":
        require(bool(quote["details"].get("fields")))


def display(record: Any) -> None:
    # Escape terminal controls and bidirectional text, including provider-supplied strings.
    print(json.dumps(record, indent=2, sort_keys=True, ensure_ascii=True, allow_nan=False))


def record(key: str, status: str, digest: str) -> None:
    require(re.fullmatch("[0-9a-f]{12}", key) is not None)
    private_dir()
    with (VAULT / (key + "." + status)).open("xb") as out:
        out.write(
            canonical({"review": key, "status": status, "digest": digest, "time": int(time.time())})
        )
        out.flush()
        os.fsync(out.fileno())
    fd = os.open(VAULT, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


async def private_page(profile: Profile, proposal: Proposal) -> str:
    profile.validate()
    require(bool(profile.page_path) and proposal.task in READS | {"form"})
    draft = {}
    if proposal.task == "form":
        for item in proposal.detail.split(";"):
            label, separator, value = item.partition("=")
            label = label.strip()
            require(bool(separator and value.strip()) and label not in draft)
            require(
                bool(re.fullmatch("[a-zA-Z0-9 _-]{1,48}", label))
                and not re.search("password|secret|pin|token|card|security|cvv|otp", label, re.I)
            )
            draft[label] = value.strip()
        require(0 < len(draft) <= 12)
    url = profile.origin + profile.page_path
    await assert_public_url(url)
    async with (
        asyncio.timeout(20),
        httpx.AsyncClient(
            transport=_PinnedPublicTransport(), trust_env=False, follow_redirects=False, timeout=8
        ) as client,
    ):
        async with client.stream(
            "GET",
            url,
            headers={"Authorization": "Bearer " + profile.bearer, "Accept-Encoding": "identity"},
        ) as res:
            require(
                res.status_code == 200
                and res.headers.get("content-type", "").split(";")[0] == "text/html"
            )
            require(
                res.headers.get("content-encoding", "identity") == "identity"
                and not res.headers.get("content-disposition")
            )
            body = bytearray()
            async for part in res.aiter_raw():
                require(len(body) + len(part) <= 1000000)
                body.extend(part)
        page = await exchange(
            {
                "private": True,
                "url": url,
                "draft": draft,
                "resources": {
                    url: {
                        "kind": "document",
                        "mime": "text/html; charset=utf-8",
                        "body": base64.b64encode(body).decode(),
                    }
                },
            }
        )
    require(page.get("draft") == draft)
    display({"site": url, "untrusted_page": plain(page["text"], 8000), "local_draft": draft})
    return (
        "Offline form preview only. No submission."
        if draft
        else "Page read. Verify the displayed account and contents."
    )


async def review(
    provider: Provider, key: str, created: int, proposal: Proposal, ask: Callable[[str], str]
) -> str:
    profile = provider.profile
    profile.validate()
    require(proposal.site == profile.alias and proposal.task in READS | WRITES)
    require(0 <= time.time() - created < TTL)
    request = {
        "version": VERSION,
        "account": profile.account,
        "review_id": key,
        "task": proposal.task,
        "detail": proposal.detail,
    }
    display({"untrusted_request": request, "site": profile.origin + profile.page_path})
    if (
        ask(
            "Type REVIEW "
            + key
            + " to send these details for a private read or non-binding preview. "
        )
        != "REVIEW " + key
    ):
        return "Not submitted."
    require(0 <= time.time() - created < TTL)
    claim(key, proposal, created, "claimed")
    if profile.page_path:
        return await private_page(profile, proposal)
    if proposal.task in READS:
        info = await provider.request("read", request)
        require(info["status"] == "read" and info["request_hash"] == fingerprint(request))
        display(info["result"])
        return "Private read completed."
    quote = await provider.request("preview", request)
    check_quote(quote, request)
    digest = fingerprint({"site": profile.origin, "request": request, "quote": quote})
    display({"provider_preview": quote, "verified_origin": profile.origin})
    amount = quote["total_minor"]
    phrase = f"APPROVE {key} {digest[:10]} {quote['currency']} {amount} MINOR"
    print("Total in minor units including charges.", amount, quote["currency"])
    deadline = time.monotonic() + 90
    if ask("Only if you approve this exact action, type " + phrase + " ") != phrase:
        return "Declined. No commit sent."
    current = await provider.request("preview", request)
    check_quote(current, request)
    require(fingerprint({"site": profile.origin, "request": request, "quote": current}) == digest)
    profile.validate()
    require(0 <= time.time() - created < TTL and time.monotonic() < deadline)
    payload = {
        "version": VERSION,
        "account": profile.account,
        "quote_id": quote["quote_id"],
        "revision": quote["revision"],
        "request_hash": fingerprint(request),
        "quote_hash": fingerprint(quote),
        "review_id": key,
        "expires": min(
            quote["expires"], created + TTL, int(time.time() + max(0, deadline - time.monotonic()))
        ),
    }
    require(payload["expires"] > time.time())
    record(key, "dispatching", digest)
    try:
        accepted = await provider.request("commit", payload, key)
        require(
            accepted.get("status") in ("accepted", "confirmed") and accepted.get("review_id") == key
        )
        receipt = await provider.request("receipt", payload)
        require(
            receipt.get("status") == "confirmed"
            and all(
                receipt.get(k) == payload[k]
                for k in ("quote_hash", "review_id", "quote_id", "account", "revision")
            )
        )
        require(
            isinstance(receipt.get("receipt_id"), str)
            and bool(_ID.fullmatch(receipt["receipt_id"]))
        )
        record(key, "confirmed", digest)
        display({"confirmed_receipt": receipt["receipt_id"]})
        return "Confirmed by the provider."
    except Exception:
        return "Outcome unknown. Check the provider directly. Do not retry."


async def console() -> None:
    require(sys.stdin.isatty() and sys.stdout.isatty() and len(sys.argv) >= 2)
    os.umask(0o077)
    command = sys.argv[1]
    if command in ("connect", "connect-page"):
        alias = input("Local site alias ").strip()
        origin = input("Reviewed HTTPS provider origin ").strip()
        account = input("Provider account reference ").strip()
        path = (
            input("Exact approved read-only HTML path ").strip()
            if command == "connect-page"
            else ""
        )
        require(command == "connect" or bool(path))
        secret = getpass.getpass("Scoped provider access token ")
        password = getpass.getpass("New vault passphrase, at least 16 characters ")
        require(password == getpass.getpass("Repeat passphrase "))
        save_profile(
            Profile(alias, origin, account, secret, int(time.time()) + 30 * 86400, path), password
        )
        print("Profile sealed locally. Connection unverified until a private read succeeds.")
        return
    rows = pending()
    if command == "list":
        for key, created, proposal in rows:
            display(
                {
                    "request": key,
                    "expires": created + TTL,
                    "site": proposal.site,
                    "task": proposal.task,
                }
            )
        return
    require(len(sys.argv) == 3)
    key, created, proposal = next(row for row in rows if row[0] == sys.argv[2])
    if command == "draft":
        display({"local_unverified_draft": asdict(proposal), "id": key, "expiry": created + TTL})
        return
    if command == "decline":
        claim(key, proposal, created, "declined")
        print("Declined.")
        return
    require(command == "review")
    profile = load_profile(proposal.site, getpass.getpass("Unlock site profile "))
    print(await review(Provider(profile), key, created, proposal, input))


if __name__ == "__main__":
    try:
        asyncio.run(console())
    except (Exception, KeyboardInterrupt):
        sys.exit(
            "Review interrupted or unavailable. No success verified. Check the site before making a new request."
        )
