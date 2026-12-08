"""Agriculture-domain caching: which results count as partial, the endpoint helper's cache keys/TTLs, and the mandi and CEDA price caches
now living in the shared store (with stale fallback across a simulated restart). No network: HTTP and Earth Engine are stubbed."""
import ast
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).parent))
from cache_fixtures import Clock, FakeRedis  # noqa: E402
import app.services.cache_store as cs  # noqa: E402
from app.api import agri_endpoints as ep  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.services.agri import cache_policy as cp, ceda_prices, mandi  # noqa: E402
from app.services.cache_store import CacheConfig, CacheStore  # noqa: E402

H = 3600
FULL_PROFILE = {"cropland_fraction": 0.4, "irrigated_cropland_share": None, "monthly_rain_mm": [10.0] * 12, "monthly_temp_c": [20.0] * 12, "annual_rain_mm": 120.0}


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def use_store(monkeypatch, clock):
    """Install a process-wide store with an injected clock (and optionally a shared fake Redis); returns a factory for 'restarts'."""
    def make(redis=None):
        st = CacheStore(CacheConfig(redis_url="redis://fake" if redis else "", degraded_ttl=300), redis_factory=(lambda c: redis) if redis else None, clock=clock)
        monkeypatch.setattr(cs, "_default", st)
        return st
    return make


# ------------------------------------------------------------------------------------------------ what counts as partial
def test_risk_score_is_partial_only_when_an_input_failed():
    assert cp.risk_score_degraded({"risk_score": 42, "inputs_failed": ["moisture_deficit"]}) is True
    assert cp.risk_score_degraded({"risk_score": 42, "inputs_failed": []}) is False
    assert cp.risk_score_degraded({"risk_score": 42}) is False and cp.risk_score_degraded(None) is False


def test_risk_assessment_is_partial_when_any_fetch_errored():
    assert cp.risk_assessment_degraded({"errors": {"groundwater": "timeout"}}) is True
    assert cp.risk_assessment_degraded({"errors": {}}) is False and cp.risk_assessment_degraded({}) is False


def test_drought_trend_is_partial_when_any_checkpoint_is_none_but_zero_is_a_real_value():
    ok = [{"date": "2026-01-01", "drought_affected_pct": 0.0}, {"date": "2026-02-01", "drought_affected_pct": 12.5}]
    assert cp.drought_trend_degraded(ok) is False
    assert cp.drought_trend_degraded(ok + [{"date": "2026-03-01", "drought_affected_pct": None}]) is True
    assert cp.drought_trend_degraded([]) is False and cp.drought_trend_degraded(None) is False


def test_irrigation_is_partial_when_moisture_or_root_zone_could_not_be_read():
    good = {"recommendation": "irrigate_soon", "root_zone": {"available": True}}
    assert cp.irrigation_degraded(good) is False
    assert cp.irrigation_degraded({**good, "recommendation": "insufficient_data"}) is True
    assert cp.irrigation_degraded({**good, "root_zone": {"available": False}}) is True
    assert cp.irrigation_degraded({"recommendation": "hold"}) is False


def test_land_profile_is_partial_for_a_missing_month_or_cropland_fraction_but_not_for_a_missing_irrigated_share():
    assert cp.crop_profile_degraded(FULL_PROFILE) is False, "irrigated_cropland_share may legitimately be None"
    assert cp.crop_profile_degraded({**FULL_PROFILE, "cropland_fraction": None}) is True
    assert cp.crop_profile_degraded({**FULL_PROFILE, "monthly_rain_mm": [10.0] * 11 + [None]}) is True
    assert cp.crop_profile_degraded({**FULL_PROFILE, "monthly_temp_c": [None] + [20.0] * 11}) is True
    assert cp.crop_profile_degraded(None) is False


def test_fingerprint_is_stable_order_independent_and_sensitive_to_content():
    a, b = {"x": 1, "y": [1, 2]}, {"y": [1, 2], "x": 1}
    assert cp.fingerprint(a) == cp.fingerprint(b) and cp.fingerprint(a) != cp.fingerprint({"x": 2, "y": [1, 2]}) and cp.fingerprint(None) == "none"


# ------------------------------------------------------------------------------------------------ every cached agri tool has a declared policy
PARTIAL_TOOLS = {"agri_risk_score": "risk_score_degraded", "agri_drought_trend": "drought_trend_degraded", "agri_irrigation_advisory_v2": "irrigation_degraded",
                 "agri_crop_profile": "crop_profile_degraded", "agri_risk_assessment_v2": "risk_assessment_degraded", "agri_field_check": "field_check_degraded"}
DETERMINISTIC_TOOLS = {"agri_baseline", "agri_groundwater_trend", "agri_phenology", "agri_ndvi_trend", "agri_crop_extent"}   # failures raise; "no data" outcomes are stable facts


def _cached_calls():
    tree = ast.parse(Path(ep.__file__).read_text(encoding="utf-8"))
    out = []
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and n.args and isinstance(n.args[0], ast.Name) and n.args[0].id == "cached_compute" and len(n.args) > 1 and isinstance(n.args[1], ast.Constant):
            out.append((n.args[1].value, {k.arg: ast.unparse(k.value) for k in n.keywords}))
    return out


def test_every_cached_agri_tool_declares_its_partial_result_policy():
    calls = _cached_calls()
    assert len(calls) >= 12, "the scan must actually find the cached calls"
    for tool, kw in calls:
        assert tool in PARTIAL_TOOLS or tool in DETERMINISTIC_TOOLS, f"{tool}: decide whether it can return a partial result and add it to PARTIAL_TOOLS or DETERMINISTIC_TOOLS"
        if tool in PARTIAL_TOOLS:
            assert PARTIAL_TOOLS[tool] in kw.get("degraded", ""), f"{tool} must pass degraded=cache_policy.{PARTIAL_TOOLS[tool]}"
        else:
            assert "degraded" not in kw, f"{tool} is listed as deterministic but passes a degraded check"
    assert {t for t, _ in calls} >= set(PARTIAL_TOOLS) | DETERMINISTIC_TOOLS, "a tool in the lists is no longer cached (update the lists)"


# ------------------------------------------------------------------------------------------------ risk assessment end to end (helper + store)
class Stubs:
    def __init__(self, monkeypatch):
        self.profile_calls = self.assess_calls = 0
        self.profile, self.errors, self.profile_raises = dict(FULL_PROFILE), {}, False
        monkeypatch.setattr(ep.crop_suitability, "sample_location_profile", self._profile)
        monkeypatch.setattr(ep.risk_assessment, "compute_risk_assessment", self._assess)

    def _profile(self, lat=None, lon=None, aoi=None):
        self.profile_calls += 1
        if self.profile_raises:
            raise RuntimeError("Earth Engine timeout")
        return dict(self.profile)

    def _assess(self, aoi=None, as_of=None, profile=None):
        self.assess_calls += 1
        return {"indicators": {"n": self.assess_calls}, "errors": dict(self.errors), "profile_used": bool(profile)}


def assess():
    req = ep.RiskScoreRequest(aoi_geojson={"type": "Polygon", "coordinates": [[[75, 26], [75.1, 26], [75.1, 26.1], [75, 26]]]})
    return run(ep._risk_assessment_inputs(req))


def test_a_complete_assessment_is_cached_for_the_full_ttl(monkeypatch, use_store, clock):
    use_store()
    s = Stubs(monkeypatch)
    first = assess()
    clock.advance(10 * 24 * H)
    assert assess() == first and (s.profile_calls, s.assess_calls) == (2, 1), "profile TTL is 7 days, assessment TTL 30"


def test_a_partial_assessment_is_recomputed_after_five_minutes_and_then_cached_normally(monkeypatch, use_store, clock):
    use_store()
    s = Stubs(monkeypatch)
    s.errors = {"vegetation_drought": "ReadTimeout"}
    assess()
    clock.advance(200)
    assess()
    assert s.assess_calls == 1, "a burst of repeat requests does not hammer Earth Engine"
    s.errors = {}                                          # the transient failure is over
    clock.advance(200)                                     # 400 s total
    healed = assess()
    assert s.assess_calls == 2 and healed["errors"] == {}
    clock.advance(10 * 24 * H)
    assess()
    assert s.assess_calls == 2, "the complete result now lives for the full TTL"


def test_a_failed_land_profile_gives_a_short_lived_assessment_and_a_recovered_profile_is_not_served_the_old_one(monkeypatch, use_store, clock):
    use_store()
    s = Stubs(monkeypatch)
    s.profile_raises = True
    degraded = assess()
    assert degraded["errors"]["profile"] and degraded["profile_used"] is False and s.assess_calls == 1
    s.profile_raises = False                               # profile sampling works again, only seconds later
    clock.advance(5)
    healed = assess()
    assert s.assess_calls == 2 and healed["profile_used"] is True and "profile" not in healed["errors"], "different input, so a different cache key"


def test_a_failed_land_profile_keeps_the_assessment_short_lived_even_when_the_assessment_itself_reports_no_errors(monkeypatch, use_store, clock):
    use_store()
    s = Stubs(monkeypatch)
    s.profile_raises = True
    assess()
    clock.advance(200)
    assess()
    assert s.assess_calls == 1, "reused inside the short window"
    clock.advance(200)
    assess()
    assert s.assess_calls == 2, "recomputed after 5 minutes instead of being frozen for 30 days"


def test_the_assessment_cache_key_follows_the_land_profile_content_not_just_whether_one_exists(monkeypatch, use_store, clock):
    use_store()
    s = Stubs(monkeypatch)
    assess()
    clock.advance(8 * 24 * H)                              # the 7-day profile entry expires and is re-sampled with different values
    s.profile = {**FULL_PROFILE, "monthly_rain_mm": [55.0] * 12, "annual_rain_mm": 660.0}
    assess()
    assert s.assess_calls == 2, "an assessment built from the old profile must not be served for the new one"


def test_a_partial_land_profile_is_reused_briefly_not_for_a_week(monkeypatch, use_store, clock):
    use_store()
    s = Stubs(monkeypatch)
    s.profile = {**FULL_PROFILE, "monthly_rain_mm": [10.0] * 11 + [None]}
    assess()
    clock.advance(100)
    assess()
    assert s.profile_calls == 1
    clock.advance(300)
    assess()
    assert s.profile_calls == 2


# ------------------------------------------------------------------------------------------------ mandi
RECORDS = {"records": [{"commodity": "Wheat", "market": "Jaipur", "district": "Jaipur", "state": "Rajasthan", "modal_price": "2400", "arrival_date": "30/11/2026"}]}


class FakeHttp:
    """Stands in for httpx.AsyncClient. `behaviour` is a list consumed per request: a dict body, or an Exception to raise."""
    def __init__(self):
        self.calls, self.mode = 0, "ok"

    def factory(self):
        outer = self

        class Resp:
            def __init__(self, body): self._b = body
            def raise_for_status(self): pass
            def json(self): return self._b

        class Client:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False

            async def get(self, url, params=None, timeout=None):
                outer.calls += 1
                if outer.mode == "down":
                    raise RuntimeError("data.gov.in read timeout")
                return Resp(RECORDS)
        return Client


@pytest.fixture
def mandi_env(monkeypatch):
    monkeypatch.setattr(settings, "AQI_API_KEY", "test-key")
    http = FakeHttp()
    monkeypatch.setattr(mandi.httpx, "AsyncClient", http.factory())
    return http


def price(**kw):
    return run(mandi.get_mandi_prices(commodity=kw.get("commodity", "Wheat"), state="Rajasthan", limit=20))


def test_mandi_miss_then_hit_makes_one_network_call(mandi_env, use_store):
    use_store()
    a, b = price(), price()
    assert (a["cache"], b["cache"]) == ("miss", "hit") and mandi_env.calls == 1 and b["count"] == 1 and b["records"][0]["market"] == "Jaipur"


def test_mandi_refetches_after_three_hours_and_filters_do_not_share_entries(mandi_env, use_store, clock):
    use_store()
    price()
    price(commodity="Rice")
    assert mandi_env.calls == 2
    clock.advance(3 * H + 1)
    assert price()["cache"] == "miss" and mandi_env.calls == 3


def test_mandi_serves_the_last_good_prices_labelled_stale_when_the_source_is_down(mandi_env, use_store, clock):
    use_store()
    price()
    clock.advance(5 * H)
    mandi_env.mode = "down"
    out = price()
    assert out["cache"] == "stale" and out["records"] and "read timeout" in out["error"]


def test_mandi_stale_fallback_survives_a_restart_when_redis_is_shared(mandi_env, use_store, clock):
    r = FakeRedis()
    use_store(r)
    price()
    clock.advance(5 * H)
    use_store(r)                                           # restart: a new process with empty memory, same Redis
    mandi_env.mode = "down"
    out = price()
    assert out["cache"] == "stale" and out["records"][0]["market"] == "Jaipur"


def test_mandi_without_redis_loses_everything_on_restart_which_is_the_problem_redis_fixes(mandi_env, use_store, clock):
    use_store()
    price()
    clock.advance(5 * H)
    use_store()                                            # restart, no shared tier
    mandi_env.mode = "down"
    out = price()
    assert out["records"] == [] and "error" in out and "cache" not in out


def test_mandi_failure_is_never_cached_and_stale_expires_after_the_grace_period(mandi_env, use_store, clock):
    use_store()
    mandi_env.mode = "down"
    assert price()["records"] == []
    mandi_env.mode = "ok"
    assert price()["cache"] == "miss", "the failure was not remembered"
    clock.advance(3 * H + mandi.STALE_GRACE_SECONDS + 10)
    mandi_env.mode = "down"
    assert price()["records"] == [], "beyond the grace period an old price is no longer offered"


def test_mandi_without_an_api_key_does_not_touch_the_cache(mandi_env, use_store, monkeypatch):
    st = use_store()
    monkeypatch.setattr(settings, "AQI_API_KEY", "")
    assert "AQI_API_KEY" in price()["error"] and st.status()["totals"] == {}


# ------------------------------------------------------------------------------------------------ CEDA
class FakeCeda:
    def __init__(self, monkeypatch):
        self.calls, self.prices_error = [], None
        monkeypatch.setattr(settings, "CEDA_API_KEY", "k")
        monkeypatch.setattr(ceda_prices, "_request", self._request)
        monkeypatch.setattr(ceda_prices, "_extract_price_points", lambda rows: rows)
        monkeypatch.setattr(ceda_prices, "compute_trend", lambda pts: {"cagr_pct": 3.2, "points": len(pts)})

    async def _request(self, client, method, path, **kw):
        self.calls.append(path)
        if path.endswith("/commodities"):
            return [{"commodity_name": "Wheat", "commodity_id": 7}, {"commodity_name": "Rice", "commodity_id": 8}]
        if path.endswith("/geographies"):
            return [{"census_state_name": "Rajasthan", "census_state_id": 3}]
        if self.prices_error:
            raise self.prices_error
        return [1, 2, 3]

    def n(self, suffix):
        return sum(1 for c in self.calls if c.endswith(suffix))


def trend(c="Wheat"):
    return run(ceda_prices.get_price_trend(c, "Rajasthan"))


def test_ceda_lookups_are_fetched_once_and_trends_are_cached(monkeypatch, use_store):
    use_store()
    f = FakeCeda(monkeypatch)
    a, b, _ = trend(), trend(), trend("Rice")
    assert a == b and a["available"] is True and a["cagr_pct"] == 3.2
    assert (f.n("/commodities"), f.n("/geographies"), f.n("/prices")) == (1, 1, 2)


def test_ceda_rate_limit_is_remembered_for_five_minutes_only(monkeypatch, use_store, clock):
    use_store()
    f = FakeCeda(monkeypatch)
    f.prices_error = ceda_prices.CedaRateLimited(120)
    assert trend()["available"] is False
    clock.advance(200)
    trend()
    assert f.n("/prices") == 1, "all crops in one suitability call back off together"
    f.prices_error = None
    clock.advance(200)
    assert trend()["available"] is True and f.n("/prices") == 2


def test_ceda_unknown_commodity_is_a_stable_fact_cached_for_the_full_ttl_and_other_errors_are_not_cached(monkeypatch, use_store, clock):
    use_store()
    f = FakeCeda(monkeypatch)
    assert "not found" in trend("Unobtainium")["error"]
    clock.advance(3 * 24 * H)
    trend("Unobtainium")
    assert f.n("/commodities") == 1
    f.prices_error = RuntimeError("500 from CEDA")
    assert trend()["available"] is False
    f.prices_error = None
    assert trend()["available"] is True and f.n("/prices") == 2, "a generic failure was not cached"


def test_ceda_cache_survives_a_restart_with_redis_and_saves_its_scarce_request_budget(monkeypatch, use_store):
    r = FakeRedis()
    use_store(r)
    f = FakeCeda(monkeypatch)
    trend()
    use_store(r)                                           # restart
    trend()
    assert (f.n("/commodities"), f.n("/geographies"), f.n("/prices")) == (1, 1, 1)
