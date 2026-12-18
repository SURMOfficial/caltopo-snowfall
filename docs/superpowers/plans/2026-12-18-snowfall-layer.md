# Snowfall Layer Implementation Plan

**Goal:** publish 3- and 7-day NBM snowfall totals as CalTopo tiles.
**Spec:** ../specs/2026-12-18-snowfall-layer-design.md
**Execution:** native, in one session, test-first.

## Global Constraints
Inches; bands as in the spec; stable URLs `tiles/{7day,3day}/{z}/{x}/{y}.png`; no personal details in the repo.

## Review Focus
- Half-uploaded run -> fall back, never sum a partial week.
- Percentile/probability or 1-hour records -> never mistaken for the 6-hour amount.
- Missing cells -> transparent, not a huge total.
- Server ignores the byte range -> error, not a bad map.
- Repo idle for 60 days -> GitHub would stop the schedule; workflow keeps itself active.

## Tasks
- [x] 1. `nbm.py`: `find_record(idx, hour) -> (start, end)`, `pick_run(now, fetch_idx) -> (run, {hour: range})`, `load_totals(run, ranges) -> ({days: inches}, crs, transform)`; tests in `tests/test_nbm.py`
- [x] 2. `tiles.py`: `classify(inches) -> uint8`, `tile_range(z)`, `render(...) -> count`; tests in `tests/test_tiles.py`
- [x] 3. `build.py` and `page.html`: write `site/`
- [x] 4. Compare with the NWS NDFD map and independent point values
- [x] 5. `.github/workflows/update.yml`: test, build, deploy to Pages
