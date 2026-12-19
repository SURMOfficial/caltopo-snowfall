"""Pull one past forecast (12Z run) out of each model at the snow stations.

python backtest/extract.py 20260114 out.npz [hours,for,a,trial]
"""
import csv, json, re, sys, threading, time, urllib.error, urllib.request
from concurrent.futures import ThreadPoolExecutor
import eccodes
import numpy as np
from rasterio.io import MemoryFile
from rasterio.warp import transform

date, out = sys.argv[1:3]
HOURS = [int(h) for h in sys.argv[3].split(",")] if len(sys.argv) > 3 else list(range(6, 169, 6))
rows = list(csv.reader(open("backtest/stations.csv")))
LAT, LON = (np.array([float(r[i]) for r in rows]) for i in (1, 2))
LOCK = threading.Lock()   # eccodes is not safe across threads
NEW = date >= "20261101"


def get(url, rng=None):
    for k in range(8):
        try:
            q = urllib.request.Request(url, headers={"Range": f"bytes={rng[0]}-{rng[1]}"} if rng else {})
            return urllib.request.urlopen(q, timeout=60).read()
        except urllib.error.HTTPError as e:
            if e.code == 404: raise
        except Exception: pass
        time.sleep(2 * k + 1)
    raise RuntimeError("gave up on " + url)


def record(idx, pat):
    lines = idx.splitlines()
    for i, l in enumerate(lines):
        if re.search(pat, l): return int(l.split(":")[1]), int(lines[i + 1].split(":")[1]) - 1
    raise LookupError(pat)


def latlon(blob):
    with LOCK: return _latlon(blob)


def _latlon(blob):
    """Bilinear values at the stations from a regular lat/lon message."""
    m = eccodes.codes_new_from_message(blob)
    k = lambda n: eccodes.codes_get(m, n)
    a = eccodes.codes_get_values(m).reshape(k("Nj"), k("Ni"))
    step, lat0, lon0 = k("iDirectionIncrementInDegrees"), k("latitudeOfFirstGridPointInDegrees"), k("longitudeOfFirstGridPointInDegrees")
    if k("jScansPositively"): a, lat0 = a[::-1], k("latitudeOfLastGridPointInDegrees")
    eccodes.codes_release(m)
    y, x = (lat0 - LAT) / step, ((LON - lon0) % 360) / step
    j, i = np.floor(y).astype(int), np.floor(x).astype(int); f, g = y - j, x - i; i2 = (i + 1) % a.shape[1]
    return (a[j, i] * (1 - g) + a[j, i2] * g) * (1 - f) + (a[j + 1, i] * (1 - g) + a[j + 1, i2] * g) * f


def nbm(h):
    u = f"https://noaa-nbm-grib2-pds.s3.amazonaws.com/blend.{date}/12/core/blend.t12z.core.f{h:03d}.co.grib2"
    idx = get(u + ".idx").decode(); res = []
    for pat in (f":ASNOW:surface:{h-6}-{h} hour acc fcst:$", f":SNOWLR:surface:{h} hour fcst:$"):
        with MemoryFile(get(u, record(idx, pat))) as mem, mem.open() as d:
            xs, ys = transform("EPSG:4326", d.crs, LON.tolist(), LAT.tolist()); t = d.transform
            c = ((np.array(xs) - t.c) / t.a).astype(int); r = ((np.array(ys) - t.f) / t.e).astype(int)
            ok = (c >= 0) & (c < d.width) & (r >= 0) & (r < d.height)
            v = np.full(len(LAT), np.nan); v[ok] = d.read(1, masked=True).filled(np.nan)[r[ok], c[ok]]; res.append(v)
    return {"nbm_in": res[0] * 39.3701, "slr": res[1]}


def gfs(h):
    u = f"https://noaa-gfs-bdp-pds.s3.amazonaws.com/gfs.{date}/12/atmos/gfs.t12z.pgrb2.0p25.f{h:03d}"
    idx = get(u + ".idx").decode(); f = lambda p: latlon(get(u, record(idx, p)))
    r = {"gfs_t": f(":TMP:2 m above ground:")}
    if h:
        r["gfs_tp"] = f(f":APCP:surface:{h-6}-{h} hour acc fcst:"); r["gfs_sf"] = r["gfs_tp"] * f(f":CSNOW:surface:{h-6}-{h} hour ave fcst:")
    return r


def ecmwf(h):
    g = "0p1" if NEW else "0p25"
    u = f"https://storage.googleapis.com/ecmwf-open-data/{date}/12z/ifs/{g}/oper/{date}120000-{h}h-oper-fc" + ("-sfc" if NEW else "")
    recs = {r["param"]: r for r in map(json.loads, get(u + ".index").decode().splitlines()) if r["levtype"] == "sfc"}
    f = lambda p: latlon(get(u + ".grib2", (recs[p]["_offset"], recs[p]["_offset"] + recs[p]["_length"] - 1)))
    r = {"ecmwf_t": f("2t")}
    if h: r["ecmwf_tp"], r["ecmwf_sf"] = f("tp") * 1000, f("sf") * 1000   # still totals since the start
    return r


def gdps(h):
    f = lambda v: latlon(get(f"https://dd.weather.gc.ca/{date}/WXO-DD/model_gdps/15km/12/{h:03d}/{date}T12Z_MSC_GDPS_{v}_LatLon0.15_PT{h:03d}H.grib2"))
    r = {"gdps_t": f("AirTemp_AGL-2m")}
    if h: r["gdps_tp"], r["gdps_sf"] = f("Precip-Accum6h_Sfc"), f("Snow-Accum6h_Sfc")
    return r


MEMBERS = ["gec00"] + [f"gep{i:02d}" for i in range(1, 31)]
LONG = [int(h) for h in sys.argv[3].split(",")] if len(sys.argv) > 3 else list(range(6, 361, 6))


def member(j):
    m, h = j
    u = f"https://noaa-gefs-pds.s3.amazonaws.com/gefs.{date}/12/atmos/pgrb2ap5/{m}.t12z.pgrb2a.0p50.f{h:03d}"
    idx = get(u + ".idx").decode(); f = lambda p: latlon(get(u, record(idx + "x:999999999:", p)))
    return f(f":APCP:surface:{h-6}-{h} hour acc fcst:") * f(f":CSNOW:surface:{h-6}-{h} hour ave fcst:")


jobs = [(m, h) for m in MEMBERS for h in LONG]
total = np.zeros((31, len(LAT)), "float32"); steps = np.zeros((len(LONG), len(LAT)), "float32")
with ThreadPoolExecutor(24) as pool:
    for (m, h), v in zip(jobs, pool.map(member, jobs)):
        total[MEMBERS.index(m)] += v; steps[LONG.index(h)] += v / 31
with ThreadPoolExecutor(6) as pool: slr = np.stack([r["slr"] for r in pool.map(nbm, [h for h in LONG if h <= 264])])
np.savez_compressed(out, total=total, steps=steps, slr=slr.astype("float32"))
print("mean", total.mean(), "max", total.max(), "sum check", abs(total.mean(0) - steps.sum(0)).max())
