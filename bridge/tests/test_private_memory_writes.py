import tempfile
import unittest
from pathlib import Path

from app.memory_engine import MemoryEngine, MemoryError


class PrivateMemoryWriteTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)

        self.engine = MemoryEngine(str(Path(directory.name) / "memory.db"))

    async def test_private_save(self):
        row = await self.engine.save(
            "preference",
            "Favourite drink",
            "Tea",
            owner_key="aaron",
            private_only=True,
        )

        self.assertEqual(row["owner_key"], "aaron")
        self.assertEqual(row["subject_key"], "aaron")
        self.assertEqual(row["visibility"], "private")

    async def test_private_update(self):
        first = await self.engine.save(
            "preference",
            "Drink",
            "Tea",
            owner_key="aaron",
            private_only=True,
        )

        second = await self.engine.save(
            "preference",
            "Drink",
            "Coffee",
            owner_key="aaron",
            private_only=True,
        )

        self.assertEqual(first["id"], second["id"])
        self.assertEqual(second["content"], "Coffee")

        history = await self.engine.history(first["id"], owner_key="aaron")

        self.assertEqual(history[0]["snapshot"]["content"], "Tea")

    async def test_guest_denied(self):
        with self.assertRaises(MemoryError):
            await self.engine.save(
                "personal",
                "Test",
                "Value",
                owner_key="guest",
                private_only=True,
            )

    async def test_omitted_owner_denied(self):
        with self.assertRaises(MemoryError):
            await self.engine.save(
                "personal",
                "Test",
                "Value",
                private_only=True,
            )

    async def test_cross_user_subject_denied(self):
        with self.assertRaises(MemoryError):
            await self.engine.save(
                "personal",
                "Test",
                "Value",
                owner_key="aaron",
                subject_key="amber",
                private_only=True,
            )

    async def test_shared_visibility_denied(self):
        with self.assertRaises(MemoryError):
            await self.engine.save(
                "general",
                "Test",
                "Value",
                owner_key="aaron",
                visibility="household",
                private_only=True,
            )

    async def test_shared_record_preserved(self):
        original = await self.engine.save(
            "general",
            "Shared fact",
            "Original",
            owner_key="aaron",
            subject_key="household",
            visibility="household",
        )

        with self.assertRaises(MemoryError):
            await self.engine.save(
                "general",
                "Shared fact",
                "Changed",
                owner_key="aaron",
                private_only=True,
            )

        rows = await self.engine.list_memories(owner_key="aaron")

        row = next(r for r in rows if r["id"] == original["id"])

        self.assertEqual(row["content"], "Original")
        self.assertEqual(row["visibility"], "household")

    async def test_separate_user_records(self):
        for owner, value in (
            ("aaron", "Tea"),
            ("amber", "Coffee"),
        ):
            await self.engine.save(
                "preference",
                "Drink",
                value,
                owner_key=owner,
                private_only=True,
            )

        for owner, value in (
            ("aaron", "Tea"),
            ("amber", "Coffee"),
        ):
            rows = await self.engine.search(
                "Drink",
                owner_key=owner,
                private_only=True,
            )

            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["content"], value)


if __name__ == "__main__":
    unittest.main()
