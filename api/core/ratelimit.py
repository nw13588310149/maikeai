"""进程内滑动窗口限流。单进程部署足够；多进程时每个进程各算各的，限额按进程数折算。"""
from __future__ import annotations

import threading
import time
from collections import defaultdict, deque

from .errors import TooMany


class RateLimiter:
    def __init__(self) -> None:
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, limit: int, window: float, message: str = "操作太频繁，请稍后再试") -> None:
        now = time.monotonic()
        with self._lock:
            q = self._hits[key]
            while q and q[0] <= now - window:
                q.popleft()
            if len(q) >= limit:
                retry = int(q[0] + window - now) + 1
                raise TooMany(f"{message}（{retry} 秒后可重试）", fields={"retry_after": str(retry)})
            q.append(now)
            if len(self._hits) > 50000:
                self._gc(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _gc(self, now: float) -> None:
        for k in [k for k, q in self._hits.items() if not q or q[-1] < now - 3600]:
            self._hits.pop(k, None)

    def clear(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = RateLimiter()
