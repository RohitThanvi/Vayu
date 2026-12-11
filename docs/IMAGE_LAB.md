# Image Lab (Spectra tab, right panel)

Lets a user explore Sentinel-2 imagery instead of only receiving a picture: choose bands, stretch the contrast against the real histogram, compute
indices or band math, read pixel spectra, and export. Sentinel-2 SR Harmonized only (`COPERNICUS/S2_SR_HARMONIZED`, B1-B12 without B10, reflectance = DN/10000).
No Landsat yet (its band centres have not been checked against the catalogue). **No hyperspectral data**: the Earth Engine catalogue's hyperspectral
datasets are the archived EO-1 Hyperion preview (2001-2017) and US-only NEON airborne data, so there is nothing current over India to show.

**Status: mock-tested only.** Earth Engine is not reachable from the development sandbox. The backend is tested against a numpy-backed stand-in that applies
the same arithmetic and masks (`backend/tests/image_lab_fakes.py`); nothing has run against live Earth Engine. Before relying on it, run it live (see "Live checks").

## What the panel does
- **Source**: date window (median composite, <= 366 days) or one scene; cloud/shadow/cirrus mask (SCL) on or off.
- **Layer**: colour composite (any three bands; the standard presets come from `SPECTRAL_COMPOSITES`), single band + colour ramp, or an index / band-math expression
  (the 11 Spectra indices are presets, written as expressions and tested equal to their published formulas).
- **Contrast stretch**: percentile clip (1-99, 2-98, 5-95), full range, mean +- 2 sd, fixed (reflectance 0-0.3, or the index's own range), manual. Histogram with
  draggable min/max handles, typed limits, gamma 0.1-5. Stretch/gamma/ramp changes redraw the map (one request after the drag is released) without new statistics.
- **Display (instant)**: opacity, brightness, contrast, saturation as a CSS filter on the layer. Display only: never in statistics or exports.
- **Inspect**: click the map for all 12 band values + spectral signature; up to 4 points plus the area mean.
- **Export**: GeoTIFF of raw (unstretched) values; PNG of the picture as displayed (not georeferenced).
- **Layout**: left panel, right panel and the Spectra bottom bar are resizable (drag, arrow keys, double-click resets); sizes are remembered in `localStorage`.

## Gamma
`display = ((value - min) / (max - min)) ^ (1 / gamma)` after clipping to min..max: gamma > 1 brightens the dark values, gamma < 1 darkens them. It is applied by us
(`image_lab._styled`) to colour composites and palette layers alike; Earth Engine's own `gamma` option is never sent. Reason (found live): Earth Engine refuses a gamma together
with a colour palette ("Image.visualize: Cannot provide both a gamma function and a fixed color palette"), and its documentation does not say which way its gamma works.
The test fake (`image_lab_fakes._check_vis`) now raises on that combination so the mistake cannot pass tests again.

## Speed ("Working..." on Show on map)
Show on map draws the picture first: when a fixed range is known (reflectance 0-0.3, or an index's own range) the tiles are requested at once with it, then the
statistics arrive (histogram, and the percentile stretch if that method is chosen) and the picture is redrawn only if the method needs them. A custom expression has
no fixed range, so it reads the statistics first. A fixed or manual stretch is drawn once. If the statistics fail the preview stays, with a message.
Earth Engine round trips: the scene count is cached per area + window for 10 minutes (zero is never cached); statistics are one request for the numbers plus ONE for all
histograms (was up to three) at 30 m (`STATS_SCALE_M`, an ESTIMATE: a speed/precision trade-off, not measured). Tile loading after the layer appears is Earth Engine's own cost.
Timings have NOT been measured (Earth Engine is not reachable from the sandbox): the round-trip counts are asserted in tests, the seconds saved are not.

## Honesty rules (tested)
A stretch changes how values are drawn, never the values. A pixel with no defined value (zero denominator, sqrt of a negative, log of <= 0, fractional power of a
negative) is **masked**, not 0. A missing statistic is `null`, not 0. A masked band is a gap in the spectrum line. The tool makes no claim about what a colour means.

## Band-math grammar
Bands `B1..B9, B8A, B11, B12` (case-insensitive), numbers, `+ - * / ^` (also `**`), parentheses, `sqrt abs log exp min max`. Parsed by our own parser
(`image_lab_math.py`); nothing typed is eval'd or sent to Earth Engine as text. Limits: 200 characters, 60 terms, 16 levels.

## API (`/api/v1/image-lab/*`)
`GET catalog`, `POST expression/check`, `scenes`, `render` (tile URL), `stats` (statistics, suggested stretches, histogram), `spectrum` (point or area), `export`.
Synchronous request/response; render and export are not cached (tile/download URLs are short-lived), stats/scenes/spectrum use the exact-match cache.

## Live checks still to do
1. `stats`: the percentile output keys (`<ch>_p<N>`) and the `fixedHistogram` return shape (`[[bucket_start, count], ...]`; parsed defensively, an unexpected shape gives "histogram unavailable").
2. `render`: tiles draw for rgb / single / expression; `getMapId` accepts the `min`/`max`/`gamma` lists.
3. `spectrum`: point lat/lon order and the 10 m grid read; `export`: GeoTIFF and PNG sizes.
4. Large AOIs: sampling note and time.

## Tests
`backend/tests/test_image_lab_math.py`, `test_image_lab.py` (+ `image_lab_fakes.py`); `frontend/ui-tests/imagelab.test.jsx` with
`fixtures/image_lab.json` generated from the real backend code by `backend/scripts/make_image_lab_fixture.py`. All were mutation-checked.
