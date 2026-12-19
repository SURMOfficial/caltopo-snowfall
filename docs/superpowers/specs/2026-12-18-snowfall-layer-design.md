# Snowfall forecast layer for CalTopo

**Why:** see where the most snow is forecast over the next week, on a CalTopo map.

**Behavior**
- Two transparent overlays of the lower 48 and southern Canada (as far as the NBM grid reaches): 7-day (main) and 3-day total snowfall, in inches.
- Source: NWS National Blend of Models (NBM), deterministic 6-hour ASNOW, summed from the run time.
- No color below 0.1". Bands start at 0.1, 1, 2, 4, 6, 8, 12, 18, 24, 36, 48, 72, 100.
- Rebuilt twice a day on GitHub Actions, served from GitHub Pages at a fixed URL.
- A page shows the legend, forecast period, update time and the CalTopo link.
- If a run is incomplete, use the previous one. If none is usable, fail and leave the old map up.

**Not included:** Alaska/Hawaii, daily breakdowns, observed snow, avalanche guidance.

**Approaches**
1. Link the NWS map directly: stops at ~72 h and the link's date expires silently.
2. Add the WPC day 4-7 outlook: probabilities, no weekly total.
3. **Chosen by the user:** build totals from raw NBM data, hosted on GitHub.

**Builder's calls:** Python with rasterio; pre-drawn 256 px tiles, zooms 3-12 (data cells are ~2.5 km, but CalTopo's Max Zoom menu starts at 12 and it only enlarges tiles past that). Zooms 10-12 skip blank tiles and open ocean. Zoom 13 would add over 2 million files, too many for GitHub Pages.

**Addition: drawing tiles on request (chosen by the user)**
CalTopo's server enlarges tiles past Max Zoom, and the closest zoom (21) appears to fail because 9 levels past zoom 12 is less than one source pixel. `worker/worker.js` is a Cloudflare Worker that passes zooms 0-9 through from GitHub Pages and draws the rest from `values/`, so Max Zoom can be 21. An outage returns an error, never a snow-free map.

**Addition: more models (chosen by the user)**
ECMWF 0.1 degree, GFS 0.25 degree and GDPS 0.15 degree, each as 3- and 7-day layers. They give snow water; depth uses the NBM's SNOWLR at the same valid time, limited to 5-25, or 10 where the NBM has none. GFS water is 6-hour precipitation times the share of that time it falls as snow. If a model has no complete run in 36 hours it is left out, and the Worker answers 503 for it. GitHub no longer stores zooms 10-12; the Worker draws them.

**Addition: model mix and 15-day outlook (chosen by the user)**
Mix: half NBM, half the mean of the terrain-adjusted ECMWF, GFS and GDPS; labels add the lowest and highest of the four. Chosen after scoring 20 weeks of last winter plus recent weeks against GHCN and SNOTEL: the terrain step helped the plain average almost everywhere, the average alone was worse than the NBM at stations, and the half-and-half was about 6% better at mountain gauges and level elsewhere. Needs at least two models, or it is left out.
Outlook: mean of 31 GEFS runs to day 15 with the precipitation-slope factor; labels add the 10th and 90th percentiles. Snow ratios come from the NBM to day 11, then hold its last value.

**Addition: ski area dashboard (asked for by the user)**
Totals for 24, 48, 72 hours and 7 days at base, middle and upper elevation, and a zoomable 15-day cumulative graph. Days 1-7 are the model mix moved to each height: temperature by 6.5 K/km, precipitation by how normal winter precipitation grows with height nearby. At SNOTEL gauges 100+ m from their map cell this cut typical misses 3-4% below the cell, and removed most of the low bias above it without reducing misses. After day 7 the line adds the GEFS average; the range combines the spread between models with the 10-90% of the runs. The browser keeps the chosen areas; totals count from the time of viewing.

**Addition: custom locations (asked for by the user)**
A map window where the user picks a base and a top; middle is the height halfway between. The card then shows the same things as a ski area. Considered: making forecasts on the server for a list of saved spots (needs somewhere to send them, and a wait of up to 12 hours), and a third-party forecast service (different numbers from the ski areas). Chosen: publish the inputs cut into map squares, and compute in the browser. Nothing about a spot is sent to this site; the map and height images come from OpenTopoMap and AWS, which see the area viewed.

**Addition: snow depth now (asked for by the user)**
Layer `depth`: snow on the ground from NOAA's daily SNODAS, unmasked version (about 24-54N, 1 km), same colors, zooms and labels (`45"`, no name) as the forecasts. Cells still snow-covered on 25 August are glaciers where the analysis piles up snow without end; they are filled from their surroundings. Up to 4 days old is accepted, otherwise the layer is left out and returns an error. Checked 18 December 2026: median miss 2.7 in at 870 US gauges, 3.9 in at 87 in British Columbia (not independent: gauges feed into SNODAS).
