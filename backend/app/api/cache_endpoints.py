"""GET /health/cache -- is the shared result cache working, and is Redis connected?

Reports the backend in use (redis / memory / "memory (Redis configured but unreachable)"), hit rates per tool, memory-tier size and,
with ?check=true, a LIVE round-trip to Redis (latency, server memory policy). It never returns the Redis URL or password.
The live check is throttled (it is public and exempt from the rate limiter, like /health)."""
from fastapi import APIRouter
from starlette.concurrency import run_in_threadpool

from ..services.cache_store import cache_status

router = APIRouter(tags=["system"])


@router.get("/health/cache")
async def health_cache(check: bool = False):
    return await run_in_threadpool(cache_status, check)
