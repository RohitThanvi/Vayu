# Vayu agent (chat that plans and runs tools)

Status: backend (phases 0-1) and the chat screen with map-only view and downloads (phases 2-3) are built and mock-tested; the extend-to-a-larger-area follow-up (phase 4) and the live checks (phase 5) are not done. The chat UI was also checked in a real browser (Chromium, desktop and phone widths) with the server replies stubbed. **Nothing here has run against live Earth Engine or live Nominatim** (the dev sandbox cannot reach them). See "Live checks".

## What it does
A person types a request ("deforestation in Chennai and built-up change in Madurai since 2018"). The agent turns it into a plan, shows what it understood (places, boundaries, period, time estimate), runs the steps **one after another**, streams each result, and ends with a summary. The person never picks a tool or draws an area.

```
text -> planner (deterministic router; LLM only for what it cannot resolve) -> plan preview
     -> area resolver (OpenStreetMap boundary, one place at a time, no Earth Engine)
     -> go-ahead if needed -> serial Earth Engine queue -> cards + summary (SSE) -> map layer on demand
```

## Decisions (Rohit) and assumptions (mine - change them if wrong)
- Entry: circular Vayu-logo button, top centre above the location search; opens a full-screen Claude-style chat with a back button to the terminal. Results stay in the chat. A map result opens a map-only view (no tier panels). File downloads are offered as buttons in the chat. *(decided)*
- Area rule: a place name means the place as generally known ("Chennai" = the city only). The answer states the boundary used (name, OpenStreetMap object, km2); extend-to-larger-area is a follow-up (phase 4, not built). *(decided)*
- Tools now (20): forest loss, built-up change, vegetation change, surface-water change, flood extent (radar), burned area, land surface temperature, night-time lights, snow cover, radar backscatter, air column (NO2/SO2/CO/aerosol), terrain, land cover (WorldCover 2021), land cover in a period (Dynamic World), water permanence (JRC history), water colour (turbidity/chlorophyll proxies), ocean colour and temperature, one index value (NDVI, NDWI...), one index month by month, change in an index between two years.
  - The first seven wrap the nine-metric functions in `gee_client.py`; the other thirteen wrap Spectra tools (`source="spectra"` in the registry; `services/agent/spectra_tools.py` holds what each result may say). Terrain, land cover and water permanence have no time period (`static`); the three index tools read an index name from the request (NDVI if none).
  - Several Spectra functions turn a missing statistic into 0. Their interpreters check the coverage fields first (clear-view share, scene count, valid pixels) and answer "insufficient" instead of reporting a zero.
  - Not included, and why: supervised classification and accuracy assessment (need the user's own sample points); soil moisture (data coarser than a city); spectral composites (pictures: the Image Lab); time-lapse (frames); burn severity and flood mapping (need a before and an after period; the fire and flood tools answer "was there one"); GEDI forest structure and the vegetation drought index (their outputs still to be checked); the old drought index (the v1 NDDI is being replaced, see the v2 audit).
  - None of the Spectra-sourced tools has a map button yet: the Spectra functions return expiring tile URLs and no Earth Engine image to re-draw from.
- A plan whose estimated time is over 30 s, or that was interpreted by the LLM, or has an ambiguous/point-only/large place, asks for a go-ahead first. *(assumed; recommended default)* The per-tool seconds are ESTIMATES (nothing was timed live).
- No PDF report yet: downloads are the numbers (CSV) and the boundary (GeoJSON), made in the browser. *(assumed)*

## Honesty rules (all tested)
- The summary is assembled from each tool's verdict, not written by a model, so it cannot contain a number or a cause the tools did not return. No tool text states a cause.
- Each tool says what it measures and what it cannot claim. A tool that does not suit the area says so (e.g. no forest in 2000 -> "not applicable"); too little data -> "insufficient". A missing value is never shown as 0; "no flood found" is never "dry"; "no water seen" is never "no water".
- A window a tool cannot run (e.g. built-up change needs at least 2 years) is reported, not silently changed.
- A failed step is reported and the plan continues. Results are "as good as the underlying product and not field-validated" (footer on every run).
- Unplannable request -> a reason and examples, never an invented plan. LLM output is accepted only as JSON that passes the same validation (known tool ids, a real place, valid dates, at most 6 steps).

## Places (services/agent/area.py)
Nominatim (OpenStreetMap), checked against its docs: `format=jsonv2`, `polygon_geojson=1`, `addressdetails=1`, `limit=5`, `countrycodes` (default `in`, retried without it for a place outside India), jsonv2 fields `category/type/display_name/osm_type/osm_id/address/geojson`. Policy followed: at most 1 request/second process-wide (1.1 s spacing), identifying User-Agent, cached results (30 days), "(c) OpenStreetMap contributors" attribution, base URL switchable with `NOMINATIM_BASE_URL`.
- Only `boundary`/`place` objects count. A polygon beats a point. A point-only place becomes a clearly labelled 2 km circle ("NOT the place's boundary").
- Same name with different state/country -> flagged ambiguous with the alternatives listed, and the plan asks for a go-ahead; the person settles it with a state name or OSM reference.
- Cap 5,000 km2 (ESTIMATE) per analysis; above 1,000 km2 a "coarser sampling" note is added. Polygons are simplified (Douglas-Peucker) to at most 2,000 points, refusing if the area would change by more than 2 % (ESTIMATE).
- There is no precomputed city table: I cannot fetch real boundaries here, and inventing polygons is not acceptable. Resolved boundaries are cached instead.

## Earth Engine queue (services/agent/executor.py)
One process-wide FIFO queue, concurrency 1 (`AGENT_EE_CONCURRENCY`), shared by all users of the agent. Geocoding and planning never wait behind it. **The other endpoints (/query, Crops, Spectra, Image Lab) are not behind this queue**, so it bounds the agent's own load only. Per client: one active run, 30 steps per hour (ESTIMATE). Identical steps in a plan run once; results (metrics only) are cached for 7 days keyed by tool + boundary hash + dates + day. Cancel works between steps (a running Earth Engine call cannot be interrupted). Map tile URLs expire, so none is stored: `/agent/layer` builds a fresh one from the run's kept image, or recomputes through the queue.

## API (`/api/v1/agent/...`)
`GET /tools` - `POST /plan {text, choices}` - `POST /run {plan_id}` (server-sent events: start, step_start, step_result | step_error, done, refused) - `POST /cancel {run_id}` - `POST /layer {run_id, index}`. The run uses the plan the server stored, never geometry sent back by the browser.

## Live checks still to do (with Earth Engine credentials and network)
1. Each of the 7 `compute_*` functions on a real city boundary: runtime (replace the ESTIMATE seconds), metric key names, behaviour at 1,000-5,000 km2.
2. Nominatim: what "Chennai", "Madurai", "Aurangabad", "Jaipur" really return (boundary level, ambiguity, polygon size) - the area rule depends on it.
3. `getMapId` on the masked loss images; tile rendering over a city outline.
4. Whether restricted-mode Earth Engine really tolerates concurrency 2.
5. Validation of each tool against real reports; no accuracy may be claimed until then.

## Look

The look follows the Vayu agent demo video. Pure black ground with a faint grey world behind the opening screen only. Playfair Display (serif: headlines, tool names, the big result line) with DM Sans (everything else); both come from the same Google Fonts link as the rest of the app and fall back to system faces offline. Champagne gold (the Vayu mark) for brand, the send key, step marks and pill outlines. What the agent says about itself ("What I understood", "What I executed", the closing summary) sits on grey glass cards with a thin gold edge; each result is an ivory paper sheet (its own colour variables, so everything inside reads dark on light) with the headline centred and one row per number. The user's own message is a cream bubble; Run, Stop, Open map and the downloads are pills; the composer is dark glass with a gold send key. The map-only view uses frosted light chips (title, and a legend with an Opacity slider that can be closed and reopened). The opening globe uses the repo's real night-lights texture (`public/earth/earth_lights_2048.png`, slowly turning), two orbits and the Vayu mark; the faint world is `earth_atmos_2048.jpg` in greyscale. Not taken from the video on purpose: the marketing captions ("Evidence, not guesses.", "ASK. VERIFY. DECIDE.") and "Sample data shown for illustration", because they are claims or demo labels, not UI. All other motion answers an action, and everything stops under `prefers-reduced-motion`. The styles live in `frontend/src/components/AgentUi.jsx` (one stylesheet added to `<head>` once, classes prefixed `vg-`). Checked in real Chromium at phone size with the real fonts and the test fixtures; not yet seen on a real phone.

## When a place cannot be used
If no place in a request can be used, the chat says so and lists each place's own reason (for example the place-name service being busy or blocked, or a boundary above the 5,000 km2 limit). The server also logs a warning for every failed geocoder call (HTTP status and the first 160 characters of its reply, or the kind of network error) and for every place it could not use, so the cause can be read in the Render logs. The cause of a failure seen in use is only known once its message or log line has been read; it is not guessed here.

## A first match that is too large
OpenStreetMap often ranks a district-sized boundary first for a city name (seen in use: "Pune" matched a boundary of about 15,698 km2, over the 5,000 km2 limit). The resolver now looks at the other matches in the same reply. A boundary with the same name that fits the limit is used instead; the plan says so (a note on the area and a reason that needs the person to press Run). Matches with a different name are only suggested in the error message (name and area, at most three), never used automatically. Only real polygons of boundary or place kind inside the limit count. If nothing fits, the message says which boundary matched and that a smaller area must be named. Whether a given city has such a same-name boundary in OpenStreetMap is not known from here; tests use made-up shapes and prove only this selection logic.
