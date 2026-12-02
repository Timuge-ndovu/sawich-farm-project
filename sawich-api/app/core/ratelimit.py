"""In-memory sliding-window limiter and login lockout.

Limits are keyed by account identifier first, with a much looser per-IP cap, because many
Kenyan mobile users share carrier-grade NAT addresses (NFR-SEC-07). For several API
instances replace the dicts with Redis; the interface can stay the same.
"""
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException


class SlidingWindow:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, key: str, limit: int, window_s: int) -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and now - q[0] > window_s:
                q.popleft()
            if len(q) >= limit:
                retry = int(window_s - (now - q[0])) + 1
                raise HTTPException(429, "Too many attempts. Please try again later.", headers={"Retry-After": str(retry)})
            q.append(now)

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


class Lockout:
    def __init__(self, max_failures: int = 5, lock_seconds: int = 900) -> None:
        self.max_failures = max_failures
        self.lock_seconds = lock_seconds
        self._fails: dict[str, int] = defaultdict(int)
        self._locked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def is_locked(self, key: str) -> bool:
        with self._lock:
            until = self._locked_until.get(key)
            if until and until > time.monotonic():
                return True
            if until:
                self._locked_until.pop(key, None)
                self._fails.pop(key, None)
            return False

    def failure(self, key: str) -> None:
        with self._lock:
            self._fails[key] += 1
            if self._fails[key] >= self.max_failures:
                self._locked_until[key] = time.monotonic() + self.lock_seconds

    def success(self, key: str) -> None:
        with self._lock:
            self._fails.pop(key, None)
            self._locked_until.pop(key, None)

    def reset(self) -> None:
        with self._lock:
            self._fails.clear()
            self._locked_until.clear()


limiter = SlidingWindow()
lockout = Lockout()
