# Snowfall forecast layer for CalTopo

Forecast total snowfall (inches) for the next 7 days and 3 days over the lower 48 and southern Canada (to about 53-57N, not Newfoundland), from the NWS National Blend of Models. GitHub Actions rebuilds it twice a day.

## Add it to CalTopo (Pro or higher)
1. **+ Add Layer > Custom Source**
2. Copy the URL template from this project's web page: `https://<user>.github.io/<repo>/tiles/7day/{z}/{x}/{y}.png` (or `3day`)
3. Type **Tile**, max zoom **12**, and set it as a **transparent overlay**
4. **Save to Account**

The web page has the legend, the forecast period and the last update time.

## Run it yourself
`pip install -r requirements.txt`, then `python build.py`. Output goes to `site/`.

Not an official NWS product. Grid cells are about 1.5 miles wide; do not use this to judge avalanche conditions.
