import threading
from datetime import datetime, timezone

import pytest

from app.limits import DailyCap, LRUCache, SlidingWindowLimiter, normalize_question


class FakeClock:
    def __init__(self, t: float = 0.0):
        self.t = t

    def __call__(self) -> float:
        return self.t


def utc(*args) -> float:
    return datetime(*args, tzinfo=timezone.utc).timestamp()


# Sliding window limiter


def test_per_minute_limit():
    clock = FakeClock(1000.0)
    limiter = SlidingWindowLimiter(per_minute=10, per_day=60, clock=clock)
    assert all(limiter.hit("a") for _ in range(10))
    assert limiter.hit("a") is False


def test_window_slides():
    clock = FakeClock(1000.0)
    limiter = SlidingWindowLimiter(per_minute=10, per_day=60, clock=clock)
    for _ in range(5):
        assert limiter.hit("a")
    clock.t += 30
    for _ in range(5):
        assert limiter.hit("a")
    assert not limiter.hit("a")
    clock.t += 30  # the first five are now exactly 60 s old and drop out
    for _ in range(5):
        assert limiter.hit("a")
    assert not limiter.hit("a")
    clock.t += 29.9
    assert not limiter.hit("a")
    clock.t += 0.1
    assert limiter.hit("a")


def test_denied_requests_do_not_count():
    clock = FakeClock(1000.0)
    limiter = SlidingWindowLimiter(per_minute=2, per_day=60, clock=clock)
    assert limiter.hit("a") and limiter.hit("a")
    for _ in range(20):
        clock.t += 1
        assert not limiter.hit("a")
    clock.t = 1060.0
    assert limiter.hit("a") and limiter.hit("a")


def test_daily_per_key_limit():
    clock = FakeClock(1000.0)
    limiter = SlidingWindowLimiter(per_minute=10, per_day=3, clock=clock)
    for _ in range(3):
        assert limiter.hit("a")
        clock.t += 3600
    assert not limiter.hit("a")
    clock.t = 1000.0 + 24 * 3600 - 1
    assert not limiter.hit("a")
    clock.t = 1000.0 + 24 * 3600
    assert limiter.hit("a")


def test_keys_are_independent():
    limiter = SlidingWindowLimiter(per_minute=1, per_day=10, clock=FakeClock(5.0))
    assert limiter.hit("a")
    assert not limiter.hit("a")
    assert limiter.hit("b")


def test_idle_keys_are_dropped():
    clock = FakeClock(1000.0)
    limiter = SlidingWindowLimiter(per_minute=5, per_day=5, clock=clock)
    limiter.hit("old")
    clock.t += 24 * 3600 + 120
    limiter.hit("new")
    assert set(limiter._hits) == {"new"}


def test_limiter_is_thread_safe():
    limiter = SlidingWindowLimiter(per_minute=500, per_day=1000, clock=FakeClock(1.0))
    allowed = []

    def worker():
        allowed.append(sum(limiter.hit("a") for _ in range(100)))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(allowed) == 500


# Daily cap


def test_daily_cap_counts_and_stops():
    cap = DailyCap(2, clock=FakeClock(utc(2026, 11, 20, 15)))
    assert cap.try_acquire() and cap.try_acquire()
    assert cap.try_acquire() is False
    assert cap.used == 2


def test_daily_cap_resets_at_new_york_midnight():
    # 2026-11-20 23:59:59 EST is 04:59:59 UTC the next day.
    clock = FakeClock(utc(2026, 11, 21, 4, 59, 59))
    cap = DailyCap(1, clock=clock)
    assert cap.try_acquire()
    assert not cap.try_acquire()
    clock.t = utc(2026, 11, 21, 5, 0, 1)  # 00:00:01 EST
    assert cap.used == 0
    assert cap.try_acquire()


def test_daily_cap_ignores_utc_midnight():
    clock = FakeClock(utc(2026, 11, 20, 23, 0))  # 18:00 EST
    cap = DailyCap(1, clock=clock)
    assert cap.try_acquire()
    clock.t = utc(2026, 11, 21, 1, 0)  # 20:00 EST, same New York day
    assert not cap.try_acquire()


@pytest.mark.parametrize(
    "times, expected",
    [
        # Spring forward on 2026-03-08: 23:30 EST, 00:30 EST, 03:30 EDT, 23:59 EDT, 00:00:01 EDT.
        (
            [
                utc(2026, 3, 8, 4, 30),
                utc(2026, 3, 8, 5, 30),
                utc(2026, 3, 8, 7, 30),
                utc(2026, 3, 9, 3, 59),
                utc(2026, 3, 9, 4, 0, 1),
            ],
            [True, True, False, False, True],
        ),
        # Fall back on 2026-11-01: 00:30 EDT, 01:30 EST, 23:59:59 EST, then 00:00:01 EST.
        (
            [
                utc(2026, 11, 1, 4, 30),
                utc(2026, 11, 1, 6, 30),
                utc(2026, 11, 2, 4, 59, 59),
                utc(2026, 11, 2, 5, 0, 1),
            ],
            [True, False, False, True],
        ),
    ],
    ids=["spring-forward", "fall-back"],
)
def test_daily_cap_across_dst(times, expected):
    clock = FakeClock()
    cap = DailyCap(1, clock=clock)
    got = []
    for t in times:
        clock.t = t
        got.append(cap.try_acquire())
    assert got == expected


def test_daily_cap_is_thread_safe():
    cap = DailyCap(1000, clock=FakeClock(utc(2026, 11, 20, 15)))
    acquired = []

    def worker():
        acquired.append(sum(cap.try_acquire() for _ in range(200)))

    threads = [threading.Thread(target=worker) for _ in range(10)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(acquired) == 1000
    assert cap.used == 1000


# Cache


def test_normalize_question():
    assert normalize_question("  How MANY\tpotholes\n are   there? ") == "how many potholes are there?"


def test_cache_uses_normalized_key():
    cache = LRUCache()
    cache.put("How many potholes?", {"n": 1})
    assert cache.get("  how   MANY potholes? ") == {"n": 1}
    assert cache.get("how many potholes") is None


def test_cache_default_size():
    assert LRUCache().max_entries == 1000


def test_lru_eviction():
    cache = LRUCache(max_entries=2)
    cache.put("a", 1)
    cache.put("b", 2)
    assert cache.get("a") == 1  # "b" is now least recently used
    cache.put("c", 3)
    assert cache.get("b") is None
    assert cache.get("a") == 1 and cache.get("c") == 3
    assert len(cache) == 2


def test_cache_put_overwrites_and_refreshes():
    cache = LRUCache(max_entries=2)
    cache.put("a", 1)
    cache.put("b", 2)
    cache.put("A", 10)
    cache.put("c", 3)
    assert cache.get("a") == 10
    assert cache.get("b") is None


def test_cache_returns_copies():
    cache = LRUCache()
    value = {"rows": [[1, 2]]}
    cache.put("q", value)
    value["rows"].append([3, 4])
    got = cache.get("q")
    assert got == {"rows": [[1, 2]]}
    got["rows"].clear()
    assert cache.get("q") == {"rows": [[1, 2]]}


def test_cache_ttl_with_fake_clock():
    clock = FakeClock(100.0)
    cache = LRUCache(ttl_s=60, clock=clock)
    cache.put("q", 1)
    clock.t = 159.9
    assert cache.get("q") == 1
    clock.t = 160.0
    assert cache.get("q") is None
    assert len(cache) == 0


def test_cache_never_expires_by_default():
    clock = FakeClock(0.0)
    cache = LRUCache(clock=clock)
    cache.put("q", 1)
    clock.t = 10**9
    assert cache.get("q") == 1
