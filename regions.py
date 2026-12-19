"""Make regions.json: state and province outlines, so ski.html can tell which one a custom location is in.

Run by hand (python regions.py, or with the codes to redo, such as AK YT); boundaries hardly ever change.
Sources: US Census Bureau TIGERweb (public domain); Statistics Canada 2021 digital boundary files
(Open Government Licence - Canada).
"""
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode

import nbm

US = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/State_County/MapServer/0/query?"
CANADA = "https://geo.statcan.gc.ca/geo_wa/rest/services/2021/Digital_boundary_files/MapServer/0/query?"
STATES = ("AK AL AZ AR CA CO CT DE DC FL GA ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH NJ NM NY NC ND OH OK OR PA "
          "RI SC SD TN TX UT VT VA WA WV WI WY").split()
PROVINCES = {"NL": 10, "PE": 11, "NS": 12, "NB": 13, "QC": 24, "ON": 35, "MB": 46, "SK": 47, "AB": 48, "BC": 59, "YT": 60, "NT": 61}
SMALLEST = 0.0002  # square degrees, about 2 km2; smaller islands are left out
NORTH = 58
FAR_NORTH = {"AK": 72, "YT": 72, "NT": 72, "BC": 72}
COARSE = {"AK", "YT", "NT"}   # about 1 km instead of 100 m


def outline(base, where, code):
    """Rings as [lon, lat, change in lon, change in lat, ...] in 1/10000 degree."""
    limit = FAR_NORTH.get(code, NORTH) * 1e4
    data = json.loads(nbm._get(base + urlencode({
        "where": where, "returnGeometry": "true", "outSR": 4326, "maxAllowableOffset": 0.01 if code in COARSE else 0.001, "geometryPrecision": 4, "f": "geojson"})))
    rings = []
    for f in data["features"]:
        g = f["geometry"]
        for polygon in [g["coordinates"]] if g["type"] == "Polygon" else g["coordinates"]:
            for ring in polygon:
                p = [(round(x * 1e4), round(y * 1e4)) for x, y in ring]
                area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:]))) / 2e8
                if area < (0.002 if code in COARSE else SMALLEST) or min(y for _, y in p) > limit:
                    continue
                flat, last = [], (0, 0)
                for x, y in p[:-1]:
                    if y > limit and flat and last[1] > limit:   # detail this far north is never used
                        if abs(x - last[0]) + abs(y - last[1]) < 5000:
                            continue
                    flat += [x - last[0], y - last[1]]
                    last = (x, y)
                rings.append(flat)
    if not rings:
        raise RuntimeError(f"nothing for {where}")
    return rings


if __name__ == "__main__":
    jobs = {s: (US, f"STUSAB='{s}'") for s in STATES} | {p: (CANADA, f"PRUID='{n}'") for p, n in PROVINCES.items()}
    found, wanted = {}, sys.argv[1:] or list(jobs)
    if sys.argv[1:]:
        with open("regions.json", encoding="utf8") as f:
            found = json.load(f)
    with ThreadPoolExecutor(4) as pool:
        found |= zip(wanted, pool.map(lambda c: outline(*jobs[c], c), wanted))
    with open("regions.json", "w", encoding="utf8", newline="\n") as f:
        json.dump(found, f, separators=(",", ":"))
