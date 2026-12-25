"""Authenticated HTTPS client for Jarvis personal memory."""

import re
import ssl

import aiohttp

from .request_signing import sign_request


MEMORY_URL = (
    "https://192.168.1.41:8443"
    "/api/personal/v1/memory/search"
)


class PersonalMemoryError(Exception):
    """Personal memory request failed."""


class PersonalMemoryClient:

    def __init__(self, secret, ca_file, account_bindings):
        if not isinstance(secret, bytes) or len(secret) != 32:
            raise ValueError("Invalid memory credential")

        self._secret = secret
        self._ssl = ssl.create_default_context(
            cafile=str(ca_file)
        )

        self._accounts = dict(account_bindings)

        for account, subject in self._accounts.items():
            if not re.fullmatch(r"[a-f0-9]{32}", account):
                raise ValueError("Invalid account binding")

            if not re.fullmatch(r"[a-f0-9]{32}", subject):
                raise ValueError("Invalid backend binding")

        if len(set(self._accounts.values())) != len(self._accounts):
            raise ValueError("Duplicate backend binding")

    def account_allowed(self, account_id):
        return account_id in self._accounts

    async def search(self, account_id, query, limit=5):
        subject = self._accounts.get(account_id)

        if subject is None:
            raise PersonalMemoryError(
                "Personal memory access denied"
            )

        if not isinstance(query, str):
            raise PersonalMemoryError("Invalid memory query")

        query = query.strip()

        if not query or len(query) > 500:
            raise PersonalMemoryError("Invalid memory query")

        if type(limit) is not int or not 1 <= limit <= 10:
            raise PersonalMemoryError("Invalid result limit")

        envelope = sign_request(
            self._secret,
            subject,
            "memory.search",
            {
                "query": query,
                "limit": limit,
            },
        )

        timeout = aiohttp.ClientTimeout(
            total=10,
            connect=5,
        )

        try:
            async with aiohttp.ClientSession(
                timeout=timeout,
                trust_env=False,
            ) as session:

                async with session.post(
                    MEMORY_URL,
                    json=envelope,
                    ssl=self._ssl,
                    allow_redirects=False,
                ) as response:

                    if response.status != 200:
                        raise PersonalMemoryError(
                            "Personal memory request rejected"
                        )

                    body = bytearray()

                    async for chunk in response.content.iter_chunked(4096):
                        body.extend(chunk)

                        if len(body) > 65536:
                            raise PersonalMemoryError(
                                "Memory response exceeds limit"
                            )

                    import json

                    result = json.loads(body)

                    if (
                        not isinstance(result, dict)
                        or result.get("success") is not True
                        or not isinstance(result.get("memories"), list)
                    ):
                        raise PersonalMemoryError(
                            "Invalid memory response"
                        )

                    memories = result["memories"]

                    if len(memories) > limit:
                        raise PersonalMemoryError(
                            "Invalid memory result count"
                        )

                    for item in memories:
                        if not isinstance(item, dict):
                            raise PersonalMemoryError(
                                "Invalid memory record"
                            )

                    return {
                        "success": True,
                        "count": len(memories),
                        "memories": memories,
                    }

        except PersonalMemoryError:
            raise
        except Exception:
            raise PersonalMemoryError(
                "Personal memory service unavailable"
            ) from None


    async def save(self, account_id, category, subject, content):
        backend_subject = self._accounts.get(account_id)

        if backend_subject is None:
            raise PersonalMemoryError(
                "Personal memory access denied"
            )

        payload = {}

        for key, value, maximum in (
            ("category", category, 50),
            ("subject", subject, 150),
            ("content", content, 2000),
        ):
            if not isinstance(value, str):
                raise PersonalMemoryError(
                    "Invalid memory information"
                )

            value = value.strip()

            if not value or len(value) > maximum:
                raise PersonalMemoryError(
                    "Invalid memory information"
                )

            payload[key] = value

        envelope = sign_request(
            self._secret,
            backend_subject,
            "memory.save",
            payload,
        )

        timeout = aiohttp.ClientTimeout(
            total=10,
            connect=5,
        )

        try:
            async with aiohttp.ClientSession(
                timeout=timeout,
                trust_env=False,
            ) as session:

                async with session.post(
                    "https://192.168.1.41:8443"
                    "/api/personal/v1/memory/save",
                    json=envelope,
                    ssl=self._ssl,
                    allow_redirects=False,
                ) as response:

                    if response.status != 200:
                        raise PersonalMemoryError(
                            "Memory creation rejected"
                        )

                    body = bytearray()

                    async for chunk in response.content.iter_chunked(4096):
                        body.extend(chunk)

                        if len(body) > 16384:
                            raise PersonalMemoryError(
                                "Memory response exceeds limit"
                            )

                    import json

                    result = json.loads(body)

                    if (
                        not isinstance(result, dict)
                        or result.get("success") is not True
                        or not isinstance(result.get("memory"), dict)
                    ):
                        raise PersonalMemoryError(
                            "Invalid memory creation response"
                        )

                    memory = result["memory"]

                    if (
                        type(memory.get("id")) is not int
                        or memory["id"] <= 0
                        or any(
                            not isinstance(memory.get(key), str)
                            for key in (
                                "category",
                                "subject",
                                "content",
                            )
                        )
                    ):
                        raise PersonalMemoryError(
                            "Invalid saved memory record"
                        )

                    return {
                        "success": True,
                        "memory": {
                            key: memory[key]
                            for key in (
                                "id",
                                "category",
                                "subject",
                                "content",
                            )
                        },
                    }

        except PersonalMemoryError:
            raise
        except Exception:
            raise PersonalMemoryError(
                "Personal memory service unavailable"
            ) from None
