"""Sign authenticated Jarvis personal memory requests."""

import hashlib
import hmac
import json
import secrets
import time


def sign_request(secret, subject, operation, payload):
    if not isinstance(secret, bytes) or len(secret) != 32:
        raise ValueError("Invalid signing credential")

    if operation not in {
        "memory.search",
        "memory.list",
        "memory.exact",
        "memory.context",
        "memory.save",
        "memory.update",
        "memory.retire",
    }:
        raise ValueError("Operation not permitted")

    timestamp = int(time.time())
    nonce = secrets.token_hex(24)

    message = json.dumps(
        {
            "audience": "jarvis-personal-memory-v1",
            "subject": subject,
            "operation": operation,
            "timestamp": timestamp,
            "nonce": nonce,
            "payload": payload,
        },
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    signature = hmac.new(
        secret,
        message,
        hashlib.sha256,
    ).hexdigest()

    return {
        "subject": subject,
        "operation": operation,
        "timestamp": timestamp,
        "nonce": nonce,
        "payload": payload,
        "signature": signature,
    }
