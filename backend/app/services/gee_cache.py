"""
gee_cache.py -- the entry point the endpoints use for caching expensive GEE-backed computations (agriculture, Spectra
remote sensing, location intelligence). The implementation lives in cache_store.py (two tiers: process memory plus
optional Redis; see its docstring for the guarantees). This module keeps the original names so callers did not change.

ACCURACY GUARANTEE: this is deliberately an EXACT-MATCH cache only -- no AOI-overlap matching, no "close enough" date
ranges, no fuzzy anything. The cache key is built from every parameter that can change the GEE result (tool name + AOI
geometry + dates + indices + training/reference points + everything else in the request). A historical Earth Engine
query over a fixed geometry and fixed date range is deterministic -- the same satellite imagery, the same math, every
time -- so a cache hit and a fresh compute are the SAME value by construction, never an approximation of it.

Two refinements keep that guarantee honest when something goes wrong:
  * an exception is never cached, and
  * a result the caller marks as DEGRADED (it contains a failed input, e.g. one Earth Engine sub-job that timed out)
    is reused for only CACHE_DEGRADED_TTL_SECONDS (default 5 minutes), never for the full TTL.

A cache MISS runs the exact same compute path as with no cache at all.
"""
from __future__ import annotations

from .cache_store import DEFAULT_TTL_SECONDS, cache_status, cached_compute, get_redis, reset_default_store  # noqa: F401  (re-exported)

# Shared lazy Redis client for intel/feed_persistence (None when REDIS_URL is unset or Redis is unreachable).
_get_redis = get_redis
