import tempfile
import unittest
from pathlib import Path

from app.identity_policy import (
    GUEST,
    Permission,
    resolve_principal,
)
from app.memory_engine import MemoryEngine
from app.personal_memory_service import (
    PersonalMemoryService,
    PersonalMemoryAccessDenied,
)


class PersonalMemoryServiceTests(
    unittest.IsolatedAsyncioTestCase
):

    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.engine = MemoryEngine(
            str(Path(directory.name) / "memory.db")
        )

        self.service = PersonalMemoryService(
            self.engine
        )

    def principal(self, owner, *permissions):
        return resolve_principal(
            verified_subject=f"test-{owner}",
            account_bindings={
                "test-aaron": "aaron",
                "test-amber": "amber",
            },
            granted_permissions=frozenset(
                permissions
            ),
        )

    async def test_guest_read_denied(self):
        with self.assertRaises(
            PersonalMemoryAccessDenied
        ):
            await self.service.search(GUEST, "drink")

    async def test_guest_write_denied(self):
        with self.assertRaises(
            PersonalMemoryAccessDenied
        ):
            await self.service.save(
                GUEST, "personal", "Test", "Value"
            )

    async def test_read_only_cannot_write(self):
        principal = self.principal(
            "aaron", Permission.MEMORY_READ
        )

        with self.assertRaises(
            PersonalMemoryAccessDenied
        ):
            await self.service.save(
                principal,
                "personal", "Test", "Value",
            )

    async def test_write_only_cannot_read(self):
        principal = self.principal(
            "aaron", Permission.MEMORY_WRITE
        )

        with self.assertRaises(
            PersonalMemoryAccessDenied
        ):
            await self.service.search(
                principal, "Test"
            )

    async def test_separate_personal_memories(self):
        for owner, value in (
            ("aaron", "Tea"),
            ("amber", "Coffee"),
        ):
            principal = self.principal(
                owner,
                Permission.MEMORY_READ,
                Permission.MEMORY_WRITE,
            )

            result = await self.service.save(
                principal,
                "preference", "Drink", value,
            )

            self.assertTrue(result["success"])

        for owner, value in (
            ("aaron", "Tea"),
            ("amber", "Coffee"),
        ):
            principal = self.principal(
                owner, Permission.MEMORY_READ
            )

            result = await self.service.search(
                principal, "Drink"
            )

            self.assertEqual(result["count"], 1)
            self.assertEqual(
                result["memories"][0]["content"],
                value,
            )

    async def test_invalid_query_denied(self):
        principal = self.principal(
            "aaron", Permission.MEMORY_READ
        )

        for query in ("", " ", "x" * 501):
            with self.assertRaises(ValueError):
                await self.service.search(
                    principal, query
                )


if __name__ == "__main__":
    unittest.main()
