import threading
import time
from collections import OrderedDict, deque
from collections.abc import Callable
from copy import deepcopy
from datetime import date, datetime
from typing import Any

import pytz

Clock = Callable[[], float]

MINUTE_S = 60.0
DAY_S = 24 * 60 * 60.0


class SlidingWindowLimiter:
    """Per-key request limits over a sliding minute and a sliding 24 hours.

    Only allowed requests are recorded, so a client that keeps hammering after
    hitting the limit gets back in once its earlier requests age out.
    """

    def __init__(self, per_minute: int, per_day: int, clock: Clock = time.monotonic):
        self.per_minute = per_minute
        self.per_day = per_day
        self._clock = clock
        self._lock = threading.Lock()
        self._hits: dict[str, deque[float]] = {}
        self._last_sweep = clock()

    def hit(self, key: str) -> bool:
        """Record a request for `key` and return True, or return False if it is over a limit."""
        with self._lock:
            now = self._clock()
            if now - self._last_sweep >= MINUTE_S:
                self._sweep(now)
            hits = self._hits.get(key)
            if hits is None:
                hits = self._hits[key] = deque()
            while hits and hits[0] <= now - DAY_S:
                hits.popleft()
            if len(hits) >= self.per_day:
                return False
            recent = 0
            for t in reversed(hits):
                if t <= now - MINUTE_S:
                    break
                recent += 1
            if recent >= self.per_minute:
                return False
            hits.append(now)
            return True

    def _sweep(self, now: float) -> None:
        """Drop keys with no requests in the last day, so memory follows active clients."""
        for key in [k for k, hits in self._hits.items() if not hits or hits[-1] <= now - DAY_S]:
            del self._hits[key]
        self._last_sweep = now


class DailyCap:
    """A global counter of LLM calls that resets at local midnight in `timezone`.

    The clock returns Unix time in seconds; the day is the calendar date in the
    given timezone, so DST changes don't move the reset.
    """

    def __init__(
        self, limit: int, clock: Clock = time.time, timezone: str = "America/New_York"
    ):
        self.limit = limit
        self._clock = clock
        self._tz = pytz.timezone(timezone)
        self._lock = threading.Lock()
        self._day: date | None = None
        self._count = 0

    def _today(self) -> date:
        return datetime.fromtimestamp(self._clock(), self._tz).date()

    def _roll(self) -> None:
        today = self._today()
        if today != self._day:
            self._day, self._count = today, 0

    def try_acquire(self) -> bool:
        """Count one call and return True, or return False if today's cap is reached."""
        with self._lock:
            self._roll()
            if self._count >= self.limit:
                return False
            self._count += 1
            return True

    @property
    def used(self) -> int:
        with self._lock:
            self._roll()
            return self._count


def normalize_question(question: str) -> str:
    return " ".join(question.split()).lower()


class LRUCache:
    """Least-recently-used cache of response bodies keyed by the normalized question.

    Entries never expire unless `ttl_s` is set. Values are copied on the way in and
    out, so callers can't change what is stored.
    """

    def __init__(
        self, max_entries: int = 1000, ttl_s: float | None = None, clock: Clock = time.monotonic
    ):
        self.max_entries = max_entries
        self.ttl_s = ttl_s
        self._clock = clock
        self._lock = threading.Lock()
        self._items: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, question: str) -> Any | None:
        key = normalize_question(question)
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            stored_at, value = item
            if self.ttl_s is not None and self._clock() - stored_at >= self.ttl_s:
                del self._items[key]
                return None
            self._items.move_to_end(key)
            return deepcopy(value)

    def put(self, question: str, value: Any) -> None:
        if self.max_entries <= 0:
            return
        key = normalize_question(question)
        with self._lock:
            self._items[key] = (self._clock(), deepcopy(value))
            self._items.move_to_end(key)
            while len(self._items) > self.max_entries:
                self._items.popitem(last=False)

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)
