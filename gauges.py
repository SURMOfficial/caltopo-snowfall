"""Snow depth now, from automatic mountain gauges near the ski areas (USDA NRCS, mostly SNOTEL)."""
import json
import math
import statistics
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

API = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/"
MILES = 15
MARGIN = 1000   # ft a gauge may sit below the base or above the top
FEET = 3.28084


def _get(path):
    with urllib.request.urlopen(API + quote(path, safe="?=&:,*"), timeout=60) as r:
        return json.load(r)


def stations():
    return _get("stations?stationTriplets=*:*:SNTL,*:*:SNTLT,*:*:MSNT&elements=SNWD&activeOnly=true")


def miles(place, station):
    x = math.radians(station["longitude"] - place["lon"]) * math.cos(math.radians(place["lat"]))
    return 3959 * math.hypot(x, math.radians(station["latitude"] - place["lat"]))


def nearby(place, found):
    """[(miles, station)] close to the ski area and near its range of heights, nearest first."""
    low, high = place["base"] * FEET - MARGIN, place["top"] * FEET + MARGIN
    near = [(miles(place, s), s) for s in found if low <= s["elevation"] <= high]
    return sorted((n for n in near if n[0] <= MILES), key=lambda n: n[0])


def latest(values, offset, now):
    """(inches, time) from hourly readings: the middle of the last six, as single readings can jump."""
    good = [(datetime.strptime(v["date"], "%Y-%m-%d %H:%M").replace(tzinfo=timezone(timedelta(hours=offset))), v["value"])
            for v in values if v.get("value") is not None and 0 <= v["value"] <= 400]
    good = sorted(g for g in good if now - timedelta(hours=48) <= g[0] <= now + timedelta(hours=1))[-6:]
    if len(good) < 3:
        return None
    return round(statistics.median(v for _, v in good)), good[-1][0].isoformat()


def readings(wanted, now):
    """{triplet: (inches, time)}"""
    ids, offset = sorted(wanted), {t: s.get("dataTimeZone") or -8 for t, s in wanted.items()}
    begin, end = ((now + timedelta(hours=h)).strftime("%Y-%m-%d %H:00") for h in (-60, 1))

    def one(batch):
        return _get(f"data?stationTriplets={','.join(batch)}&elements=SNWD&duration=HOURLY&beginDate={begin}&endDate={end}")
    out = {}
    with ThreadPoolExecutor(4) as pool:
        for part in pool.map(one, [ids[i:i + 40] for i in range(0, len(ids), 40)]):
            for s in part:
                for d in s["data"]:
                    got = latest(d["values"], offset[s["stationTriplet"]], now)
                    if got and d["stationElement"]["storedUnitCode"] == "in":
                        out.setdefault(s["stationTriplet"], got)
    return out


def depths(places, now):
    """{ski area id: up to two gauges with a recent reading, nearest first}"""
    found = stations()
    near = {p["id"]: nearby(p, found)[:4] for p in places}
    got = readings({s["stationTriplet"]: s for n in near.values() for _, s in n}, now)
    return {i: [{"name": s["name"], "ft": round(s["elevation"]), "miles": round(m, 1), "inches": got[s["stationTriplet"]][0],
                 "time": got[s["stationTriplet"]][1]} for m, s in n if s["stationTriplet"] in got][:2] for i, n in near.items()}
