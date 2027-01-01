"""A signed server hint. It never grants access or accepts caller-selected origins."""

from __future__ import annotations

import hmac
import html
import re
from urllib.parse import urlencode

_PAGE = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="referrer" content="no-referrer">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Connect Jarvis</title>
<style>body{margin:0;background:#eef5f5;color:#102c38;font:17px/1.5 system-ui}main{max-width:28rem;margin:10vh auto;padding:1.4rem}
h1{line-height:1.15}b{color:#00695e;letter-spacing:.12em;font-size:14px}a{display:block;border-radius:1rem;background:#00695e;color:white;text-align:center;text-decoration:none;font-weight:600;padding:1rem;margin:2rem 0}
small{display:block;color:#375563}</style></head>
<body><main><b>JARVIS / OWNER</b><h1>Connect your phone</h1>
<p>First update Jarvis to Alpha54 or later on this phone. Keep Tailscale connected.</p>
<p>Unlock Jarvis, review the verified server address and tap <strong>Connect this phone</strong>. Unlock again to check your accounts.</p>
<a href="__PAIRING_LINK__">Open Jarvis</a>
<small>This uses the existing mobile credential on your phone. The link cannot sign you in by itself. You approve each account separately.</small>
</main></body></html>"""


def setup_page(origin: str, token: str) -> str | None:
    if len(token) < 32 or not re.fullmatch(
        r"https://[a-z0-9-]+[.][a-z0-9.-]+[.]ts[.]net:18811", origin
    ):
        return None
    proof = hmac.digest(
        token.encode(), ("jarvis-owner-origin-v1\n" + origin).encode(), "sha256"
    ).hex()
    link = "jarvis://owner/connect?" + urlencode({"origin": origin, "proof": proof})
    return _PAGE.replace("__PAIRING_LINK__", html.escape(link))
