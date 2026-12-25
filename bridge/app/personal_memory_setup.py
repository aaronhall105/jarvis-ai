"""Opt-in configuration for the personal memory API."""

import json
import re
from pathlib import Path

from .identity_policy import Permission
from .personal_memory_api import create_personal_memory_router
from .personal_memory_service import PersonalMemoryService
from .personal_replay_store import PersonalReplayStore
from .personal_request_auth import PersonalRequestVerifier


def configure_personal_memory(
    app,
    settings,
    memory,
    data_directory,
):
    if not settings.jarvis_personal_memory_enabled:
        return False

    secret_hex = (
        settings.jarvis_personal_memory_secret
        .get_secret_value()
    )

    if not re.fullmatch(r"[a-fA-F0-9]{64}", secret_hex):
        raise ValueError(
            "Invalid personal memory signing credential."
        )

    try:
        accounts = json.loads(
            settings.jarvis_personal_memory_accounts
        )
    except ValueError:
        raise ValueError(
            "Invalid personal memory account configuration."
        ) from None

    if not isinstance(accounts, dict) or not accounts:
        raise ValueError(
            "Personal memory account bindings required."
        )

    bindings = {}
    permissions = {}
    owners = set()

    allowed = {
        Permission.MEMORY_READ.value:
            Permission.MEMORY_READ,
        Permission.MEMORY_WRITE.value:
            Permission.MEMORY_WRITE,
    }

    for account_id, account in accounts.items():

        if not isinstance(account_id, str):
            raise ValueError("Invalid account identifier.")

        if not re.fullmatch(
            r"[a-fA-F0-9]{32}", account_id
        ):
            raise ValueError("Invalid account identifier.")

        if not isinstance(account, dict):
            raise ValueError("Invalid account binding.")

        if set(account) != {"owner", "permissions"}:
            raise ValueError("Invalid account binding.")

        owner = account["owner"]
        grants = account["permissions"]

        if owner not in ("aaron", "amber"):
            raise ValueError("Invalid memory owner.")

        if owner in owners:
            raise ValueError("Duplicate memory owner.")

        if not isinstance(grants, list) or not grants:
            raise ValueError("Invalid memory permissions.")

        if any(
            not isinstance(grant, str)
            or grant not in allowed
            for grant in grants
        ):
            raise ValueError("Invalid memory permissions.")

        owners.add(owner)
        bindings[account_id] = owner
        permissions[account_id] = frozenset(
            allowed[grant] for grant in grants
        )

    replay_store = PersonalReplayStore(
        Path(data_directory)
        / "jarvis_personal_replay.db"
    )

    verifier = PersonalRequestVerifier(
        bytes.fromhex(secret_hex),
        bindings,
        permissions,
        replay_store=replay_store,
    )

    app.include_router(
        create_personal_memory_router(
            PersonalMemoryService(memory),
            verifier,
        )
    )

    return True
