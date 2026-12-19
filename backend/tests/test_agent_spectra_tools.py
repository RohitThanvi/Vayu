"""The Spectra-tab tools as agent tools: what each result may say, how a plain question reaches each, how arguments and the cache are built. Earth Engine is replaced by plain Python (MOCK-TESTED ONLY)."""
import asyncio
import datetime as dt
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import pytest
from app.services.agent import area as A
from app.services.agent import executor as ex
from app.services.agent import planner as P
from app.services.agent import registry as R
from app.services.agent import spectra_tools as S

TODAY = dt.date(2026, 12, 12)
W = {"start": "2025-01-01", "end": "2025-12-31"}
CAUSE = re.compile(r"\b(because|due to|caused by|as a result of|owing to|driven by|resulted from)\b", re.I)
GOOD_WORDS = re.compile(r"\b(safe|fine|healthy|clean|no problem)\b", re.I)


def says_nothing_unearned(v):
    text = v["headline"] + " " + " ".join(v["caveats"])
    assert not CAUSE.search(text), text
    assert not GOOD_WORDS.search(v["headline"]), v["headline"]


# ------------------------------------------------------------------------------------------------ snow
SNOW = {"snow_cover_pct": 12.34, "snow_covered_km2": 5.6, "aoi_area_km2": 45.0, "valid_pixel_fraction": 0.9, "scene_count": 6, "threshold_used": 0.4}


def test_snow_reports_share_area_and_clear_view_with_its_limits():
    v = S.interpret_snow(SNOW, W)
    assert v["status"] == R.OK and v["headline"] == "Snow covered 12.3 % of the area (5.60 km2)." and {n["label"] for n in v["numbers"]} == {"Snow-covered area", "Share of the area", "Area with a clear view"}
    assert any("above 0.4" in c and "6 scene(s)" in c for c in v["caveats"]) and any("Cloud and snow can look alike" in c for c in v["caveats"]) and not any("Only" in c for c in v["caveats"])
    says_nothing_unearned(v)


def test_snow_zero_is_worded_as_not_detected_and_a_poor_view_is_flagged():
    v = S.interpret_snow({**SNOW, "snow_cover_pct": 0.0, "snow_covered_km2": 0.0, "valid_pixel_fraction": 0.3}, W)
    assert v["status"] == R.OK and v["headline"] == "No snow was detected in the parts of the area that had a clear view." and any("Only 30 %" in c for c in v["caveats"])


@pytest.mark.parametrize("bad", [{}, {**SNOW, "valid_pixel_fraction": 0}, {**SNOW, "valid_pixel_fraction": None}, {**SNOW, "scene_count": 0}, {**SNOW, "snow_cover_pct": None}, {**SNOW, "snow_covered_km2": None}])
def test_snow_with_no_clear_view_is_insufficient_never_zero_snow(bad):
    v = S.interpret_snow(bad, W)
    assert v["status"] == R.INSUFFICIENT and "neither measured nor ruled out" in v["headline"] and "No snow" not in v["headline"]


# ------------------------------------------------------------------------------------------------ radar
SAR = {"vv_db": {"mean": -11.2}, "vh_db": {"mean": -17.8}, "radar_vegetation_index": 0.43, "valid_pixel_fraction": 0.95, "scene_count": 12}


def test_radar_numbers_and_limits():
    v = S.interpret_sar(SAR, W)
    assert v["status"] == R.OK and "-11.2 dB (VV) and -17.8 dB (VH)" in v["headline"] and "0.43" in v["headline"] and any("not a measure of biomass" in c for c in v["caveats"]) and any("through cloud" in c for c in v["caveats"])
    says_nothing_unearned(v)


@pytest.mark.parametrize("bad", [{}, {**SAR, "vv_db": {"mean": None}}, {**SAR, "valid_pixel_fraction": 0}, {**SAR, "scene_count": 0}, {**SAR, "vv_db": {"mean": 0}, "vh_db": {"mean": 0}, "radar_vegetation_index": 0}])
def test_radar_that_looks_like_the_missing_value_zero_is_insufficient(bad):
    assert S.interpret_sar(bad, W)["status"] == R.INSUFFICIENT


# ------------------------------------------------------------------------------------------------ air column
AIR = {"no2": {"mean": 4.1e-05, "std_dev": 1e-5, "unit": "mol/m^2 (tropospheric column)"}, "so2": {"mean": None, "unit": "mol/m^2 (total column)"},
       "co": {"mean": 0.031, "unit": "mol/m^2 (total column)"}, "aerosol_index": {"mean": -0.8, "unit": "dimensionless (UV Absorbing Aerosol Index)"}}


def test_air_column_quotes_only_the_gases_that_have_a_value_and_says_what_it_is_not():
    v = S.interpret_air(AIR, W)
    assert v["status"] == R.OK and "NO2 4.1e-05" in v["headline"] and "CO 0.031" in v["headline"] and "Aerosol index -0.8" in v["headline"] and "SO2" not in v["headline"]
    assert "not what you breathe at street level" in v["headline"] and [n["label"] for n in v["numbers"]] == ["NO2 (period mean)", "CO (period mean)", "Aerosol index (period mean)"]
    assert any("not comparable with a ground monitor" in c for c in v["caveats"]) and any("change over time" in c for c in v["caveats"])
    assert not re.search(r"\b(unhealthy|polluted|clean|good|bad|hazardous)\b", v["headline"], re.I)


def test_air_column_with_nothing_readable_is_insufficient():
    assert S.interpret_air({}, W)["status"] == R.INSUFFICIENT and S.interpret_air({"no2": {"mean": None}}, W)["status"] == R.INSUFFICIENT and S.interpret_air({"no2": "x"}, W)["status"] == R.INSUFFICIENT


# ------------------------------------------------------------------------------------------------ terrain
TERR = {"elevation_m": {"mean": 431.2, "min": 380.0, "max": 512.0, "std_dev": 20}, "slope_degrees": {"mean": 3.4, "min": 0, "max": 28.5}, "dominant_aspect": {"degrees": 211.0, "compass": "SW"},
        "vertical_datum": "EGM2008 (EPSG:3855) - a 0m reading here does NOT mean mean sea level."}


def test_terrain_reports_height_slope_and_direction_with_the_surface_model_limits():
    v = S.interpret_terrain(TERR, {})
    assert v["status"] == R.OK and v["headline"] == "Elevation averages 431 m (from 380 to 512 m); the average slope is 3.4 degrees, facing mostly SW."
    assert any("includes buildings and tree canopy" in c for c in v["caveats"]) and any("EGM2008" in c for c in v["caveats"])


def test_terrain_on_nearly_flat_ground_gives_no_direction():
    v = S.interpret_terrain({**TERR, "slope_degrees": {"mean": 1.2, "max": 5}}, {})
    assert "facing" not in v["headline"] and any("nearly flat" in c for c in v["caveats"])


def test_terrain_that_reads_all_zero_is_insufficient_not_sea_level():
    z = {"elevation_m": {"mean": 0, "min": 0, "max": 0}, "slope_degrees": {"mean": 0, "max": 0}, "dominant_aspect": {}}
    assert S.interpret_terrain(z, {})["status"] == R.INSUFFICIENT and S.interpret_terrain({}, {})["status"] == R.INSUFFICIENT


# ------------------------------------------------------------------------------------------------ land cover
def classes(*pairs):
    return [{"code": i, "label": l, "area_km2": p * 4.8, "pct_of_aoi": p} for i, (l, p) in enumerate(pairs)]


LULC = {"classes": classes(("Cropland", 21.0), ("Built-up", 60.2), ("Tree cover", 9.8), ("Water", 1.1)), "total_classified_km2": 480.0, "aoi_area_km2": 480.0}


def test_land_cover_lists_the_largest_classes_first_with_the_maps_age_and_accuracy():
    v = S.interpret_lulc(LULC, {})
    assert v["status"] == R.OK and v["headline"] == "ESA WorldCover 2021 shows mostly: Built-up (60.2 %), Cropland (21.0 %), Tree cover (9.8 %)."
    assert [n["label"] for n in v["numbers"]] == ["Built-up", "Cropland", "Tree cover", "Water"] and any("not today's land cover" in c for c in v["caveats"]) and any("76.7 %" in c for c in v["caveats"])


def test_land_cover_flags_a_partly_classified_area_and_refuses_an_empty_one():
    v = S.interpret_lulc({**LULC, "total_classified_km2": 240.0}, {})
    assert v["caveats"][0].startswith("Only 50 % of the area could be classified")
    for bad in ({}, {"classes": []}, {"classes": [{"label": "x", "pct_of_aoi": None}]}):
        assert S.interpret_lulc(bad, {})["status"] == R.INSUFFICIENT


def test_dynamic_world_says_how_many_scenes_and_that_it_is_a_model():
    v = S.interpret_dynamic_world({**LULC, "scenes_used": 14}, W)
    assert v["headline"].startswith("In the period, the most common land cover (per pixel, across 14 scene(s)) was: Built-up (60.2 %)") and any("machine-learning" in c for c in v["caveats"])
    assert S.interpret_dynamic_world({**LULC}, W)["headline"].startswith("In the period, the most common land cover was:")


# ------------------------------------------------------------------------------------------------ water
def test_water_history_is_a_fixed_record_and_zero_water_is_worded_as_what_the_record_can_see():
    v = S.interpret_water_dynamics({"permanent_water_km2": 2.5, "seasonal_water_km2": 1.25, "max_ever_water_km2": 4.0, "occurrence_pct": {"mean": 12.5}}, {})
    assert v["status"] == R.OK and "2.50 km2 of permanent water and 1.25 km2" in v["headline"] and "4.00 km2 has ever held water" in v["headline"] and any("1984-2021" in c and "not imagery of today" in c for c in v["caveats"])
    z = S.interpret_water_dynamics({"permanent_water_km2": 0, "seasonal_water_km2": 0, "max_ever_water_km2": 0}, {})
    assert "shows no surface water here" in z["headline"] and "small ponds and tanks would be missed" in z["headline"]
    assert S.interpret_water_dynamics({}, {})["status"] == R.INSUFFICIENT


WQ = {"valid_water_pixels": 5200, "valid_water_area_km2": 2.08, "indices": {"ndti": {"label": "NDTI - turbidity proxy", "mean": -0.12, "p10": -0.2, "p50": -0.1, "p90": 0.0}, "ndci": {"label": "NDCI - chlorophyll proxy", "mean": 0.05, "p10": -0.02, "p50": 0.04, "p90": 0.12}},
      "caveats": ["INDICATIVE ONLY: uncalibrated relative indices.", "Confounders: sun glint, shallow bottoms."]}


def test_water_colour_is_indicative_and_carries_the_tools_own_caveats():
    v = S.interpret_water_quality(WQ, W)
    assert v["status"] == R.OK and "NDTI -0.120; NDCI 0.050" in v["headline"] and "over 2.08 km2 of permanent water" in v["headline"] and "not measured turbidity or chlorophyll" in v["headline"]
    assert v["caveats"] == WQ["caveats"] and not re.search(r"\b(clean|polluted|safe|unsafe|contaminated|healthy)\b", v["headline"], re.I)


def test_water_colour_without_any_water_is_not_applicable_and_unreadable_is_insufficient():
    na = S.interpret_water_quality({**WQ, "valid_water_pixels": 0}, W)
    assert na["status"] == R.NOT_APPLICABLE and "no water to assess" in na["headline"]
    assert S.interpret_water_quality({}, W)["status"] == R.INSUFFICIENT and S.interpret_water_quality({**WQ, "indices": {}}, W)["status"] == R.INSUFFICIENT
    assert S.interpret_water_quality({**WQ, "valid_water_pixels": True}, W)["status"] == R.INSUFFICIENT


# ------------------------------------------------------------------------------------------------ ocean
OCEAN = {"chlorophyll": {"median": 0.4321, "p10": 0.3, "p90": 0.8}, "sst": {"median": 28.46}, "thermal_contrast": {"p50": 0.3, "p90": 1.1}, "coverage": {"level": "good", "notes": ["Few clouded days."]},
         "caveats": ["Coastal pixels are masked."], "official_advisory": "For fishing advice use the INCOIS potential fishing zone advisory."}


def test_ocean_colour_is_indicative_and_never_a_fish_forecast():
    v = S.interpret_ocean(OCEAN, W)
    assert v["status"] == R.OK and v["headline"] == "MODIS-Aqua ocean colour over the area (median of clear pixels): chlorophyll 0.43 mg/m3, sea surface temperature 28.5 C."
    assert "Indicative only. This is not a fish locator and not a catch forecast." in v["caveats"] and "Coastal pixels are masked." in v["caveats"] and any("INCOIS" in c for c in v["caveats"]) and "Few clouded days." in v["caveats"]


def test_ocean_with_one_missing_quantity_quotes_only_the_other_and_with_none_is_insufficient():
    v = S.interpret_ocean({**OCEAN, "chlorophyll": {"median": None}}, W)
    assert "chlorophyll" not in v["headline"] and "28.5 C" in v["headline"]
    n = S.interpret_ocean({"chlorophyll": {"median": None}, "sst": {"median": None}, "coverage": {"notes": ["Too few clear pixels."]}}, W)
    assert n["status"] == R.INSUFFICIENT and "Too few clear pixels." in n["caveats"]


# ------------------------------------------------------------------------------------------------ index tools
IDX = {"indices": {"ndwi": {"label": "NDWI (water)", "mean": -0.231, "min": -0.6, "max": 0.7, "std_dev": 0.15, "interpretation": "Above 0 usually means open water."}}, "valid_pixel_fraction": 0.95, "scene_count": 9}


def test_index_value_is_an_average_not_a_change_and_explains_how_to_read_it():
    v = S.interpret_index_values(IDX, W)
    assert v["status"] == R.OK and v["headline"] == "NDWI (water) averaged -0.23 over the area (lowest -0.60, highest 0.70)." and any("not a change over time" in c for c in v["caveats"]) and any(c.startswith("How to read it: Above 0") for c in v["caveats"])
    assert any("Only" in c for c in S.interpret_index_values({**IDX, "valid_pixel_fraction": 0.4}, W)["caveats"])
    for bad in ({}, {**IDX, "valid_pixel_fraction": 0}, {"indices": {"ndwi": {"mean": None}}, "valid_pixel_fraction": 0.9}):
        assert S.interpret_index_values(bad, W)["status"] == R.INSUFFICIENT


def series(vals, interval="month"):
    return {"label": "NDVI", "interval": interval, "points": [{"date": f"2025-{i + 1:02d}-01", "value": v, "scene_count": 0 if v is None else 4} for i, v in enumerate(vals)]}


def test_index_series_names_first_last_lowest_highest_and_counts_gaps_honestly():
    v = S.interpret_index_series(series([0.2, 0.3, None, 0.6, 0.5, 0.25]), W)
    assert v["status"] == R.OK and v["headline"] == "NDVI by month: 0.20 in 2025-01 and 0.25 in 2025-06 (lowest 0.20 in 2025-01, highest 0.60 in 2025-04); 5 of 6 months were usable."
    assert any("gaps, not zeros" in c for c in v["caveats"]) and any("seasonal cycle" in c and "no significance test" in c for c in v["caveats"])


def test_index_series_treats_an_exact_zero_as_missing_and_needs_enough_periods():
    v = S.interpret_index_series(series([0.2, 0.0, 0.3, 0.4]), W)
    assert "3 of 4 months were usable" in v["headline"] and any("exactly zero were treated as missing" in c for c in v["caveats"])
    few = S.interpret_index_series(series([0.2, None, 0.3, None]), W)
    assert few["status"] == R.INSUFFICIENT and "Only 2 of 4 months" in few["headline"]
    assert "quarter" in S.interpret_index_series(series([0.2, 0.3, 0.4], "quarter"), W)["headline"] and S.interpret_index_series({}, W)["status"] == R.INSUFFICIENT


CHG = {"label": "NDWI (water)", "period1": {"start": "2021-01-01", "end": "2021-12-31", "mean": -0.30, "scene_count": 40}, "period2": {"start": "2025-01-01", "end": "2025-12-31", "mean": -0.24, "scene_count": 38}, "delta": 0.06, "pct_change": -20.0}


def test_index_change_words_the_direction_and_does_not_explain_it():
    v = S.interpret_index_change(CHG, W)
    assert v["status"] == R.OK and v["headline"] == "NDWI (water) rose from -0.30 to -0.24 (+0.06) (-20.0 %)." and any("no cause is implied" in c for c in v["caveats"])
    assert "fell" in S.interpret_index_change({**CHG, "delta": -0.1}, W)["headline"] and "did not change" in S.interpret_index_change({**CHG, "delta": 0.0}, W)["headline"]
    assert "%" not in S.interpret_index_change({**CHG, "pct_change": None}, W)["headline"]
    for bad in ({}, {**CHG, "period1": {**CHG["period1"], "scene_count": 0}}, {**CHG, "delta": None}, {**CHG, "period2": {"mean": None, "scene_count": 3}}):
        assert S.interpret_index_change(bad, W)["status"] == R.INSUFFICIENT


# ------------------------------------------------------------------------------------------------ nothing states a cause, a verdict, or fine/safe
def test_no_new_interpretation_states_a_cause_or_a_clean_bill_of_health():
    for v in (S.interpret_snow(SNOW, W), S.interpret_sar(SAR, W), S.interpret_air(AIR, W), S.interpret_terrain(TERR, {}), S.interpret_lulc(LULC, {}), S.interpret_dynamic_world(LULC, W),
              S.interpret_water_dynamics({"permanent_water_km2": 1, "seasonal_water_km2": 1, "max_ever_water_km2": 2}, {}), S.interpret_water_quality(WQ, W), S.interpret_ocean(OCEAN, W),
              S.interpret_index_values(IDX, W), S.interpret_index_series(series([0.2, 0.3, 0.4]), W), S.interpret_index_change(CHG, W)):
        says_nothing_unearned(v)


# ------------------------------------------------------------------------------------------------ routing of plain questions
@pytest.mark.parametrize("q, tool, place", [
    ("how much snow is there in Manali", "snow_cover", "Manali"), ("is the air bad in Delhi", "atmospheric_composition", "Delhi"), ("pollution in Delhi last 90 days", "atmospheric_composition", "Delhi"),
    ("NO2 over Mumbai since 2024", "atmospheric_composition", "Mumbai"), ("how high is Shimla", "terrain", "Shimla"), ("slope of Mussoorie", "terrain", "Mussoorie"),
    ("what is the land cover of Pune", "lulc", "Pune"), ("land use in Pune", "lulc", "Pune"), ("dynamic world for Pune in 2024", "dynamic_world", "Pune"),
    ("permanent water in Bhopal", "water_dynamics", "Bhopal"), ("water quality of Dal Lake in 2025", "water_quality", "Dal Lake"), ("algae in Hussain Sagar last year", "water_quality", "Hussain Sagar"),
    ("ocean temperature near Kochi last 30 days", "ocean_productivity", "Kochi"), ("plankton off Goa", "ocean_productivity", "Goa"),
    ("radar backscatter in Jaipur since 2024", "sar_backscatter", "Jaipur"), ("ndwi of Jaipur", "index_values", "Jaipur"), ("how green is Jaipur", "index_values", "Jaipur"),
    ("monthly ndvi in Jaipur last year", "index_series", "Jaipur"), ("ndvi trend in Jaipur since 2022", "index_series", "Jaipur"), ("ndwi change in Pune since 2019", "index_change", "Pune"),
    ("is Jaipur getting hotter", "land_surface_temperature", "Jaipur"), ("is Pune getting greener since 2019", "vegetation_change", "Pune"), ("ndvi change in Jaipur since 2019", "vegetation_change", "Jaipur"),
    ("city growth of Surat since 2018", "builtup_change", "Surat"),
])
def test_plain_questions_reach_the_right_tool(q, tool, place):
    p = P.plan(q, TODAY)
    assert p.ok, (q, p.message)
    assert p.steps[0].tool == tool and p.steps[0].place.lower().startswith(place.lower()), (q, p.steps[0])


def test_the_index_is_taken_from_the_request_and_defaults_to_ndvi():
    assert P.plan("ndwi of Jaipur", TODAY).steps[0].params == {"index": "ndwi"} and P.plan("how green is Jaipur", TODAY).steps[0].params == {"index": "ndvi"}
    assert P.plan("ndbi change in Pune since 2019", TODAY).steps[0].params == {"index": "ndbi"} and P.plan("ndvi trend in Jaipur since 2022", TODAY).steps[0].params == {"index": "ndvi", "interval": "quarter"}     # >2 years -> quarters
    assert P.plan("monthly ndvi in Jaipur last year", TODAY).steps[0].params == {"index": "ndvi", "interval": "month"} and P.plan("ndvi quarterly trend in Jaipur last year", TODAY).steps[0].params["interval"] == "quarter"
    assert P.plan("deforestation in Pune", TODAY).steps[0].params == {}


def test_two_questions_about_different_indices_in_one_place_are_two_steps_not_one():
    p = P.plan("ndwi of Jaipur and ndvi of Jaipur", TODAY)
    assert [(s.tool, s.params["index"]) for s in p.steps] == [("index_values", "ndwi"), ("index_values", "ndvi")]


def test_a_tool_with_no_period_ignores_dates_and_says_so():
    p = P.plan("terrain of Shimla since 2020", TODAY)
    s = p.steps[0]
    assert s.tool == "terrain" and (s.start, s.end, s.dates_from) == ("", "", "none") and "no time period" in s.notes[0] and "ignored" in s.notes[0]
    q = P.plan("what is the land cover of Pune", TODAY).steps[0]
    assert (q.start, q.end, q.dates_from, q.notes) == ("", "", "none", [])


def test_a_short_window_for_the_two_year_index_change_is_noted_on_the_step():
    s = P.plan("ndwi change in Pune since 2026", TODAY).steps[0]
    assert s.tool == "index_change" and "at least 2 years" in s.notes[0]


def test_the_old_air_quality_refusal_is_gone_but_drought_and_crops_still_point_elsewhere():
    assert P.plan("air quality in Delhi", TODAY).ok and "Crops tab" in P.plan("crop yield in Punjab", TODAY).message and P.plan("drought in Rajasthan", TODAY).ok is False


# ------------------------------------------------------------------------------------------------ arguments and the cache
SQ = {"type": "Polygon", "coordinates": [[[75.7, 26.8], [75.9, 26.8], [75.9, 27.0], [75.7, 27.0], [75.7, 26.8]]]}


def kw(tool, start="2022-03-01", end="2025-03-01", **params):
    return ex.spectra_kwargs(R.tool(tool), SQ, start, end, params)


def test_each_spectra_function_gets_the_arguments_it_takes():
    assert kw("snow_cover") == {"aoi": SQ, "start_date": "2022-03-01", "end_date": "2025-03-01"}
    assert kw("terrain", "", "") == {"aoi": SQ} and kw("lulc", "", "") == {"aoi": SQ} and kw("water_dynamics", "", "") == {"aoi": SQ}
    assert kw("index_values", index="ndwi") == {"aoi": SQ, "start_date": "2022-03-01", "end_date": "2025-03-01", "indices": ["ndwi"]} and kw("index_values")["indices"] == ["ndvi"]
    assert kw("index_series", index="evi", interval="quarter") == {"aoi": SQ, "index_id": "evi", "start_date": "2022-03-01", "end_date": "2025-03-01", "interval": "quarter"} and kw("index_series")["interval"] == "month"
    c = kw("index_change", index="nbr")
    assert c == {"aoi": SQ, "index_id": "nbr", "period1_start": "2022-03-01", "period1_end": "2023-03-01", "period2_start": "2024-03-01", "period2_end": "2025-03-01"}


def test_every_new_tool_points_at_a_real_function_with_matching_argument_names():
    import inspect
    from app.services import gee_remote_sensing as rs
    for tid in ("snow_cover", "sar_backscatter", "atmospheric_composition", "terrain", "lulc", "dynamic_world", "water_dynamics", "water_quality", "ocean_productivity", "index_values", "index_series", "index_change"):
        t = R.tool(tid)
        fn = getattr(rs, t.metric_fn)
        accepted = set(inspect.signature(fn).parameters)
        args = set(ex.spectra_kwargs(t, SQ, "2022-03-01", "2025-03-01", {"index": "ndvi", "interval": "month"}))
        assert args <= accepted, (tid, args - accepted)
        required = {n for n, p in inspect.signature(fn).parameters.items() if p.default is inspect.Parameter.empty}
        assert required <= args, (tid, required - args)


def test_the_cache_key_separates_indices_and_ignores_empty_params():
    a = A.Area(query="x", name="x", display_name="x", osm_ref=None, category=None, place_type=None, source="osm_boundary", geometry=SQ, area_km2=1.0, vertices_before=5, vertices_after=5, simplify_tolerance_deg=0, simplification_area_change_pct=0)
    base = dict(start="2025-01-01", end="2025-12-31")
    k1 = ex.cache_params(P.Step("index_values", "x", params={"index": "ndwi"}, **base), a, TODAY)
    k2 = ex.cache_params(P.Step("index_values", "x", params={"index": "ndvi"}, **base), a, TODAY)
    k3 = ex.cache_params(P.Step("night_lights", "x", **base), a, TODAY)
    assert k1 != k2 and "params" not in k3 and k1["params"] == {"index": "ndwi"}
    assert P.Step("index_values", "x", params={"index": "ndwi"}, **base).key() != P.Step("index_values", "x", params={"index": "ndvi"}, **base).key()


def test_the_adapter_strips_expiring_urls_at_any_depth_and_keeps_the_rest(monkeypatch):
    from app.services import gee_remote_sensing as rs
    seen = {}

    def fake(aoi, start_date, end_date, indices):
        seen.update(indices=indices)
        return {"indices": {"ndwi": {"mean": 1.0, "map_layer": {"tile_url": "https://ee/x"}, "download_url": "https://ee/d"}}, "map_layer": {"tile_url": "u"}, "chart": [{"map_layer": 1, "v": 2}]}
    monkeypatch.setattr(rs, "compute_spectral_indices", fake)
    out = ex.default_compute("index_values", SQ, "2025-01-01", "2025-12-31", {"index": "ndwi"})
    assert seen == {"indices": ["ndwi"]} and out["ee_image"] is None
    assert out["metrics"] == {"indices": {"ndwi": {"mean": 1.0}}, "chart": [{"v": 2}]}
    json.dumps(out["metrics"])


def test_a_static_tool_runs_without_dates_and_a_parametrised_one_passes_its_params():
    rec = ex.RunRecord("r", "c", time.time())
    calls = []

    def compute(tool, geometry, start, end, params=None):
        calls.append((tool, start, end, params))
        return {"metrics": TERR if tool == "terrain" else IDX, "ee_image": None}
    area = A.Area(query="Shimla", name="Shimla", display_name="Shimla, HP, India", osm_ref="relation/1", category="boundary", place_type="administrative", source="osm_boundary", geometry=SQ, area_km2=30.0,
                  vertices_before=5, vertices_after=5, simplify_tolerance_deg=0, simplification_area_change_pct=0)
    steps = [P.Step("terrain", "Shimla", "", "", dates_from="none"), P.Step("index_values", "Shimla", "2025-01-01", "2025-12-31", params={"index": "ndwi"})]

    async def go():
        return [e async for e in ex.run_plan(steps, {"Shimla": area}, rec=rec, compute=compute, queue=ex.EEQueue(1), store=None, budget=ex.Budget(), today=TODAY)]
    ev = asyncio.run(go())
    cards = {e["result"]["tool"]: e["result"] for e in ev if e["type"] == "step_result"}
    assert cards["terrain"]["status"] == "ok" and cards["terrain"]["start"] == "" and cards["terrain"]["layer"] == {"available": False} and cards["index_values"]["status"] == "ok"
    assert ("terrain", "", "", None) in calls and ("index_values", "2025-01-01", "2025-12-31", {"index": "ndwi"}) in calls
    assert ev[-1]["summary"]["counts"] == {"ok": 2}


def test_the_tools_endpoint_lists_all_twenty_tools_with_their_limits():
    from fastapi.testclient import TestClient
    from app.main import app
    j = TestClient(app).get("/api/v1/agent/tools").json()
    assert len(j["tools"]) == 20 and all(t["cannot_claim"] for t in j["tools"]) and {t["id"] for t in j["tools"] if t["static"]} == {"terrain", "lulc", "water_dynamics"}


@pytest.mark.parametrize("q, tool, days", [("snow in Manali", "snow_cover", 60), ("radar in Jaipur", "sar_backscatter", 90), ("air quality in Delhi", "atmospheric_composition", 90), ("water quality of Dal Lake", "water_quality", 90),
                                           ("ocean temperature near Goa", "ocean_productivity", 30), ("ndwi of Jaipur", "index_values", 365), ("monthly ndvi in Jaipur", "index_series", 365), ("dynamic world for Pune", "dynamic_world", 365),
                                           ("ndwi change in Pune", "index_change", 3 * 365)])
def test_each_tool_has_its_own_default_period_and_says_so(q, tool, days):
    s = P.plan(q, TODAY).steps[0]
    assert s.tool == tool and s.dates_from == "default" and (dt.date.fromisoformat(s.end) - dt.date.fromisoformat(s.start)).days == days and "No period was given" in s.notes[0]


def test_the_is_place_reading_applies_only_to_a_clause_that_names_a_tool():
    p = P.plan("built-up change in Chennai and Rahul is happy", TODAY)
    assert p.ok and [s.place for s in p.steps] == ["Chennai"] and any("I did not use" in w and "Rahul is happy" in w for w in p.warnings)
    q = P.plan("deforestation is not clear", TODAY)
    assert q.ok is False and "Which place?" in q.message                      # "not clear" is not taken for a place
    assert P.plan("how high is Shimla", TODAY).steps[0].place == "Shimla" and P.plan("is Jaipur getting hotter", TODAY).steps[0].place == "Jaipur"


def test_a_tool_with_no_period_has_no_default_window():
    assert P.default_window("terrain", TODAY) == ("", "") and P.default_window("snow_cover", TODAY)[0] != ""


def test_every_example_the_chat_offers_plans_to_the_tool_it_suggests():
    want = ["deforestation", "night_lights", "land_surface_temperature", "snow_cover", "atmospheric_composition", "builtup_change", "flood_detection", "lulc"]
    assert len(P.EXAMPLES) == len(want) == 8
    for ex_text, tool in zip(P.EXAMPLES, want):
        plan = P.plan(ex_text, TODAY)
        assert plan.ok and plan.confidence == "high" and [s.tool for s in plan.steps] == [tool], (ex_text, plan.message, [s.tool for s in plan.steps])
        assert all(not s.notes or s.dates_from in ("default", "none") for s in plan.steps)          # nothing the example says is refused or flagged
