# Redis result cache: setup, verification, operations

Vayu caches its expensive results (Earth Engine analyses, crop prices) so a repeat request is instant and does not spend
Earth Engine quota or the scarce CEDA request budget. This guide covers what the cache does, how to turn on Redis
**on Render** and **on your own machine**, how to check it works, and what to do when it does not.

Everything here was verified against a real Redis 7 server and the real app, **except Render itself** (I could not reach
Render from the build sandbox). The Render steps follow Render's own documentation (links at the end); check each setting
on screen as you go.

---

## 1. Why the in-memory cache "stopped working"

Without `REDIS_URL` the cache lives in the memory of the single backend process. That memory is erased when:

* **Render's free web service spins down** after 15 minutes without incoming traffic (it takes about a minute to wake up),
* the service **restarts or redeploys**, or runs out of memory,
* you stop `uvicorn` locally.

So the first visitor after any quiet period pays for every Earth Engine computation again, and CEDA's 40-requests-per-hour
budget is burned again. A Redis instance is a **separate service**, so it keeps the results while the web service sleeps.

Other problems found and fixed while doing this (all have tests):

| Problem | Fix |
|---|---|
| A result with a failed Earth Engine sub-job (it reports the gap inside the result) was cached for the full TTL, up to **30 days** | Such results are now reused for **5 minutes only** (`CACHE_DEGRADED_TTL_SECONDS`) |
| The risk-assessment cache key only recorded *whether* a land profile existed, so an assessment built from an old or partial profile could be served for 30 days | The key now contains a fingerprint of the profile itself |
| One failed Redis connection switched Redis off **for the life of the process** | Retries every 30 s (`CACHE_REDIS_RETRY_SECONDS`) |
| Mandi and CEDA prices used separate, unbounded dictionaries, lost on restart | They use the shared cache: bounded, shared, and the "last good price when the source is down" fallback now survives a restart |
| Memory cache returned the same object to every caller | Every hit is a fresh copy |
| Several identical simultaneous requests all ran the same computation | The first computes, the others wait for its result |

## 2. What is cached in the agriculture domain

| Result | Freshness | Reused only 5 min when... |
|---|---|---|
| Risk score (`agri_risk_score`) | 30 min | `inputs_failed` is not empty |
| Detailed risk assessment (`agri_risk_assessment_v2`) | 30 days | `errors` is not empty, or the land profile failed or is partial |
| Drought trend (`agri_drought_trend`) | 30 days | any checkpoint is `None` |
| Irrigation advisory (`agri_irrigation_advisory_v2`) | 30 days | `insufficient_data`, or the root zone is unavailable |
| Land/climate profile (`agri_crop_profile`) | 7 days | cropland fraction or any monthly rain/temperature value is missing |
| Baseline, groundwater, phenology, NDVI trend, crop extent | 30 days | never (a failure raises, and exceptions are never cached) |
| Mandi prices | 3 hours, plus 7 days as "last known price" if data.gov.in is down | not applicable |
| CEDA commodity/state lists | 30 days | not applicable |
| CEDA price trends | 7 days (a rate-limit answer: 5 minutes) | not applicable |

The rules live in `backend/app/services/agri/cache_policy.py`. A test fails if a new cached agriculture tool is added
without deciding whether it can return a partial result.

Spectra remote sensing and location intelligence use the same cache and benefit from the same fixes.

## 3. How it works in one paragraph

Two tiers with identical rules: **memory** (per process, bounded to 32 MB, hot entries only) and **Redis** (shared,
survives restarts). Values are stored as JSON; anything that cannot be restored exactly (an unknown type) is simply not
cached. Redis values over 1 KB are zlib-compressed, which stretches a small plan. Keys look like
`vayu:c:v1:<tool>:<hash>`. If Redis is down, slow, or misconfigured, requests still work from memory and Redis is retried
every 30 s. Every Redis call has a 2 s timeout.

---

## 4. Localhost (Windows) quick start

You need a Redis server and one environment variable. Pick **one** option.

### Option A: Docker Desktop (recommended)

```powershell
docker run -d --name vayu-redis -p 127.0.0.1:6379:6379 redis:7-alpine redis-server --maxmemory 128mb --maxmemory-policy allkeys-lru --save ""
docker exec -it vayu-redis redis-cli ping
```

The second command must print `PONG`. Later: `docker stop vayu-redis` / `docker start vayu-redis`. Remove it with
`docker rm -f vayu-redis`. (`--save ""` makes it a pure cache: nothing is written to disk.)

### Option B: the repo's docker compose

`docker compose up -d redis` starts the same Redis (defined in `docker-compose.yml`, published on `127.0.0.1:6379`).
`docker compose up` also starts the backend already pointed at it (`REDIS_URL=redis://redis:6379/0`).

### Option C: WSL2 (Ubuntu)

```bash
sudo apt update && sudo apt install -y redis-server
sudo service redis-server start
redis-cli ping            # PONG
```

Windows normally reaches it as `localhost`. If the backend cannot connect, find the WSL address with `wsl hostname -I` and use that instead of `localhost`.

### Option D: native Windows

Redis has no official Windows build. **Memurai** is a Windows-native Redis-compatible server; check its current licence
before relying on it. Use Option A or C if unsure.

### Point the backend at it

Either set the variable for one session (PowerShell), **from the `backend` folder** (settings read `backend/.env`
relative to the folder you start from):

```powershell
cd backend
$env:REDIS_URL = "redis://localhost:6379/0"
uvicorn app.main:app --reload --port 8000
```

or add this line to `backend/.env` and start as usual:

```
REDIS_URL=redis://localhost:6379/0
```

### Check it

```powershell
curl.exe "http://localhost:8000/health/cache?check=true"
```

Healthy output (abridged):

```json
{ "backend": "redis",
  "redis": { "configured": true, "connected": true, "last_error": null },
  "selftest": { "ok": true, "round_trip_ms": 0.4,
                "server": { "redis_version": "7.0.15", "maxmemory_policy": "allkeys-lru", "evicted_keys": 0 } } }
```

Then use the app (run an agriculture analysis twice). Hit `/health/cache` again: `tools` shows `store` once and
`redis_hit` or `l1_hit` on the repeat, and `hit_rate` rises. To look inside Redis:

```powershell
docker exec -it vayu-redis redis-cli --scan --pattern "vayu:*"
docker exec -it vayu-redis redis-cli ttl <one-of-the-keys>
```

**Prove it survives a restart:** run an analysis, stop `uvicorn`, start it again, run the same analysis. It should return
instantly and `/health/cache` should show `redis_hit`.

> Do not use Render's internal URL (`redis://red-...`) on your own machine: that host name only resolves inside Render.

---

## 5. Render

### 5.1 Create the Redis (Render calls it "Key Value")

1. Render dashboard, **New**, then **Key Value** (Redis-compatible).
2. **Name:** for example `vayu-cache`.
3. **Region: the same region as your backend web service.** Render's private (internal) address only works between
   services in the same region and workspace. Check your backend's region on its page first.
4. **Plan:** the **Free** plan is enough to start. Know its limits (confirm the current numbers in the plan picker): about
   25 MB, **in-memory only (no persistence)**, it can restart at any time and then starts empty, and the number of free
   instances per workspace is limited. This is fine for a
   cache (a restart means a cold cache, not lost data). Paid plans are for more memory and durability, check Render's
   current plan list.
5. **Maxmemory policy: `allkeys-lru`.** This tells Redis to discard the least recently used entries when full, which is what a
   cache needs. With `noeviction`, a full Redis rejects writes (Vayu would keep working from memory, but the shared cache would
   stop filling). `/health/cache?check=true` warns if it sees `noeviction`.
6. Do not open external access or add IP allow-list entries: Vayu only needs the internal address.
7. Create it and wait until it shows as available.

### 5.2 Connect the backend

1. Open the Key Value instance, find the **Internal** connection URL (it looks like `redis://red-xxxxxxxxxxxxxxxx:6379`).
   Copy it.
2. Open your **backend web service**, **Environment**, add:

   | Key | Value |
   |---|---|
   | `REDIS_URL` | the internal URL you copied |

3. Save. Render redeploys the service.

If you turned on **internal authentication** for the instance, use the URL Render shows with credentials in it,
`redis://USER:PASSWORD@red-xxxx:6379`, never a bare host.

### 5.3 Verify on Render

```
https://<your-backend>.onrender.com/health/cache?check=true
```

You want `"backend": "redis"`, `"connected": true`, and `"selftest": {"ok": true ...}`. Run an analysis twice and
reload the page: `tools` should show hits. To prove survival across a sleep, wait 20 minutes (the free web service spins
down after 15), open the same analysis, and it should return quickly.

### 5.4 Which URL goes where

| Where the backend runs | URL | Notes |
|---|---|---|
| Render, Key Value in the same region | **Internal** `redis://red-...:6379` | Fastest, private, no TLS needed. Use this. |
| Your laptop, to reach Render's Redis | not recommended | Needs the **External** URL (`rediss://`, TLS), an IP allow-list entry for your address, and crosses the internet on every request. Use a local Redis instead. |
| Another provider (for example Upstash) | `rediss://default:PASSWORD@host:6379` | Works the same; note `rediss` with two s. Check that the Render backend is allowed to make outbound connections to it. |

### 5.5 Settings you may want on Render

All optional. Add as environment variables:

| Variable | Default | Use |
|---|---|---|
| `CACHE_VERSION` | `1` | Change to `2` to invalidate **everything** (do this after changing a scoring rule). |
| `CACHE_BIND_TO_DEPLOY` | `false` | `true` starts every deploy with an empty cache by including Render's `RENDER_GIT_COMMIT` in the key. Safest after code changes, but you lose warm results on each deploy. |
| `CACHE_NAMESPACE` | `vayu` | Use `vayu-staging` if two environments share one Redis. |
| `CACHE_L1_MAX_MB` | `32` | Memory tier cap per process. Keep it small on a 512 MB instance. |
| `CACHE_DEGRADED_TTL_SECONDS` | `300` | Reuse window for partial results. |
| `CACHE_REDIS_TIMEOUT_SECONDS` | `2` | Per-call Redis timeout. |
| `CACHE_REDIS_RETRY_SECONDS` | `30` | Wait before retrying a failed Redis. |
| `CACHE_ENABLED` | `true` | `false` turns all caching off (debugging only). |

### 5.6 Sizing the free 25 MB

Entry sizes depend on the AOI and the analysis, so measure rather than guess: after a day of real use, call
`/health/cache?check=true` and read `used_memory_human` and `evicted_keys`. Steadily rising `evicted_keys` means the
instance is too small for your working set; the cache still works (it just keeps the most recent results), but moving to a
bigger plan will raise the hit rate.

---

## 6. Troubleshooting

`GET /health/cache?check=true` is the first thing to look at.

| You see | Likely cause | Fix |
|---|---|---|
| `"backend": "memory"`, `redis.configured: false` | `REDIS_URL` is not set where the backend runs | Set it (Render: Environment tab; local: shell or `backend/.env`) and restart |
| `"memory (Redis configured but unreachable)"` and `last_error` mentions "Connection refused" | Redis is not running, or wrong host or port | Local: `docker ps` / `redis-cli ping`. Render: check the instance is available |
| `last_error` mentions `Name or service not known` or `getaddrinfo` | An internal `red-...` host used outside Render, or a typo, or a different region | Use the internal URL only inside Render, in the same region and workspace |
| `last_error` mentions `Timeout` | Wrong network path, or a firewall | Same-region internal URL; check allow lists for external URLs |
| `last_error` mentions `AuthenticationError` or `NOAUTH` | Internal authentication is on and the URL has no password | Use the URL that includes the credentials |
| `last_error` mentions SSL or `wrong version number` | `redis://` used with a TLS-only endpoint, or `rediss://` used with a plain one | Match the scheme: `rediss://` only for TLS endpoints |
| `selftest.warning` about `noeviction` | Instance policy is `noeviction` | Set the maxmemory policy to `allkeys-lru` |
| `hit_rate` stays near 0 although you repeat requests | The AOI or dates differ slightly on each request, so each is a new key (the cache is exact-match by design) | Compare the request bodies; the key includes every parameter |
| Results look stale after you changed a scoring rule | Old results are still valid cache entries | Bump `CACHE_VERSION` |
| `degraded_store` counts keep rising | Earth Engine sub-jobs are failing intermittently | Look at the backend logs for the failing source; these results are only reused for 5 minutes by design |

The status never contains the Redis URL or password (errors are scrubbed).

## 7. Operations

* **Clear everything (this cache only):** bump `CACHE_VERSION`. Old keys expire on their own, or are evicted when memory fills.
* **Clear from Python (a shell on the backend):**
  `from app.services.cache_store import default_store; default_store().clear()` removes only this namespace's entries.
* **Local test Redis only:** `redis-cli flushdb` wipes the whole database; never run it on a Redis that anything else uses.
* **If Redis is down:** nothing breaks. Requests are served from memory and Redis is retried every 30 s. Expect more Earth Engine
  work until it returns.
* **If you scale to several instances:** correctness is unaffected, but identical simultaneous requests on different instances
  can each compute once (the in-flight lock is per process).
* **Security:** keep the instance on the internal address, do not publish a Redis port on a public interface, and never commit
  `REDIS_URL` (it may contain a password).

## 8. Tests

* `backend/tests/test_cache_store.py`: the cache itself (memory mode, fake Redis with failure injection, degraded results,
  single-flight, stale fallback, status). Two extra tests talk to a **real** Redis when you set
  `REDIS_TEST_URL=redis://127.0.0.1:6379/15` (use a database nobody else uses).
* `backend/tests/test_agri_cache.py`: which agriculture results are partial, the risk-assessment keys and lifetimes, and the
  mandi and CEDA caches including surviving a restart.

Sources for the Render facts above: Render documentation pages on Key Value (`render.com/docs/key-value`), free instances
(`render.com/docs/free`) and default environment variables (`render.com/docs/environment-variables`). Things change, so
confirm on screen.
