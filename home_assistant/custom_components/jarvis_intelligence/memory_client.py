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


    async def _management_request(
        self,
        account_id,
        operation,
        payload,
    ):
        import json

        routes = {
            "memory.list": "list",
            "memory.exact": "list",
            "memory.update": "update",
            "memory.retire": "retire",
        }

        if operation not in routes:
            raise PersonalMemoryError(
                "Invalid memory operation"
            )

        backend_subject = self._accounts.get(account_id)

        if backend_subject is None:
            raise PersonalMemoryError(
                "Personal memory access denied"
            )

        envelope = sign_request(
            self._secret,
            backend_subject,
            operation,
            payload,
        )

        url = (
            "https://192.168.1.41:8443"
            "/api/personal/v1/memory/"
            + routes[operation]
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
                    url,
                    json=envelope,
                    ssl=self._ssl,
                    allow_redirects=False,
                ) as response:

                    if response.status != 200:
                        raise PersonalMemoryError(
                            "Memory operation rejected"
                        )

                    body = bytearray()

                    async for chunk in response.content.iter_chunked(4096):
                        if len(body) + len(chunk) > 262144:
                            raise PersonalMemoryError(
                                "Memory response exceeds limit"
                            )

                        body.extend(chunk)

                    result = json.loads(body)

                    if (
                        not isinstance(result, dict)
                        or result.get("success") is not True
                    ):
                        raise PersonalMemoryError(
                            "Invalid memory response"
                        )

                    return result

        except PersonalMemoryError:
            raise
        except Exception:
            raise PersonalMemoryError(
                "Personal memory service unavailable"
            ) from None

    @staticmethod
    def _validate_record(record):
        if not isinstance(record, dict):
            raise PersonalMemoryError(
                "Invalid memory record"
            )

        if (
            type(record.get("id")) is not int
            or record["id"] <= 0
        ):
            raise PersonalMemoryError(
                "Invalid memory identifier"
            )

        for key, maximum in (
            ("category", 50),
            ("subject", 150),
            ("content", 2000),
            ("updated_at", 64),
        ):
            value = record.get(key)

            if (
                not isinstance(value, str)
                or not value.strip()
                or len(value) > maximum
            ):
                raise PersonalMemoryError(
                    "Invalid memory record"
                )

        return {
            key: record[key]
            for key in (
                "id",
                "category",
                "subject",
                "content",
                "updated_at",
            )
        }

    @staticmethod
    def _mutation_payload(
        memory_id,
        expected_updated_at,
    ):
        if type(memory_id) is not int or memory_id <= 0:
            raise PersonalMemoryError(
                "Invalid memory identifier"
            )

        if (
            not isinstance(expected_updated_at, str)
            or not expected_updated_at.strip()
            or len(expected_updated_at) > 64
        ):
            raise PersonalMemoryError(
                "Invalid memory revision"
            )

        return {
            "memory_id": memory_id,
            "expected_updated_at": expected_updated_at,
        }

    async def list_memories(
        self, account_id, limit=20, before_id=None
    ):
        if type(limit) is not int or not 1 <= limit <= 20:
            raise PersonalMemoryError(
                "Invalid memory result limit"
            )

        if before_id is not None and (
            type(before_id) is not int
            or not 1 <= before_id <= 9223372036854775807
        ):
            raise PersonalMemoryError(
                "Invalid memory cursor"
            )

        payload = {"limit": limit}

        if before_id is not None:
            payload["before_id"] = before_id

        result = await self._management_request(
            account_id,
            "memory.list",
            payload,
        )

        rows = result.get("memories")

        if (
            not isinstance(rows, list)
            or len(rows) > limit
            or type(result.get("count")) is not int
            or result["count"] != len(rows)
        ):
            raise PersonalMemoryError(
                "Invalid memory listing"
            )

        memories = [
            self._validate_record(row)
            for row in rows
        ]

        ids = [row["id"] for row in memories]

        if ids != sorted(set(ids), reverse=True):
            raise PersonalMemoryError(
                "Invalid memory ordering"
            )

        if before_id is not None and any(
            value >= before_id for value in ids
        ):
            raise PersonalMemoryError(
                "Invalid memory page"
            )

        has_more = result.get("has_more")
        cursor = result.get("next_cursor")

        if type(has_more) is not bool:
            raise PersonalMemoryError(
                "Invalid pagination response"
            )

        if has_more:
            if (
                len(ids) != limit
                or type(cursor) is not int
                or cursor != ids[-1]
            ):
                raise PersonalMemoryError(
                    "Invalid continuation cursor"
                )
        elif cursor is not None:
            raise PersonalMemoryError(
                "Unexpected continuation cursor"
            )

        return {
            "success": True,
            "count": len(memories),
            "memories": memories,
            "has_more": has_more,
            "next_cursor": cursor,
            "possibly_truncated": has_more,
        }

    async def find_exact(
        self, account_id, subject, category=None
    ):
        if (
            not isinstance(subject, str)
            or not subject.strip()
            or len(subject) > 150
        ):
            raise PersonalMemoryError(
                "Invalid memory subject"
            )

        payload = {"subject": subject}

        if category is not None:
            if (
                not isinstance(category, str)
                or not category.strip()
                or len(category) > 50
            ):
                raise PersonalMemoryError(
                    "Invalid memory category"
                )

            payload["category"] = category

        result = await self._management_request(
            account_id,
            "memory.exact",
            payload,
        )

        rows = result.get("memories")

        if (
            not isinstance(rows, list)
            or len(rows) > 2
            or type(result.get("count")) is not int
            or result["count"] != len(rows)
            or result.get("ambiguous") is not (len(rows) > 1)
        ):
            raise PersonalMemoryError(
                "Invalid exact lookup response"
            )

        memories = [
            self._validate_record(row)
            for row in rows
        ]

        if len({row["id"] for row in memories}) != len(memories):
            raise PersonalMemoryError(
                "Duplicate memory identifiers"
            )

        import re

        def normalise(value):
            value = value.casefold().strip()
            value = re.sub(r"^(?:my|the)\s+", "", value)
            return " ".join(value.rstrip(".?!").split())

        if any(
            normalise(row["subject"]) != normalise(subject)
            or (
                category is not None
                and row["category"] != category
            )
            for row in memories
        ):
            raise PersonalMemoryError(
                "Memory lookup mismatch"
            )

        return {
            "success": True,
            "count": len(memories),
            "ambiguous": len(memories) > 1,
            "memories": memories,
        }

    async def update(
        self,
        account_id,
        memory_id,
        expected_updated_at,
        content,
    ):
        payload = self._mutation_payload(
            memory_id,
            expected_updated_at,
        )

        if (
            not isinstance(content, str)
            or not content.strip()
            or len(content) > 2000
        ):
            raise PersonalMemoryError(
                "Invalid memory content"
            )

        payload["content"] = content.strip()

        result = await self._management_request(
            account_id,
            "memory.update",
            payload,
        )

        record = self._validate_record(
            result.get("memory")
        )

        if (
            record["id"] != memory_id
            or record["content"] != payload["content"]
            or record["updated_at"] == expected_updated_at
        ):
            raise PersonalMemoryError(
                "Memory update could not be verified"
            )

        return {
            "success": True,
            "memory": record,
        }

    async def retire(
        self,
        account_id,
        memory_id,
        expected_updated_at,
    ):
        payload = self._mutation_payload(
            memory_id,
            expected_updated_at,
        )

        result = await self._management_request(
            account_id,
            "memory.retire",
            payload,
        )

        if (
            result.get("retired") is not True
            or type(result.get("memory_id")) is not int
            or result["memory_id"] != memory_id
            or result.get("permanently_erased") is not False
        ):
            raise PersonalMemoryError(
                "Memory retirement could not be verified"
            )

        return {
            "success": True,
            "retired": True,
            "memory_id": memory_id,
            "permanently_erased": False,
        }
