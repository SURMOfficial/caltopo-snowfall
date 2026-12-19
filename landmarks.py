"""Make landmarks/: towns and mountains, so ski.html can say where a spot is ("3 mi SW of Truckee").

Run by hand: python landmarks.py <US.zip> <CA.zip>, both from https://download.geonames.org/export/dump/ (GeoNames, CC BY 4.0).
One file for each 4 x 4 degrees: {"names": [...], "at": [lat, lon, kind, ...]} in 1/1000 degree.
Kinds: 0 mountain, 1 village, 2 town, 3 city.
"""
import io
import json
import math
import shutil
import sys
import zipfile
from pathlib import Path

SIDE = 4                  # degrees
OLD = {"PPLH", "PPLQ", "PPLW", "PPLX", "PPLCH"}   # former places, and parts of larger ones
PEAKS = {"MT", "PK", "VLC"}
APART = 0.1               # degrees; only the two highest mountains of each square this size are kept


def read(path):
    towns, peaks = [], {}
    with zipfile.ZipFile(path) as z:
        for line in io.TextIOWrapper(z.open(Path(path).stem + ".txt"), encoding="utf8"):
            f = line.rstrip("\n").split("\t")
            name, lat, lon, group, code, people, high = f[1], float(f[4]), float(f[5]), f[6], f[7], int(f[14] or 0), int(f[15] or f[16] or 0)
            if not (24 <= lat <= 74 and -180 <= lon <= -50) or "(historical)" in name:
                continue
            if group == "P" and code not in OLD and people >= 100:
                towns.append((name, lat, lon, 1 if people < 1000 else 2 if people < 20000 else 3))
            elif group == "T" and code in PEAKS:
                peaks.setdefault((math.floor(lat / APART), math.floor(lon / APART / 1.4)), []).append((high, name, lat, lon))
    return towns + [(n, a, o, 0) for p in peaks.values() for _, n, a, o in sorted(p, reverse=True)[:2]]


if __name__ == "__main__":
    out, files = Path("landmarks"), {}
    for p in sys.argv[1:]:
        for name, lat, lon, kind in read(p):
            files.setdefault((math.floor(lat / SIDE) * SIDE, math.floor(lon / SIDE) * SIDE), []).append((name, round(lat * 1000), round(lon * 1000), kind))
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    for (lat, lon), found in files.items():
        (out / f"{lat}_{lon}.json").write_text(json.dumps({"names": [f[0] for f in found], "at": [v for f in found for v in f[1:]]},
                                                          ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    (out / "index.json").write_text(json.dumps(sorted(f"{a}_{o}" for a, o in files)), encoding="utf8")
    print(sum(map(len, files.values())), "landmarks in", len(files), "files")
