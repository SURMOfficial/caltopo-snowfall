"""Snow depth now, from automatic mountain gauges near the ski areas (USDA NRCS, mostly SNOTEL)."""
import json
import math
import statistics
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from urllib.parse import quote

import nbm

API = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1/"
MILES = 15
MARGIN = 1000   # ft a gauge may sit below the base or above the top
FEET = 3.28084


def _get(path):
    return json.loads(nbm._get(API + quote(path, safe="?=&:,*")))   # tries four times


def stations():
    return _get("stations?stationTriplets=*:*:SNTL,*:*:SNTLT,*:*:MSNT&elements=SNWD&activeOnly=true")


def miles(place, gauge):
    x = math.radians(gauge["lon"] - place["lon"]) * math.cos(math.radians(place["lat"]))
    return 3959 * math.hypot(x, math.radians(gauge["lat"] - place["lat"]))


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
        try:
            return _get(f"data?stationTriplets={','.join(batch)}&elements=SNWD&duration=HOURLY&beginDate={begin}&endDate={end}")
        except (OSError, LookupError) as e:   # go on with the other gauges
            print(f"::warning::{len(batch)} snow gauges could not be read: {e!r}")
            return []
    out = {}
    with ThreadPoolExecutor(3) as pool:
        for part in pool.map(one, [ids[i:i + 40] for i in range(0, len(ids), 40)]):
            for s in part:
                for d in s["data"]:
                    got = latest(d["values"], offset[s["stationTriplet"]], now)
                    if got and d["stationElement"]["storedUnitCode"] == "in":
                        out.setdefault(s["stationTriplet"], got)
    return out


def current(now):
    """Every gauge outside Alaska with a recent reading."""
    found = {s["stationTriplet"]: s for s in stations() if s["stateCode"] != "AK"}
    got = readings(found, now)
    if found and not got:
        raise RuntimeError("no gauge could be read")
    return [{"name": found[t]["name"], "lat": found[t]["latitude"], "lon": found[t]["longitude"], "ft": round(found[t]["elevation"]),
             "inches": inches, "time": time} for t, (inches, time) in got.items()]


def near(place, found):
    """Up to two gauges close to the place and near its range of heights, nearest first. ski.html does the same."""
    low, high = place["base"] * FEET - MARGIN, place["top"] * FEET + MARGIN
    got = [g | {"miles": round(miles(place, g), 1)} for g in found if low <= g["ft"] <= high and miles(place, g) <= MILES]
    return sorted(got, key=lambda g: g["miles"])[:2]
