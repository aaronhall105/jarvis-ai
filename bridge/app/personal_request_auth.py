"""Dedicated authentication for personal assistant requests."""

import hashlib
import hmac
import json
import re
import secrets
import threading
import time

from .identity_policy import (
    Permission,
    resolve_principal,
)


class RequestAuthenticationError(PermissionError):
    """Request authentication failed."""


def canonical_request(
    subject,
    operation,
    timestamp,
    nonce,
    payload,
):
    return json.dumps(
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


def sign_request(
    secret,
    subject,
    operation,
    payload,
):
    timestamp = int(time.time())
    nonce = secrets.token_hex(24)

    message = canonical_request(
        subject,
        operation,
        timestamp,
        nonce,
        payload,
    )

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


class PersonalRequestVerifier:

    OPERATIONS = {
        "memory.search": Permission.MEMORY_READ,
        "memory.list": Permission.MEMORY_READ,
        "memory.exact": Permission.MEMORY_READ,
        "memory.save": Permission.MEMORY_WRITE,
        "memory.update": Permission.MEMORY_WRITE,
        "memory.retire": Permission.MEMORY_WRITE,
    }

    def __init__(
        self,
        secret,
        account_bindings,
        account_permissions,
        *,
        replay_store=None,
    ):
        if not isinstance(secret, bytes) or len(secret) < 32:
            raise ValueError(
                "A dedicated 256-bit secret is required."
            )

        self.secret = secret
        self.account_bindings = dict(account_bindings)
        self.account_permissions = {
            key: frozenset(value)
            for key, value in account_permissions.items()
        }

        self.replay_store = replay_store
        self.nonces = {}
        self.lock = threading.Lock()

    def verify(self, request, expected_operation):

        def deny():
            raise RequestAuthenticationError(
                "Personal request authentication failed."
            )

        if not isinstance(request, dict):
            deny()

        required = {
            "subject",
            "operation",
            "timestamp",
            "nonce",
            "payload",
            "signature",
        }

        if set(request) != required:
            deny()

        subject = request["subject"]
        operation = request["operation"]
        timestamp = request["timestamp"]
        nonce = request["nonce"]
        payload = request["payload"]
        signature = request["signature"]

        if not isinstance(subject, str):
            deny()

        if not 1 <= len(subject) <= 128:
            deny()

        if not isinstance(operation, str):
            deny()

        if operation != expected_operation:
            deny()

        if operation not in self.OPERATIONS:
            deny()

        if type(timestamp) is not int:
            deny()

        if not isinstance(nonce, str):
            deny()

        if not re.fullmatch(r"[a-f0-9]{48}", nonce):
            deny()

        if not isinstance(signature, str):
            deny()

        if not re.fullmatch(r"[a-f0-9]{64}", signature):
            deny()

        if not isinstance(payload, dict):
            deny()

        now = int(time.time())

        if abs(now - timestamp) > 30:
            deny()

        try:
            message = canonical_request(
                subject,
                operation,
                timestamp,
                nonce,
                payload,
            )
        except (ValueError, TypeError, UnicodeError):
            deny()

        if len(message) > 16384:
            deny()

        expected = hmac.new(
            self.secret,
            message,
            hashlib.sha256,
        ).hexdigest()

        if not hmac.compare_digest(signature, expected):
            deny()

        principal = resolve_principal(
            verified_subject=subject,
            account_bindings=self.account_bindings,
            granted_permissions=self.account_permissions.get(
                subject, frozenset()
            ),
        )

        permission = self.OPERATIONS[operation]

        if not principal.allows_personal(
            permission,
            principal.user_key,
        ):
            deny()

        with self.lock:
            now = int(time.time())

            if abs(now - timestamp) > 30:
                deny()

            if self.replay_store is not None:
                if not self.replay_store.claim(
                    nonce, timestamp + 30, now
                ):
                    deny()
                return principal

            self.nonces = {
                key: expiry
                for key, expiry in self.nonces.items()
                if expiry >= now
            }

            if nonce in self.nonces:
                deny()

            if len(self.nonces) >= 10000:
                deny()

            self.nonces[nonce] = timestamp + 30

        return principal
