"""Permission-enforced personal memory operations."""

from .identity_policy import Permission, Principal
from .memory_engine import MemoryEngine


class PersonalMemoryAccessDenied(PermissionError):
    """The principal lacks the required memory permission."""


class PersonalMemoryService:
    def __init__(self, engine: MemoryEngine):
        self.engine = engine

    @staticmethod
    def _require(
        principal: Principal,
        permission: Permission,
    ) -> str:

        owner = principal.user_key

        if owner not in {"aaron", "amber"}:
            raise PersonalMemoryAccessDenied("Personal memory access denied.")

        if not principal.allows_personal(permission, owner):
            raise PersonalMemoryAccessDenied("Personal memory access denied.")

        return owner

    async def search(
        self,
        principal: Principal,
        query: str,
        limit: int = 8,
    ) -> dict:

        owner = self._require(
            principal,
            Permission.MEMORY_READ,
        )

        if not isinstance(query, str):
            raise ValueError("Invalid memory query.")

        query = query.strip()

        if not query or len(query) > 500:
            raise ValueError("Invalid memory query.")

        rows = await self.engine.search(
            query=query,
            limit=max(1, min(int(limit), 20)),
            owner_key=owner,
            private_only=True,
        )

        memories = [
            {
                "id": row["id"],
                "category": row["category"],
                "subject": row["subject"],
                "content": row["content"],
                "updated_at": row["updated_at"],
            }
            for row in rows
            if row["owner_key"] == owner
            and row["subject_key"] == owner
            and row["visibility"] == "private"
        ]

        return {
            "success": True,
            "count": len(memories),
            "memories": memories,
        }

    async def contextual_search(
        self,
        principal: Principal,
        query: str,
    ) -> dict:
        owner = self._require(
            principal,
            Permission.MEMORY_READ,
        )

        if not isinstance(query, str) or not query.strip() or len(query) > 500:
            raise ValueError("Invalid contextual query.")

        memories = await self.engine.search_contextual_memories(
            owner_key=owner,
            query=query,
        )

        return {
            "success": True,
            "count": len(memories),
            "memories": memories,
        }

    async def save(
        self,
        principal: Principal,
        category: str,
        subject: str,
        content: str,
    ) -> dict:

        owner = self._require(
            principal,
            Permission.MEMORY_WRITE,
        )

        row = await self.engine.save(
            category=category,
            subject=subject,
            content=content,
            owner_key=owner,
            subject_key=owner,
            visibility="private",
            source="explicit_user",
            confidence=1.0,
            private_only=True,
            create_only=True,
        )

        return {
            "success": True,
            "memory": {
                "id": row["id"],
                "category": row["category"],
                "subject": row["subject"],
                "content": row["content"],
            },
        }

    @staticmethod
    def _public_record(row):
        return {
            "id": row["id"],
            "category": row["category"],
            "subject": row["subject"],
            "content": row["content"],
            "updated_at": row["updated_at"],
        }

    async def list_memories(
        self,
        principal: Principal,
        limit: int = 20,
        before_id: int | None = None,
    ) -> dict:

        owner = self._require(
            principal,
            Permission.MEMORY_READ,
        )

        page = await self.engine.list_private_memory_page(
            owner_key=owner,
            limit=limit,
            before_id=before_id,
        )

        memories = [
            self._public_record(row)
            for row in page["memories"]
            if row["owner_key"] == owner
            and row["subject_key"] == owner
            and row["visibility"] == "private"
        ]

        if len(memories) != len(page["memories"]):
            raise PersonalMemoryAccessDenied("Personal memory access denied.")

        return {
            "success": True,
            "count": len(memories),
            "memories": memories,
            "limit": limit,
            "has_more": page["has_more"],
            "next_cursor": page["next_cursor"],
        }

    async def find_exact(
        self,
        principal: Principal,
        subject: str,
        category: str | None = None,
    ) -> dict:

        owner = self._require(
            principal,
            Permission.MEMORY_READ,
        )

        rows = await self.engine.find_private_memory_exact(
            owner_key=owner,
            subject=subject,
            category=category,
        )

        memories = [
            self._public_record(row)
            for row in rows
            if row["owner_key"] == owner
            and row["subject_key"] == owner
            and row["visibility"] == "private"
        ]

        if len(memories) != len(rows):
            raise PersonalMemoryAccessDenied("Personal memory access denied.")

        return {
            "success": True,
            "count": len(memories),
            "ambiguous": len(memories) > 1,
            "memories": memories,
        }

    async def update(
        self,
        principal: Principal,
        memory_id: int,
        expected_updated_at: str,
        content: str,
    ) -> dict:

        owner = self._require(
            principal,
            Permission.MEMORY_WRITE,
        )

        row = await self.engine.update_private_memory(
            owner_key=owner,
            memory_id=memory_id,
            expected_updated_at=expected_updated_at,
            content=content,
        )

        return {
            "success": True,
            "memory": self._public_record(row),
        }

    async def retire(
        self,
        principal: Principal,
        memory_id: int,
        expected_updated_at: str,
    ) -> dict:

        owner = self._require(
            principal,
            Permission.MEMORY_WRITE,
        )

        retired = await self.engine.retire_private_memory(
            owner_key=owner,
            memory_id=memory_id,
            expected_updated_at=expected_updated_at,
        )

        return {
            "success": retired,
            "retired": retired,
            "memory_id": memory_id,
            "permanently_erased": False,
        }
