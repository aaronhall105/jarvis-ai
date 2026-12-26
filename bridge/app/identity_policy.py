"""Central identity policy for authenticated Jarvis requests."""

from dataclasses import dataclass
from enum import Enum
from typing import Mapping


class Permission(str, Enum):
    PUBLIC_SEARCH = "public.search"
    PUBLIC_NEWS = "public.news"
    SYSTEM_HEALTH = "system.health"
    MEMORY_READ = "memory.read"
    MEMORY_WRITE = "memory.write"
    HISTORY_READ = "history.read"
    PERSONAL_TASKS = "personal.tasks"
    EMAIL_READ = "email.read"
    CALENDAR_READ = "calendar.read"
    ADMIN = "admin"


PUBLIC_PERMISSIONS = frozenset(
    {
        Permission.PUBLIC_SEARCH,
        Permission.PUBLIC_NEWS,
        Permission.SYSTEM_HEALTH,
    }
)

PERSONAL_PERMISSIONS = frozenset(
    {
        Permission.MEMORY_READ,
        Permission.MEMORY_WRITE,
        Permission.HISTORY_READ,
        Permission.PERSONAL_TASKS,
        Permission.EMAIL_READ,
        Permission.CALENDAR_READ,
    }
)


@dataclass(frozen=True, slots=True)
class Principal:
    user_key: str
    authenticated: bool
    permissions: frozenset[Permission]

    def allows(self, permission: Permission) -> bool:
        return permission in self.permissions

    def allows_personal(
        self,
        permission: Permission,
        owner_key: str,
    ) -> bool:
        return (
            self.authenticated
            and permission in PERSONAL_PERMISSIONS
            and permission in self.permissions
            and self.user_key == owner_key
        )


GUEST = Principal(
    user_key="guest",
    authenticated=False,
    permissions=PUBLIC_PERMISSIONS,
)


def resolve_principal(
    *,
    verified_subject: str | None,
    account_bindings: Mapping[str, str],
    granted_permissions: frozenset[Permission],
) -> Principal:
    """Resolve an identity supplied by a trusted verifier.

    Never pass model arguments, display names, unverified
    HTTP fields or speaker recognition results as verified
    subjects.
    """

    if not verified_subject:
        return GUEST

    user_key = account_bindings.get(verified_subject)

    if user_key not in {"aaron", "amber"}:
        return GUEST

    permissions = PUBLIC_PERMISSIONS | (granted_permissions & PERSONAL_PERMISSIONS)

    return Principal(
        user_key=user_key,
        authenticated=True,
        permissions=permissions,
    )
