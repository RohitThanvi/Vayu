"""Tests for services/cache_store.py (the shared result cache). Memory mode, a fake Redis with failure injection,
degraded-result policy, single-flight, stale-on-error, status reporting. The last section talks to a REAL Redis when
REDIS_TEST_URL is set (e.g. REDIS_TEST_URL=redis://127.0.0.1:6379/15) and is skipped otherwise."""
import datetime as dt
import os
import threading
import time

import pytest

import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from cache_fixtures import Clock, FakeRedis  # noqa: E402
from app.services.cache_store import CacheConfig, CacheStore, cached_compute, default_store, reset_default_store  # noqa: E402


def make(cfg=None, redis=None, clock=None, **cfg_kw):
    clock = clock or Clock()
    base = dict(redis_url="redis://fake:6379/0" if redis is not None else "", l1_ttl=300, redis_retry=30, degraded_ttl=300)
    base.update(cfg_kw)
    cfg = cfg or CacheConfig(**base)
    return CacheStore(cfg, redis_factory=(lambda c: redis) if redis is not None else None, clock=clock), clock


class Counter:
    def __init__(self, value=None):
        self.n, self.value = 0, value if value is not None else {"x": 1, "rows": [1, 2, 3]}

    def __call__(self):
        self.n += 1
        return self.value


# ------------------------------------------------------------------------------------------------ memory mode
def test_second_call_is_a_hit_and_compute_runs_once():
    s, _ = make()
    c = Counter()
    assert s.compute("t", {"a": 1}, c, 60) == c.value
    assert s.compute("t", {"a": 1}, c, 60) == c.value
    assert c.n == 1
    assert s.status()["tools"]["t"]["l1_hit"] == 1


def test_every_hit_is_a_fresh_copy_so_callers_cannot_corrupt_the_cache():
    s, _ = make()
    c = Counter({"x": [1, 2], "inner": {"k": "v"}})
    s.compute("t", {}, c, 60)
    first = s.compute("t", {}, c, 60)
    first["x"].append(99)
    first["inner"]["k"] = "changed"
    again = s.compute("t", {}, c, 60)
    assert again == {"x": [1, 2], "inner": {"k": "v"}} and c.n == 1


def test_key_ignores_param_order_but_not_values_and_includes_namespace_and_version():
    a, _ = make()
    assert a.key("t", {"a": 1, "b": 2}) == a.key("t", {"b": 2, "a": 1})
    assert a.key("t", {"a": 1}) != a.key("t", {"a": 2}) and a.key("t", {"a": 1}) != a.key("u", {"a": 1})
    b, _ = make(namespace="staging")
    v2, _ = make(version="2")
    assert b.key("t", {}) != a.key("t", {}) and v2.key("t", {}) != a.key("t", {})
    d, _ = make(bind_to_deploy=True, deploy_id="abc123")
    assert "abc123" in d.key("t", {}) and "abc123" not in make(bind_to_deploy=False, deploy_id="abc123")[0].key("t", {})


def test_exceptions_are_never_cached():
    s, _ = make()
    calls = []

    def boom():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("GEE timeout")
        return {"ok": True}

    with pytest.raises(RuntimeError):
        s.compute("t", {}, boom, 60)
    assert s.compute("t", {}, boom, 60) == {"ok": True} and len(calls) == 2


def test_entry_expires_after_its_ttl():
    s, clock = make()
    c = Counter()
    s.compute("t", {}, c, 100)
    clock.advance(99)
    s.compute("t", {}, c, 100)
    assert c.n == 1
    clock.advance(2)
    s.compute("t", {}, c, 100)
    assert c.n == 2


def test_memory_only_mode_keeps_the_full_ttl_not_the_short_l1_ttl():
    s, clock = make(l1_ttl=300)          # no Redis configured: memory IS the cache
    c = Counter()
    s.compute("t", {}, c, 7 * 86400)
    clock.advance(3 * 86400)
    s.compute("t", {}, c, 7 * 86400)
    assert c.n == 1


def test_disabled_cache_always_computes_and_stores_nothing():
    s, _ = make(enabled=False)
    c = Counter()
    s.compute("t", {}, c, 60)
    s.compute("t", {}, c, 60)
    assert c.n == 2 and s.status()["backend"] == "disabled" and s.status()["l1"]["entries"] == 0


# ------------------------------------------------------------------------------------------------ degraded results
def test_degraded_results_are_reused_only_briefly_but_complete_results_for_the_full_ttl():
    s, clock = make(degraded_ttl=300)
    partial, full = Counter({"errors": {"ndvi": "timeout"}}), Counter({"errors": {}})
    is_bad = lambda r: bool(r.get("errors"))
    s.compute("risk", {"k": "partial"}, partial, 30 * 86400, degraded=is_bad)
    s.compute("risk", {"k": "full"}, full, 30 * 86400, degraded=is_bad)
    clock.advance(200)
    s.compute("risk", {"k": "partial"}, partial, 30 * 86400, degraded=is_bad)
    assert partial.n == 1, "still reused inside the short window (protects Earth Engine from hammering)"
    clock.advance(200)                      # 400 s: past the 300 s degraded window
    s.compute("risk", {"k": "partial"}, partial, 30 * 86400, degraded=is_bad)
    s.compute("risk", {"k": "full"}, full, 30 * 86400, degraded=is_bad)
    assert partial.n == 2, "the degraded result was recomputed"
    assert full.n == 1, "the complete result is still cached"
    assert s.status()["tools"]["risk"]["degraded_store"] == 2


def test_degraded_ttl_never_exceeds_the_normal_ttl_and_a_raising_predicate_counts_as_degraded():
    s, clock = make(degraded_ttl=300)
    c = Counter()
    s.compute("t", {"a": 1}, c, 60, degraded=lambda r: True)         # ttl 60 < degraded 300 -> 60
    clock.advance(61)
    s.compute("t", {"a": 1}, c, 60, degraded=lambda r: True)
    assert c.n == 2
    d = Counter()
    s.compute("t", {"a": 2}, d, 30 * 86400, degraded=lambda r: 1 / 0)
    clock.advance(301)
    s.compute("t", {"a": 2}, d, 30 * 86400, degraded=lambda r: 1 / 0)
    assert d.n == 2


# ------------------------------------------------------------------------------------------------ values that cannot be cached
def test_values_that_cannot_be_restored_faithfully_are_returned_but_not_cached():
    s, _ = make()
    c = Counter({"obj": object()})
    assert s.compute("t", {}, c, 60) is c.value
    s.compute("t", {}, c, 60)
    assert c.n == 2 and s.status()["tools"]["t"]["uncacheable"] == 2


def test_dates_decimals_sets_and_numpy_like_values_are_stored_as_exact_json():
    class NpScalar:
        def item(self):
            return 4.5

    class NpArray:
        def tolist(self):
            return [1, 2]

    s, _ = make()
    c = Counter({"d": dt.date(2026, 11, 30), "n": NpScalar(), "a": NpArray(), "s": {3, 1, 2}})
    s.compute("t", {}, c, 60)
    assert s.compute("t", {}, c, 60) == {"d": "2026-11-30", "n": 4.5, "a": [1, 2], "s": [1, 2, 3]} and c.n == 1


def test_oversized_results_are_not_cached():
    s, _ = make(max_entry_bytes=500, compress_over=10**9)
    c = Counter({"blob": "x" * 2000})
    s.compute("t", {}, c, 60)
    s.compute("t", {}, c, 60)
    assert c.n == 2 and s.status()["tools"]["t"]["too_large"] == 2


# ------------------------------------------------------------------------------------------------ memory bounds
def test_memory_tier_is_bounded_by_size_and_evicts_least_recently_used():
    s, _ = make(l1_max_bytes=3000, compress_over=10**9)
    for i in range(10):
        s.compute("t", {"i": i}, lambda i=i: {"v": "y" * 400, "i": i}, 3600)
    st = s.status()["l1"]
    assert st["bytes"] <= 3000 and st["entries"] < 10 and st["evictions"] > 0
    c = Counter({"v": "y" * 400})
    s.compute("t", {"i": 9}, c, 3600)                 # newest survives
    assert c.n == 0
    s.compute("t", {"i": 0}, c, 3600)                 # oldest was evicted
    assert c.n == 1


def test_recently_read_entries_survive_eviction():
    s, _ = make(l1_max_entries=3, compress_over=10**9)
    for i in range(3):
        s.compute("t", {"i": i}, lambda i=i: {"i": i}, 3600)
    s.compute("t", {"i": 0}, Counter(), 3600)         # touch 0
    s.compute("t", {"i": 3}, lambda: {"i": 3}, 3600)  # evicts 1 (least recently used), not 0
    c0, c1 = Counter(), Counter()
    s.compute("t", {"i": 0}, c0, 3600)
    s.compute("t", {"i": 1}, c1, 3600)
    assert c0.n == 0 and c1.n == 1


# ------------------------------------------------------------------------------------------------ Redis tier (fake)
def test_a_restarted_process_is_served_from_redis_without_computing():
    r = FakeRedis()
    first, clock = make(redis=r)
    c = Counter()
    first.compute("agri", {"aoi": 1}, c, 7 * 86400)
    assert c.n == 1 and len(r.data) == 1
    key = next(iter(r.data))
    assert r.ex[key] == 7 * 86400, "Redis expiry equals the ttl"
    second, _ = make(redis=r, clock=clock)            # a brand-new process: empty memory tier, same Redis
    c2 = Counter({"x": "should not run"})
    assert second.compute("agri", {"aoi": 1}, c2, 7 * 86400) == c.value and c2.n == 0
    assert second.status()["tools"]["agri"]["redis_hit"] == 1


def test_with_redis_working_memory_keeps_entries_only_for_the_short_l1_ttl():
    r = FakeRedis()
    s, clock = make(redis=r, l1_ttl=300)
    c = Counter()
    s.compute("t", {}, c, 86400)
    clock.advance(301)                                # L1 expired -> served from Redis, then promoted
    s.compute("t", {}, c, 86400)
    assert c.n == 1 and s.status()["tools"]["t"]["redis_hit"] == 1


def test_large_values_are_compressed_in_redis_small_ones_are_not_and_both_round_trip():
    r = FakeRedis()
    s, clock = make(redis=r, compress_over=1024)
    big = {"series": [{"d": i, "v": 0.123456} for i in range(400)]}
    s.compute("big", {}, Counter(big), 86400)
    s.compute("small", {}, Counter({"a": 1}), 86400)
    big_key = [k for k in r.data if ":big:" in k][0]
    small_key = [k for k in r.data if ":small:" in k][0]
    assert r.data[big_key].startswith("z:") and r.data[small_key].startswith("j:")
    assert len(r.data[big_key]) < len(__import__("json").dumps(big)) / 2
    fresh, _ = make(redis=r, clock=clock)
    assert fresh.compute("big", {}, Counter({"no": 1}), 86400) == big


def test_stale_window_lets_a_caller_fall_back_to_the_last_good_value():
    r = FakeRedis()
    s, clock = make(redis=r)
    key = s.key("mandi", {"c": "wheat"})
    s.set(key, {"price": 2400}, ttl=100, stale_ttl=1000)
    assert r.ex[key] == 1100
    clock.advance(500)
    assert s.get(key) is None
    hit = s.get(key, allow_stale=True)
    assert hit.state == "stale" and hit.value == {"price": 2400} and 499 < hit.age_s < 501
    clock.advance(700)                                # 1200 s: beyond fresh + stale
    assert s.get(key, allow_stale=True) is None


def test_corrupt_redis_entries_are_deleted_and_recomputed():
    r = FakeRedis()
    s, _ = make(redis=r)
    key = s.key("t", {})
    r.data[key] = "garbage-not-a-cache-entry"
    c = Counter()
    assert s.compute("t", {}, c, 60) == c.value and c.n == 1
    assert s.status()["tools"]["t"]["corrupt"] == 1
    assert r.data[key].startswith("j:"), "overwritten with a good entry"


# ------------------------------------------------------------------------------------------------ Redis failures
def test_unreachable_redis_never_breaks_a_request_and_is_retried_after_the_retry_window_only():
    attempts = []

    def factory(cfg):
        attempts.append(1)
        raise ConnectionError("Error 111 connecting to redis://:secret@red-abc:6379/0. Connection refused.")

    clock = Clock()
    s = CacheStore(CacheConfig(redis_url="redis://:secret@red-abc:6379/0", redis_retry=30), redis_factory=factory, clock=clock)
    c = Counter()
    for _ in range(5):
        s.compute("t", {}, c, 60)
    assert c.n == 1, "memory tier still works"
    assert len(attempts) == 1, "no reconnect storm inside the retry window"
    st = s.status()
    assert st["backend"].startswith("memory (Redis configured but unreachable)") and st["redis"]["connected"] is False
    assert "secret" not in repr(st) and "red-abc" not in st["redis"]["last_error"].replace("<redis-url>", ""), "the URL and password never reach the status"
    clock.advance(31)
    s.compute("t", {"other": 1}, c, 60)
    assert len(attempts) == 2, "retried after the window"


def test_redis_that_comes_back_is_used_again():
    r = FakeRedis()
    state = {"up": False}

    def factory(cfg):
        if not state["up"]:
            raise ConnectionError("down")
        return r

    clock = Clock()
    s = CacheStore(CacheConfig(redis_url="redis://x", redis_retry=30), redis_factory=factory, clock=clock)
    s.compute("t", {"a": 1}, Counter(), 3600)
    assert not r.data
    state["up"] = True
    clock.advance(31)
    s.compute("t", {"a": 2}, Counter(), 3600)
    assert len(r.data) == 1 and s.status()["backend"] == "redis"


def test_redis_failing_mid_flight_falls_back_to_memory_without_raising_and_keeps_entries_for_their_full_life():
    r = FakeRedis()
    s, clock = make(redis=r, l1_ttl=300)
    s.compute("t", {"a": 1}, Counter(), 86400)
    r.fail = ConnectionError("connection reset")
    c = Counter()
    assert s.compute("t", {"a": 2}, c, 86400) == c.value             # read fails, compute runs, write fails: no exception
    assert s.status()["redis"]["connected"] is False and s.status()["redis"]["errors"] >= 1
    clock.advance(3600)                                              # beyond l1_ttl, Redis still down
    s.compute("t", {"a": 2}, c, 86400)
    assert c.n == 1, "while Redis is down, memory holds the entry for its whole life"


def test_slow_redis_calls_are_bounded_by_the_client_timeout_setting():
    seen = {}

    def factory(cfg):
        seen["timeout"] = cfg.redis_timeout
        return FakeRedis()

    CacheStore(CacheConfig(redis_url="redis://x", redis_timeout=2.0), redis_factory=factory).redis()
    assert seen["timeout"] == 2.0
    import inspect
    src = inspect.getsource(CacheStore._default_factory)
    assert "socket_connect_timeout" in src and "socket_timeout" in src


# ------------------------------------------------------------------------------------------------ single flight
def test_identical_concurrent_requests_compute_once():
    s, _ = make()
    started, release, count = threading.Event(), threading.Event(), []

    def slow():
        count.append(1)
        started.set()
        release.wait(5)
        return {"v": 1}

    results = []
    threads = [threading.Thread(target=lambda: results.append(s.compute("t", {"k": 1}, slow, 60))) for _ in range(6)]
    threads[0].start()
    started.wait(5)
    for t in threads[1:]:
        t.start()
    time.sleep(0.15)
    release.set()
    for t in threads:
        t.join(5)
    assert len(count) == 1 and results == [{"v": 1}] * 6
    assert s.status()["tools"]["t"]["waited"] == 5


def test_different_keys_do_not_block_each_other_and_a_failed_first_caller_lets_the_next_retry():
    s, _ = make()
    gate = threading.Event()
    done = []

    def blocked():
        gate.wait(5)
        return 1

    t = threading.Thread(target=lambda: s.compute("t", {"k": "slow"}, blocked, 60))
    t.start()
    time.sleep(0.05)
    t0 = time.time()
    assert s.compute("t", {"k": "other"}, lambda: 2, 60) == 2 and time.time() - t0 < 1
    gate.set()
    t.join(5)
    calls = []

    def flaky():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("first fails")
        return "ok"

    with pytest.raises(RuntimeError):
        s.compute("t", {"k": "flaky"}, flaky, 60)
    assert s.compute("t", {"k": "flaky"}, flaky, 60) == "ok"


def test_a_waiter_that_times_out_computes_for_itself_instead_of_hanging():
    s, _ = make(singleflight_wait=0)
    started, release = threading.Event(), threading.Event()

    def slow():
        started.set()
        release.wait(5)
        return "slow"

    t = threading.Thread(target=lambda: s.compute("t", {}, slow, 60))
    t.start()
    started.wait(5)
    assert s.compute("t", {}, lambda: "mine", 60) == "mine"
    release.set()
    t.join(5)
    assert s.status()["tools"]["t"]["singleflight_timeout"] == 1


# ------------------------------------------------------------------------------------------------ status, selftest, clear
def test_status_reports_hit_rate_totals_and_per_tool_counters():
    s, _ = make()
    c = Counter()
    s.compute("a", {}, c, 60)
    s.compute("a", {}, c, 60)
    s.compute("a", {}, c, 60)
    st = s.status()
    assert st["backend"] == "memory" and st["enabled"] and st["redis"]["configured"] is False
    assert st["tools"]["a"]["miss"] == 1 and st["tools"]["a"]["l1_hit"] == 2 and st["hit_rate"] == round(2 / 3, 3)
    assert st["totals"]["store"] == 1


def test_selftest_without_redis_says_so_and_with_redis_reports_latency_server_info_and_warns_on_noeviction():
    assert make()[0].selftest()["ok"] is None
    r = FakeRedis()
    s, _ = make(redis=r)
    out = s.selftest()
    assert out["ok"] is True and out["round_trip_ms"] >= 0 and out["server"]["maxmemory_policy"] == "allkeys-lru" and "warning" not in out
    r.info = lambda: {"maxmemory_policy": "noeviction"}
    assert "allkeys-lru" in s.selftest()["warning"]
    r.fail = ConnectionError("nope")
    s2, _ = make(redis=r)
    assert s2.selftest()["ok"] is False


def test_selftest_forces_a_reconnect_attempt_even_inside_the_retry_window():
    state = {"up": False}
    r = FakeRedis()

    def factory(cfg):
        if not state["up"]:
            raise ConnectionError("down")
        return r

    s = CacheStore(CacheConfig(redis_url="redis://x", redis_retry=3600), redis_factory=factory, clock=Clock())
    assert s.selftest()["ok"] is False
    state["up"] = True
    assert s.selftest()["ok"] is True


def test_clear_removes_only_this_namespaces_cache_keys():
    r = FakeRedis()
    r.data["otherapp:thing"] = "keep"
    s, _ = make(redis=r)
    s.compute("t", {"a": 1}, Counter(), 60)
    s.compute("t", {"a": 2}, Counter(), 60)
    assert s.clear() >= 2
    assert list(r.data) == ["otherapp:thing"] and s.status()["l1"]["entries"] == 0


# ------------------------------------------------------------------------------------------------ module-level API / settings
def test_module_level_cached_compute_uses_settings_and_reset_gives_a_fresh_store(monkeypatch):
    from app.core.config import settings
    monkeypatch.setattr(settings, "REDIS_URL", "")
    monkeypatch.setattr(settings, "CACHE_NAMESPACE", "unit-test-ns")
    reset_default_store()
    c = Counter()
    cached_compute("t", {"a": 1}, c, 60)
    cached_compute("t", {"a": 1}, c, 60)
    assert c.n == 1 and "unit-test-ns:c:" in default_store().key("t", {})
    reset_default_store()
    cached_compute("t", {"a": 1}, c, 60)
    assert c.n == 2, "a reset store starts empty"
    reset_default_store()


def test_gee_cache_facade_keeps_the_names_other_modules_import():
    from app.services import gee_cache
    assert callable(gee_cache.cached_compute) and callable(gee_cache._get_redis) and gee_cache.DEFAULT_TTL_SECONDS == 30 * 86400


def test_intel_feed_persistence_still_saves_and_loads_through_the_shared_redis_client(monkeypatch):
    import app.services.cache_store as cs
    from app.services.intel import feed_persistence as fp
    r = FakeRedis()
    monkeypatch.setattr(cs, "_default", CacheStore(CacheConfig(redis_url="redis://x"), redis_factory=lambda c: r))
    events = [{"id": 1, "title": "x"}, {"id": 2}]
    assert fp.save(events) is True and fp.load() == events
    monkeypatch.setattr(cs, "_default", CacheStore(CacheConfig(redis_url="")))          # no Redis configured: a harmless no-op
    assert fp.save(events) is False and fp.load() is None


# ------------------------------------------------------------------------------------------------ REAL Redis (optional)
REAL = os.environ.get("REDIS_TEST_URL", "")
real = pytest.mark.skipif(not REAL, reason="set REDIS_TEST_URL=redis://127.0.0.1:6379/15 to run the real-Redis tests")


@real
def test_real_redis_round_trip_ttl_restart_and_status():
    import redis as redis_lib
    cfg = CacheConfig(redis_url=REAL, namespace="vayu-test-%d" % os.getpid(), l1_ttl=300)
    s = CacheStore(cfg)
    try:
        s.clear()
        c = Counter({"x": [1, 2, 3], "when": "2026-11-30"})
        assert s.compute("agri", {"aoi": "A"}, c, 120, stale_ttl=60) == c.value
        key = s.key("agri", {"aoi": "A"})
        raw = redis_lib.from_url(REAL, decode_responses=True)
        assert 170 <= raw.ttl(key) <= 180, "Redis itself expires the key after ttl + stale_ttl"
        restarted = CacheStore(cfg)                    # a new process: empty memory, same Redis
        c2 = Counter({"x": "no"})
        assert restarted.compute("agri", {"aoi": "A"}, c2, 120) == c.value and c2.n == 0
        st = restarted.status(check=True)
        assert st["backend"] == "redis" and st["selftest"]["ok"] is True and "maxmemory_policy" in st["selftest"]["server"]
    finally:
        s.clear()


@real
def test_real_redis_unreachable_port_falls_back_quickly_without_raising():
    s = CacheStore(CacheConfig(redis_url="redis://127.0.0.1:1/0", redis_timeout=0.5))
    c = Counter()
    t0 = time.time()
    s.compute("t", {}, c, 60)
    s.compute("t", {}, c, 60)
    assert c.n == 1 and time.time() - t0 < 3 and s.status()["backend"].startswith("memory (Redis configured but unreachable)")


# ------------------------------------------------------------------------------------------------ /health/cache
def test_status_live_check_is_throttled_but_direct_selftest_is_not():
    r = FakeRedis()
    s, clock = make(redis=r)
    first = s.status(check=True)["selftest"]
    calls = r.calls
    again = s.status(check=True)["selftest"]
    assert r.calls == calls, "second public check inside the interval did not touch Redis"
    assert again["ok"] is True and again["checked_seconds_ago"] == 0
    clock.advance(11)
    s.status(check=True)
    assert r.calls > calls, "after the interval it checks again"
    s.selftest()
    s.selftest()                                       # operators calling selftest() directly are never throttled
    assert first["ok"] is True


def test_health_cache_endpoint_returns_status_never_the_url_and_runs_the_live_check_on_request(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import app.services.cache_store as cs
    from app.api import cache_endpoints
    r = FakeRedis()
    monkeypatch.setattr(cs, "_default", CacheStore(CacheConfig(redis_url="redis://:topsecret@red-123:6379"), redis_factory=lambda c: r))
    app = FastAPI()
    app.include_router(cache_endpoints.router)
    client = TestClient(app)
    cs.cached_compute("agri_baseline", {"a": 1}, lambda: {"v": 1}, 60)
    body = client.get("/health/cache").json()
    assert body["backend"] == "redis" and body["redis"]["connected"] is True and body["tools"]["agri_baseline"]["store"] == 1 and "selftest" not in body
    live = client.get("/health/cache", params={"check": "true"}).json()
    assert live["selftest"]["ok"] is True and "round_trip_ms" in live["selftest"]
    assert "topsecret" not in client.get("/health/cache", params={"check": "true"}).text
    cs._default.status()                              # still works afterwards


def test_status_connects_lazily_so_it_reports_redis_even_before_any_cached_request():
    s, _ = make(redis=FakeRedis())
    st = s.status()
    assert st["backend"] == "redis" and st["redis"]["connected"] is True and st["totals"] == {}
