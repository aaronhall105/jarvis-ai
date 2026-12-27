"""Bounded contextual retrieval tracking."""

import threading
import time


class ContextRetrievalRegistry:
    """Allow one contextual retrieval attempt per active turn."""

    def __init__(self, capacity=10000, ttl=3600):
        self._capacity = capacity
        self._ttl = ttl
        self._entries = {}
        self._lock = threading.Lock()

    def claim(self, request):
        key = (
            request["account"],
            request["conversation_id"],
            request["turn_id"],
            request["turn_start"],
        )

        now = time.monotonic()

        with self._lock:
            expired = [item for item, expiry in self._entries.items() if expiry <= now]

            for item in expired:
                del self._entries[item]

            if key in self._entries:
                return False

            if len(self._entries) >= self._capacity:
                return False

            self._entries[key] = now + self._ttl
            return True
