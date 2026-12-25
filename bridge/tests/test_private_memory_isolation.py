import tempfile
import unittest
from pathlib import Path

from app.memory_engine import MemoryEngine


class PrivateMemoryIsolationTests(
    unittest.IsolatedAsyncioTestCase
):

    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.engine = MemoryEngine(
            str(Path(directory.name) / "memory.db")
        )

        for owner in ("aaron", "amber"):
            await self.engine.save(
                category="preference",
                subject="Favourite drink",
                content=f"{owner} prefers tea.",
                owner_key=owner,
                subject_key=owner,
                visibility="private",
            )

        await self.engine.save(
            category="general",
            subject="Shared drink",
            content="Household tea preference.",
            owner_key="aaron",
            subject_key="household",
            visibility="household",
        )

        await self.engine.save(
            category="personal",
            subject="Other person drink",
            content="Amber prefers coffee.",
            owner_key="aaron",
            subject_key="amber",
            visibility="subject_and_owner",
        )

    async def test_aaron_private_only(self):
        rows = await self.engine.search(
            "drink",
            owner_key="aaron",
            private_only=True,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["owner_key"], "aaron")
        self.assertEqual(rows[0]["subject_key"], "aaron")
        self.assertEqual(rows[0]["visibility"], "private")

    async def test_amber_private_only(self):
        rows = await self.engine.search(
            "drink",
            owner_key="amber",
            private_only=True,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["owner_key"], "amber")
        self.assertEqual(rows[0]["subject_key"], "amber")
        self.assertEqual(rows[0]["visibility"], "private")

    async def test_guest_denied(self):
        rows = await self.engine.search(
            "drink",
            owner_key="guest",
            private_only=True,
        )
        self.assertEqual(rows, [])

    async def test_missing_owner_denied(self):
        for owner in (None, "", "Aaron Guest"):
            rows = await self.engine.search(
                "drink",
                owner_key=owner,
                private_only=True,
            )
            self.assertEqual(rows, [])

    async def test_omitted_owner_denied(self):
        rows = await self.engine.search(
            "drink",
            private_only=True,
        )
        self.assertEqual(rows, [])

    async def test_existing_shared_search_preserved(self):
        rows = await self.engine.search(
            "drink",
            owner_key="amber",
        )
        self.assertTrue(any(
            row["visibility"] == "household"
            for row in rows
        ))
        self.assertTrue(any(
            row["visibility"] == "subject_and_owner"
            for row in rows
        ))


if __name__ == "__main__":
    unittest.main()
