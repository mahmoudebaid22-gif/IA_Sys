"""Lightweight in-memory sliding-window rate limiter for auth endpoints (zero external dependencies)."""

import os
import threading
import time
from collections import defaultdict, deque


class SlidingWindowRateLimiter:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._events: dict[str, deque[float]] = defaultdict(deque)

    def _limits(self) -> tuple[int, int]:
        max_req = int(os.environ.get("LOGIN_RATE_LIMIT_MAX", "20") or "20")
        window_sec = int(os.environ.get("LOGIN_RATE_LIMIT_WINDOW_SEC", "60") or "60")
        return max(1, max_req), max(1, window_sec)

    def check_and_record(self, key: str) -> tuple[bool, int]:
        """Return (allowed, retry_after_seconds)."""
        max_req, window_sec = self._limits()
        now = time.monotonic()
        cutoff = now - window_sec
        with self._lock:
            q = self._events[key]
            while q and q[0] <= cutoff:
                q.popleft()
            if len(q) >= max_req:
                retry_after = max(1, int(window_sec - (now - q[0])))
                return False, retry_after
            q.append(now)
            return True, 0

    def reset(self) -> None:
        with self._lock:
            self._events.clear()


login_rate_limiter = SlidingWindowRateLimiter()
