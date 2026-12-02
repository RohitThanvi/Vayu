"""Shared result cache for the whole backend (agriculture domain, Spectra, intel feeds).

Two tiers with ONE set of rules:

  L1  per-process memory   fast, bounded (LRU + size cap), lost on every restart / free-tier spin-down
  L2  Redis (optional)     shared and survives restarts; used only when REDIS_URL is set and reachable

What this module guarantees (each point has a test):

  * A cache is only ever an optimisation. Any Redis failure (down, slow, wrong URL, full) is swallowed and the
    request just computes; Redis is retried after CACHE_REDIS_RETRY_SECONDS instead of being given up on forever,
    and every Redis call has a short timeout so a sick Redis cannot slow a request.
  * Memory-only mode behaves like Redis mode. Values are stored as JSON text in BOTH tiers, so a hit hands back a
    fresh object every time (no caller can corrupt the cache by editing a returned dict) and a value that cannot be
    restored faithfully (an unknown type) is not cached at all rather than silently turned into a string.
  * Exceptions are never cached. A result the caller marks as DEGRADED (a partial result, e.g. one failed
    Earth Engine sub-job) is cached only for CACHE_DEGRADED_TTL_SECONDS, so a transient failure cannot be frozen
    for the full TTL (30 days for some agriculture results).
  * Identical concurrent requests are single-flighted: the first computes, the others wait and read its result.
  * An entry can outlive its freshness by `stale_ttl` seconds so a caller can fall back to the last good value when
    a live source fails (mandi prices).
  * Keys carry a namespace and a version (CACHE_VERSION, optionally the deploy commit), so a rule change can
    invalidate everything at once.

Not shared across processes: the L1 tier and the single-flight locks. Cross-instance duplicate computes are
possible if the service is scaled to several instances; correctness is unaffected.
"""
from __future__ import annotations

import base64
import datetime as _dt
import decimal
import hashlib
import json
import logging
import os
import threading
import time
import uuid
import zlib
from collections import OrderedDict, defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Dict, Optional

from ..core.config import settings

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 30 * 24 * 60 * 60
SELFTEST_MIN_INTERVAL = 10.0          # seconds between live Redis checks triggered through status(check=True)


# --------------------------------------------------------------------------------------------- configuration
@dataclass
class CacheConfig:
    enabled: bool = True
    redis_url: str = ""
    namespace: str = "vayu"
    version: str = "1"
    deploy_id: str = ""               # only used when bind_to_deploy is true
    bind_to_deploy: bool = False
    l1_max_bytes: int = 32 * 1024 * 1024
    l1_max_entries: int = 4000
    l1_ttl: int = 300
    redis_timeout: float = 2.0
    redis_retry: int = 30
    degraded_ttl: int = 300
    compress_over: int = 1024
    max_entry_bytes: int = 1024 * 1024
    singleflight_wait: int = 180

    @classmethod
    def from_settings(cls) -> "CacheConfig":
        s = settings
        return cls(
            enabled=bool(s.CACHE_ENABLED), redis_url=(s.REDIS_URL or "").strip(), namespace=s.CACHE_NAMESPACE or "vayu",
            version=str(s.CACHE_VERSION), bind_to_deploy=bool(s.CACHE_BIND_TO_DEPLOY), deploy_id=os.environ.get("RENDER_GIT_COMMIT", "")[:12],
            l1_max_bytes=max(int(s.CACHE_L1_MAX_MB), 1) * 1024 * 1024, l1_ttl=int(s.CACHE_L1_TTL_SECONDS),
            redis_timeout=float(s.CACHE_REDIS_TIMEOUT_SECONDS), redis_retry=int(s.CACHE_REDIS_RETRY_SECONDS),
            degraded_ttl=int(s.CACHE_DEGRADED_TTL_SECONDS), compress_over=int(s.CACHE_COMPRESS_OVER_BYTES),
            max_entry_bytes=int(s.CACHE_MAX_ENTRY_KB) * 1024, singleflight_wait=int(s.CACHE_SINGLEFLIGHT_WAIT_SECONDS),
        )


@dataclass
class Hit:
    value: Any
    state: str          # "fresh" | "stale"
    age_s: float
    source: str         # "l1" | "redis"


# --------------------------------------------------------------------------------------------- encoding
def _json_default(o: Any) -> Any:
    """Faithful conversions only. Anything else raises, and the value is then not cached (never silently stringified)."""
    if isinstance(o, (_dt.datetime, _dt.date)):
        return o.isoformat()
    if isinstance(o, decimal.Decimal):
        return float(o)
    if isinstance(o, (set, frozenset)):
        return sorted(o, key=repr)
    if hasattr(o, "tolist") and callable(o.tolist):       # numpy arrays and scalars
        return o.tolist()
    if hasattr(o, "item") and callable(o.item):
        return o.item()
    raise TypeError(f"not cacheable: {type(o).__name__}")


def _pack(env: dict, compress_over: int) -> str:
    raw = json.dumps(env, default=_json_default, separators=(",", ":"))
    if len(raw) > compress_over:
        return "z:" + base64.b64encode(zlib.compress(raw.encode("utf-8"), 6)).decode("ascii")
    return "j:" + raw


def _unpack(packed: Any) -> Optional[dict]:
    try:
        kind, body = packed[:2], packed[2:]
        if kind == "j:":
            raw = body
        elif kind == "z:":
            raw = zlib.decompress(base64.b64decode(body)).decode("utf-8")
        else:
            return None
        env = json.loads(raw)
        return env if isinstance(env, dict) and "v" in env and "t" in env and "f" in env else None
    except Exception:
        return None


def _tool_of(key: str) -> str:
    parts = key.rsplit(":", 2)
    return parts[-2] if len(parts) >= 2 else "?"


# --------------------------------------------------------------------------------------------- the store
class CacheStore:
    def __init__(self, config: Optional[CacheConfig] = None, *, redis_factory: Optional[Callable[[CacheConfig], Any]] = None,
                 clock: Callable[[], float] = time.time):
        self._config = config
        self._factory = redis_factory
        self._clock = clock
        self._lock = threading.RLock()
        self._l1: "OrderedDict[str, tuple]" = OrderedDict()      # key -> (packed, expires_at)
        self._l1_bytes = 0
        self._client: Any = None
        self._retry_at = 0.0
        self._last_error: Optional[str] = None
        self._connect_lock = threading.Lock()
        self._flights: Dict[str, list] = {}
        self._stats: Dict[str, Dict[str, int]] = defaultdict(lambda: defaultdict(int))
        self._last_selftest: Optional[tuple] = None

    # ---- helpers
    def _cfg(self) -> CacheConfig:
        return self._config or CacheConfig.from_settings()

    def _stat(self, key_or_tool: str, name: str, n: int = 1) -> None:
        tool = _tool_of(key_or_tool) if ":" in key_or_tool else key_or_tool
        with self._lock:
            self._stats[tool][name] += n

    def _clean_error(self, e: Exception) -> str:
        msg = f"{type(e).__name__}: {e}"
        url = self._cfg().redis_url
        if url:
            msg = msg.replace(url, "<redis-url>")
        return msg[:240]

    def key(self, tool: str, params: Any) -> str:
        cfg = self._cfg()
        raw = json.dumps({"tool": tool, "params": params}, sort_keys=True, default=str)
        digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]
        parts = [cfg.namespace, "c", f"v{cfg.version}"]
        if cfg.bind_to_deploy and cfg.deploy_id:
            parts.append(cfg.deploy_id)
        return ":".join(parts + [tool, digest])

    # ---- Redis connection (lazy, retried, never raises)
    @staticmethod
    def _default_factory(cfg: CacheConfig):
        import redis
        return redis.from_url(cfg.redis_url, socket_connect_timeout=cfg.redis_timeout, socket_timeout=cfg.redis_timeout,
                              health_check_interval=30, decode_responses=True)

    def redis(self):
        """The connected Redis client, or None (not configured, unreachable, or inside the retry window)."""
        cfg = self._cfg()
        if not cfg.enabled or not cfg.redis_url:
            return None
        client = self._client
        if client is not None:
            return client
        if self._clock() < self._retry_at:
            return None
        if not self._connect_lock.acquire(blocking=False):      # another thread is connecting; do not queue behind it
            return None
        try:
            if self._client is not None:
                return self._client
            try:
                client = (self._factory or self._default_factory)(cfg)
                client.ping()
            except Exception as e:
                self._fail(e, "connect")
                return None
            self._client, self._last_error = client, None
            logger.info("cache: connected to Redis (namespace=%s, version=%s)", cfg.namespace, cfg.version)
            return client
        finally:
            self._connect_lock.release()

    def _fail(self, e: Exception, what: str) -> None:
        cfg = self._cfg()
        self._client = None
        self._retry_at = self._clock() + cfg.redis_retry
        self._last_error = self._clean_error(e)
        self._stat("_redis", "errors")
        logger.warning("cache: Redis %s failed (%s); memory-only for the next %ss", what, self._last_error, cfg.redis_retry)

    # ---- L1 (process memory)
    def _l1_get(self, key: str, now: float) -> Optional[str]:
        with self._lock:
            item = self._l1.get(key)
            if item is None:
                return None
            packed, exp = item
            if exp <= now:
                self._l1_bytes -= len(packed)
                del self._l1[key]
                return None
            self._l1.move_to_end(key)
            return packed

    def _l1_put(self, key: str, packed: str, expires_at: float, cfg: CacheConfig) -> None:
        with self._lock:
            old = self._l1.pop(key, None)
            if old is not None:
                self._l1_bytes -= len(old[0])
            self._l1[key] = (packed, expires_at)
            self._l1_bytes += len(packed)
            while self._l1 and (self._l1_bytes > cfg.l1_max_bytes or len(self._l1) > cfg.l1_max_entries):
                _, (p, _e) = self._l1.popitem(last=False)
                self._l1_bytes -= len(p)
                self._stats["_l1"]["evictions"] += 1

    # ---- read / write
    def _evaluate(self, env: dict, allow_stale: bool, now: float) -> Optional[Hit]:
        age = now - float(env["t"])
        if age < -3600:                                  # written "in the future" by a badly skewed clock: do not trust it
            return None
        if age < float(env["f"]):
            return Hit(env["v"], "fresh", max(age, 0.0), "")
        if allow_stale and age < float(env["f"]) + float(env.get("s", 0)):
            return Hit(env["v"], "stale", age, "")
        return None

    def get(self, key: str, *, allow_stale: bool = False, count_miss: bool = True) -> Optional[Hit]:
        cfg = self._cfg()
        if not cfg.enabled:
            return None
        now = self._clock()
        packed = self._l1_get(key, now)
        if packed is not None:
            env = _unpack(packed)
            hit = self._evaluate(env, allow_stale, now) if env else None
            if hit:
                hit.source = "l1"
                self._stat(key, "stale_hit" if hit.state == "stale" else "l1_hit")
                return hit
        r = self.redis()
        if r is not None:
            try:
                packed = r.get(key)
            except Exception as e:
                self._fail(e, "read")
                packed = None
            if packed:
                env = _unpack(packed)
                if env is None:                          # corrupt or from an incompatible version: drop it and recompute
                    self._stat(key, "corrupt")
                    try:
                        r.delete(key)
                    except Exception:
                        pass
                else:
                    hit = self._evaluate(env, allow_stale, now)
                    if hit:
                        hit.source = "redis"
                        life = float(env["f"]) + float(env.get("s", 0)) - (now - float(env["t"]))
                        self._l1_put(key, packed, now + min(max(life, 0), cfg.l1_ttl), cfg)
                        self._stat(key, "stale_hit" if hit.state == "stale" else "redis_hit")
                        return hit
        if count_miss:
            self._stat(key, "miss")
        return None

    def set(self, key: str, value: Any, ttl: float, *, stale_ttl: float = 0) -> bool:
        cfg = self._cfg()
        if not cfg.enabled or ttl <= 0:
            return False
        now = self._clock()
        try:
            packed = _pack({"v": value, "t": now, "f": ttl, "s": stale_ttl}, cfg.compress_over)
        except (TypeError, ValueError) as e:
            self._stat(key, "uncacheable")
            logger.warning("cache: %s result not cached (%s)", _tool_of(key), e)
            return False
        if len(packed) > cfg.max_entry_bytes:
            self._stat(key, "too_large")
            return False
        total = int(ttl + stale_ttl) or 1
        r = self.redis()
        # With a working shared tier, memory only needs to keep hot entries for a few minutes. Without one (not
        # configured, or down), memory IS the cache and keeps the entry for its whole life.
        life = min(total, cfg.l1_ttl) if r is not None else total
        self._l1_put(key, packed, now + life, cfg)
        if r is not None:
            try:
                r.set(key, packed, ex=total)
            except Exception as e:
                self._fail(e, "write")
        self._stat(key, "store")
        return True

    def delete(self, key: str) -> None:
        with self._lock:
            old = self._l1.pop(key, None)
            if old is not None:
                self._l1_bytes -= len(old[0])
        r = self.redis()
        if r is not None:
            try:
                r.delete(key)
            except Exception as e:
                self._fail(e, "delete")

    def clear(self) -> int:
        """Remove every entry of this namespace (memory and Redis). For operators and tests."""
        cfg = self._cfg()
        with self._lock:
            n = len(self._l1)
            self._l1.clear()
            self._l1_bytes = 0
        r = self.redis()
        if r is not None:
            try:
                keys = list(r.scan_iter(match=f"{cfg.namespace}:c:*", count=500))
                for i in range(0, len(keys), 500):
                    r.delete(*keys[i:i + 500])
                n += len(keys)
            except Exception as e:
                self._fail(e, "clear")
        return n

    # ---- compute-through
    def compute(self, tool: str, params: Any, compute_fn: Callable[[], Any], ttl: float, *, degraded: Optional[Callable[[Any], bool]] = None,
                degraded_ttl: Optional[float] = None, stale_ttl: float = 0) -> Any:
        """Return the cached result for (tool, params) or run compute_fn once and cache it.
        degraded(result) -> True marks a partial result: it is cached only for degraded_ttl (default CACHE_DEGRADED_TTL_SECONDS)."""
        cfg = self._cfg()
        if not cfg.enabled:
            return compute_fn()
        key = self.key(tool, params)
        hit = self.get(key, count_miss=False)
        if hit:
            return hit.value
        with self._lock:
            flight = self._flights.setdefault(key, [threading.Lock(), 0])
            flight[1] += 1
        acquired = flight[0].acquire(timeout=cfg.singleflight_wait)
        try:
            if acquired:
                hit = self.get(key, count_miss=False)        # whoever held the lock may have just stored it
                if hit:
                    self._stat(key, "waited")
                    return hit.value
            else:
                self._stat(key, "singleflight_timeout")
            self._stat(key, "miss")
            result = compute_fn()                             # exceptions propagate and nothing is cached
            is_degraded = False
            if degraded is not None:
                try:
                    is_degraded = bool(degraded(result))
                except Exception:
                    logger.exception("cache: degraded-check for %s raised; treating the result as degraded", tool)
                    is_degraded = True
            eff = min(ttl, degraded_ttl if degraded_ttl is not None else cfg.degraded_ttl) if is_degraded else ttl
            if self.set(key, result, eff, stale_ttl=stale_ttl) and is_degraded:
                self._stat(key, "degraded_store")
            return result
        finally:
            if acquired:
                flight[0].release()
            with self._lock:
                flight[1] -= 1
                if flight[1] <= 0 and self._flights.get(key) is flight:
                    del self._flights[key]

    # ---- reporting
    def status(self, check: bool = False) -> Dict[str, Any]:
        cfg = self._cfg()
        self.redis()                      # the connection is lazy; connect now (respecting the retry window) so the report is the truth
        now = self._clock()
        connected = self._client is not None
        with self._lock:
            tools = {t: dict(c) for t, c in self._stats.items() if not t.startswith("_")}
            l1 = {"entries": len(self._l1), "bytes": self._l1_bytes, "max_bytes": cfg.l1_max_bytes, "evictions": self._stats["_l1"]["evictions"]}
            redis_errors = self._stats["_redis"]["errors"]
        if not cfg.enabled:
            backend = "disabled"
        elif connected:
            backend = "redis"
        else:
            backend = "memory (Redis configured but unreachable)" if cfg.redis_url else "memory"
        totals: Dict[str, int] = defaultdict(int)
        for c in tools.values():
            for k, v in c.items():
                totals[k] += v
        misses = totals.get("miss", 0)
        lookups = totals.get("l1_hit", 0) + totals.get("redis_hit", 0) + totals.get("stale_hit", 0) + misses
        out: Dict[str, Any] = {
            "enabled": cfg.enabled, "backend": backend, "namespace": cfg.namespace, "version": cfg.version,
            "bound_to_deploy": bool(cfg.bind_to_deploy and cfg.deploy_id),
            "redis": {"configured": bool(cfg.redis_url), "connected": connected, "last_error": self._last_error, "errors": redis_errors,
                      "retry_in_seconds": max(0, round(self._retry_at - now)) if (cfg.redis_url and not connected) else 0},
            "l1": l1, "hit_rate": round((lookups - misses) / lookups, 3) if lookups else None,
            "totals": dict(totals), "tools": tools,
        }
        if check:
            # Public endpoint: do not let it be used to hammer Redis. A live check is reused for SELFTEST_MIN_INTERVAL seconds.
            if self._last_selftest is None or now - self._last_selftest[0] >= SELFTEST_MIN_INTERVAL:
                self._last_selftest = (now, self.selftest())
            out["selftest"] = {**self._last_selftest[1], "checked_seconds_ago": round(now - self._last_selftest[0], 1)}
        return out

    def selftest(self) -> Dict[str, Any]:
        """Live round-trip against Redis (forces a reconnect attempt). Reports latency and the server's memory policy."""
        cfg = self._cfg()
        if not cfg.redis_url:
            return {"ok": None, "detail": "REDIS_URL is not set; running with the in-process memory cache only."}
        self._retry_at = 0.0
        r = self.redis()
        if r is None:
            return {"ok": False, "detail": f"cannot connect: {self._last_error}"}
        probe = f"{cfg.namespace}:selftest:{uuid.uuid4().hex[:8]}"
        try:
            t0 = time.perf_counter()
            r.set(probe, "ok", ex=30)
            got = r.get(probe)
            r.delete(probe)
            ms = round((time.perf_counter() - t0) * 1000, 1)
            out: Dict[str, Any] = {"ok": got == "ok", "round_trip_ms": ms}
        except Exception as e:
            self._fail(e, "selftest")
            return {"ok": False, "detail": self._clean_error(e)}
        try:                                              # informational; some managed plans restrict INFO
            info = r.info()
            out["server"] = {k: info.get(k) for k in ("redis_version", "used_memory_human", "maxmemory_human", "maxmemory_policy", "evicted_keys", "keyspace_hits", "keyspace_misses") if k in info}
            if info.get("maxmemory_policy") == "noeviction":
                out["warning"] = "maxmemory-policy is 'noeviction': when Redis fills up, writes fail. Use allkeys-lru for a cache."
        except Exception:
            pass
        return out


# --------------------------------------------------------------------------------------------- module-level API
_default: Optional[CacheStore] = None
_default_lock = threading.Lock()


def default_store() -> CacheStore:
    global _default
    if _default is None:
        with _default_lock:
            if _default is None:
                _default = CacheStore()
    return _default


def reset_default_store() -> None:
    """Forget the process-wide store (tests, or after changing settings at runtime)."""
    global _default
    with _default_lock:
        _default = None


def cached_compute(tool: str, params: Any, compute_fn: Callable[[], Any], ttl: float = DEFAULT_TTL_SECONDS, **kw: Any) -> Any:
    return default_store().compute(tool, params, compute_fn, ttl, **kw)


def get_redis():
    """Shared lazy Redis client (text mode), or None. Kept for intel/feed_persistence."""
    return default_store().redis()


def cache_status(check: bool = False) -> Dict[str, Any]:
    return default_store().status(check)
