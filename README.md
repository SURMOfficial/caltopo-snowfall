**Snow Stake has moved to https://snowstake.github.io/ski/ and https://github.com/snowstake/snowstake.github.io.** This copy only keeps the page that sends people from the old address to the new one, with their lists.

# Snowfall forecast layer for CalTopo

Forecast total snowfall (inches) for the next 7, 3, 2 and 1 days over the lower 48, Alaska (east of 180°), the Yukon and southern Canada (not Newfoundland), from the NWS National Blend of Models, plus ECMWF, GFS and Canada's GDPS for comparison, a mix of all four, and a 15-day outlook from the 31-run GEFS ensemble. GitHub Actions rebuilds it twice a day.

## Add it to CalTopo (Pro or higher)
1. **+ Add Layer > Custom Source**
2. Copy the URL template from this project's web page: `https://caltopo-snowfall.surmofficial.workers.dev/7day/{z}/{x}/{y}.png` (or `3day`, `2day`, `1day`, `ecmwf-7day`, `ecmwf-3day`, `gfs-7day`, `gfs-3day`, `gdps-7day`, `gdps-3day`, `mix-7day`, `mix-3day`, the same models with `2day` or `1day`, `gefs-15day`, `past-1day`, `past-2day` or `past-3day` for snow that has already fallen, or `depth` for the snow on the ground now). `https://caltopo-snowfall.surmofficial.workers.dev/runs/{z}/{x}/{y}.png` shows ski runs
3. Type **Tile**, max zoom **21**, and set it as a **transparent overlay**
4. **Save to Account**

From zoom 10 in (on fewer tiles from zoom 14), labels such as `7d 14"` show the forecast new snow at that spot (not the depth on the ground). On the snow depth layer, the number alone (`45"`) is the depth on the ground.

The web page has the legend, the forecast period and the last update time.

## Snow Stake, the ski area dashboard
https://surmofficial.github.io/caltopo-snowfall/ski/ shows 24, 48 and 72-hour, 7-day and 15-day totals at base, mid and upper mountain, and a zoomable 15-day graph, for any listed ski area. A table compares your areas, each area shows new snow by 8 AM each morning, and `gauges.py` adds snow depth now from nearby USDA NRCS mountain gauges (mostly western US).

**Regions:** `regions.json` (state and province outlines, made once by `regions.py`) lets the page put custom locations in the right group without sending them anywhere.

**Map view:** the ski page can show the list on a map over the same snowfall layers as CalTopo. `snow.js` takes them from GitHub Pages and draws the close zooms itself, so the page makes no requests to the tile Worker. The icons use the same forecasts as the table, at the chosen elevation. Choosing a place, or right-clicking (long press on touch) any spot, shows a quick forecast with a 15-day graph, and custom locations can be added there. The Worker's `?plain=1`, for tiles without numbers, is only still there for old copies of the page. The quick forecast also shows the weather now, and names a spot by its nearest landmark ("3 mi SW of Truckee"). The map fills the window, over OpenTopoMap, satellite photos (USGS in the US, EOxCloudless 2016 elsewhere) or NASA GIBS daily pictures.

**All ski areas:** both views can show every listed area. `data/table.json` (totals to day 15) and `data/lines-{model}.json` (each model's own line, for the icons) hold them all, so the page does not load hundreds of files.

**Lists:** a person can have several named lists. They are all kept in one array of texts (`listBook` in `sync.js`), so one sync code covers them and the sync Worker did not have to change. Lists can be merged, exported (GeoJSON or CSV) and imported (GeoJSON).

**Sync code:** optional, keeps a list the same on several devices without accounts. `sync.js` encrypts the list in the browser with a random 130-bit code and merges changes; `worker/sync.js` is a separate Cloudflare Worker (`caltopo-snowfall-sync`, D1 database bound as `DB`) that stores only the encrypted list under an id derived from the code.

**Time steps:** amounts are made for 6-hour steps. `timing.py` adds when the snow falls inside each one: hourly for the first 48 hours from the NBM, then 3-hourly from GFS and GDPS (to day 7) and ECMWF (to day 6). The totals of the steps do not change.

**Open terrain:** `status.py` reads what is open from the resorts that publish it in a readable form (25 ski areas) and `.github/workflows/status.yml` saves it every hour as `status.json` on the `status` branch, which the page reads. Other ski areas get a link to their website.

**Custom locations:** pick a base and a top on a map. `spots.py` publishes the data behind the forecasts in small files, and `point.js` does the same sums in the browser as `resorts.py`, each level at its own point (the middle is halfway between the two, in place and height). `tests/test_spots.py` checks that both give the same numbers. `leaflet/` is the Leaflet 1.9.4 map library (BSD-2-Clause); the map is OpenTopoMap and the heights come from the public Terrain Tiles on AWS. `resorts.json` is the list (from OpenSkiMap / OpenStreetMap, ODbL; areas without mapped elevations are left out), `resorts.py` makes the forecasts and `ski.html` is the page.

**Chosen times on the map:** `between.py` publishes running totals of the model mix at full detail, and of each single model only in a coarse form for the far zooms. Close up, `totals()` in `point.js` works a single model out from the custom location files. After day 7 the single models add what the mix adds.

**Temperature and wind:** `air.py` publishes the NWS blend's temperature, wind, gusts and cloud cover, plus the GFS's open air at fixed heights, in small files. `point.js` turns them into values at each elevation, including the direction the wind comes from. Readings from nearby stations come straight from api.weather.gov and api.weather.gc.ca.

**Alaska:** the NBM has a separate Alaska grid, which also covers the Yukon and northwestern Canada. `build.py` runs every step on both grids (`Area`) and the maps use Alaska's only where the main one has nothing, fading into it over the last 64 cells (about 100 miles) because the two often disagree (`fade` in `tiles.py`, and the same in `snow.js`). The page reads its data from `data/any/ak/`. Snow depth now (SNODAS) does not cover Alaska, though its gauges are used. The model mix was only tested against measured snow in the lower 48.

**Snow reports:** `status.py` also reads the snow depth, the last 24, 48 and 72 hours of snow and the season snowfall that the Alterra resorts and Homewood publish. A 0 depth there means not given. Depth can be more than the season's snowfall where snow is made.

**Ski runs:** `runs/` holds the downhill runs of the US and Canada from OpenSkiMap / OpenStreetMap (ODbL), made by `runs.py`. `features.js` draws them by difficulty over every base map from zoom 11. For CalTopo, `runs.publish` cuts them into files for the map squares of zoom 10 and 12 (`site/runs/`), and `worker/worker.js` draws them in the same style from zoom 10, with names from 14. Its letters (`SIGNS`) come from `worker/font.py`: run it again after `runs.py`, in case names use new ones.

**Landmarks:** `landmarks/` holds towns and mountains from GeoNames (CC BY 4.0), made once by `landmarks.py`, so spots can be named without sending them anywhere.

**App:** `app/` makes the page installable on phones and computers: a manifest, icons, and `sw.js`, which always asks the network first and keeps the last forecasts for when there is no connection.

**Map details:** `features.js` draws roads, trails, lifts and names over the satellite pictures, with MapLibre GL JS (BSD-3-Clause, loaded from jsDelivr) and OpenFreeMap's OpenStreetMap data.

## How it works
GitHub Actions builds the map images for zooms 3-9 and the forecast numbers (`values/`), and publishes them on GitHub Pages. The Cloudflare Worker in `worker/worker.js` passes through zooms 0-9 and draws closer ones from those numbers. It is deployed by hand: after changing it, paste it into the Worker's editor in the Cloudflare dashboard.

The snow depth layer is NOAA's daily SNODAS analysis (`snodas.py`). Its glacier cells, where the analysis piles up snow for years, are filled from their surroundings. The ski page splits it by elevation with a line through the depths of the cells around each ski area, whose ground heights are in `depth-heights.npz`.

Past snowfall (`past.py`) is kept in 6-hour steps for the 72 hours before the forecast starts. In the lower 48 it is NOAA's National Snowfall Analysis (NOHRSC): the daily totals, with the 6-hour maps saying when the snow fell. Elsewhere, and for hours not analyzed yet, it is the first 6 hours of each NWS blend run. For each ski area `past.lift` moves the amount of the cell to base, mid and upper mountain, with the same method as the forecast and the GFS fields of those hours. The ski page adds the forecast up to the present moment, so its totals end now, while the map's stop when the forecast starts.

The model mix and the outlook adjust for terrain with `terrain.npz` and `terrain-ak.npz`. The `backtest` and `backtest-gefs` branches hold the code that made it and tested the methods against measured snow.

## Run it yourself
`pip install -r requirements.txt`, then `python build.py`. Output goes to `site/`.

Not an official NWS product. Grid cells are about 1.5 miles wide; do not use this to judge avalanche conditions.

**Safety:** `build.py` adds a rule to both pages that lets only their own scripts run (`secure`). Scripts from elsewhere, GitHub actions and Python packages are fixed to exact versions, and each workflow job gets only the rights it needs. To update a version, change it in `requirements.txt` or the workflow and let the tests run.
