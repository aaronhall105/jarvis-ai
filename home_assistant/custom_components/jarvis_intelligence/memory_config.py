"""Load dedicated personal memory configuration."""

import json
import re
import stat
from pathlib import Path

from .memory_client import PersonalMemoryClient


def load_memory_client(config_directory):
    root = Path(config_directory) / "jarvis_intelligence_tls"

    config_path = root / "memory_client.json"
    ca_path = root / "ca.crt"

    if not config_path.is_file():
        return None

    if config_path.is_symlink():
        raise ValueError("Invalid configuration file")

    mode = stat.S_IMODE(config_path.stat().st_mode)

    if mode & 0o077:
        raise ValueError("Unsafe configuration permissions")

    if config_path.stat().st_size > 16384:
        raise ValueError("Configuration exceeds size limit")

    config = json.loads(config_path.read_text())

    if set(config) != {"secret", "accounts"}:
        raise ValueError("Invalid configuration structure")

    secret = config["secret"]

    if not isinstance(secret, str):
        raise ValueError("Invalid credential")

    if not re.fullmatch(r"[a-f0-9]{64}", secret):
        raise ValueError("Invalid credential")

    accounts = config["accounts"]

    if not isinstance(accounts, dict) or not accounts:
        raise ValueError("Invalid account bindings")

    return PersonalMemoryClient(
        bytes.fromhex(secret),
        ca_path,
        accounts,
    )



def load_memory_write_enabled(config_directory):
    """Load explicit opt-in for permanent memory writing."""

    import json
    import stat
    from pathlib import Path

    path = (
        Path(config_directory)
        / "jarvis_intelligence_tls"
        / "memory_policy.json"
    )

    try:
        if path.is_symlink():
            return False

        info = path.stat()

        if not stat.S_ISREG(info.st_mode):
            return False

        if info.st_mode & 0o077:
            return False

        if info.st_size > 4096:
            return False

        policy = json.loads(path.read_text())

        return (
            isinstance(policy, dict)
            and set(policy) == {"write_enabled"}
            and policy["write_enabled"] is True
        )

    except (OSError, ValueError, TypeError):
        return False
