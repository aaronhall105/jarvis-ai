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
            raise PersonalMemoryAccessDenied(
                "Personal memory access denied."
            )

        if not principal.allows_personal(
            permission, owner
        ):
            raise PersonalMemoryAccessDenied(
                "Personal memory access denied."
            )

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
