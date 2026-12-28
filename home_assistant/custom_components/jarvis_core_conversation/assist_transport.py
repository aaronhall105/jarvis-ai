"""Choose the Assist connection without forwarding a dashboard or phone token."""

import re
import ssl
from pathlib import Path
from urllib.parse import urlsplit


def assist_connection(base_url: str, token: str, mobile: str) -> tuple[str, dict[str, str]]:
    base_url = base_url.rstrip("/")
    if not token:
        return f"{base_url}/api/assistant/ai/stream", {}
    url = urlsplit(base_url)
    if (
        url.scheme != "https"
        or not url.hostname
        or url.username is not None
        or url.port == 0
        or url.query
        or url.fragment
        or "\\" in base_url
        or any(ch.isspace() for ch in base_url)
        or not re.fullmatch(r"[A-Za-z0-9_-]{43,128}", token)
        or token == mobile.strip()
    ):
        raise ValueError("Assist requires a trusted HTTPS URL and its own credential.")
    return f"{base_url}/api/assistant/assist/stream", {"Authorization": f"JarvisAssist {token}"}


# This file is provisioned per installation and never included in a package.
CA_FILE = Path(__file__).with_name("pilot-ca.pem")


def assist_tls() -> ssl.SSLContext | bool:
    """Load a dedicated trust root without changing Home Assistant's global trust."""
    try:
        certificate = CA_FILE.read_text(encoding="ascii")
    except FileNotFoundError:
        return True
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=certificate)
    return context
