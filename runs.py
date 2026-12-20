"""Make runs/: downhill ski runs for the maps on the ski page (features.js draws them).

Run by hand: python runs.py <runs.geojson>, from https://tiles.openskimap.org/geojson/runs.geojson
(OpenSkiMap, © OpenStreetMap contributors, ODbL). One file for each 0.5 x 0.5 degrees:
[[name, difficulty, area?, [lon, lat, change in lon, change in lat, ...]], ...] in 1/100000 degree.
"""
import json
import math
import shutil
import sys
from collections import Counter
from pathlib import Path

SIDE = 0.5
CLOSE = 4e-5     # degrees, about 4 m: how far a line may be moved to need fewer points
LEVELS = {"novice": 0, "easy": 0, "intermediate": 1, "advanced": 2, "expert": 3, "extreme": 3, "freeride": 3}   # others: 4


def simplify(p, close=CLOSE):
    """Douglas-Peucker"""
    keep, todo, wide = {0, len(p) - 1}, [(0, len(p) - 1)], math.cos(math.radians(p[0][1]))
    while todo:
        a, b = todo.pop()
        (ax, ay), (bx, by) = p[a][:2], p[b][:2]
        dx, dy = (bx - ax) * wide, by - ay
        far, at = 0, None
        for i in range(a + 1, b):
            x, y = (p[i][0] - ax) * wide, p[i][1] - ay
            t = max(0, min(1, (x * dx + y * dy) / (dx * dx + dy * dy))) if dx or dy else 0
            d = math.hypot(x - t * dx, y - t * dy)
            if d > far:
                far, at = d, i
        if at is not None and far > close:
            keep.add(at)
            todo += [(a, at), (at, b)]
    return [p[i] for i in sorted(keep)]


def flat(points):
    out, last = [], (0, 0)
    for x, y, *_ in points:
        x, y = round(x * 1e5), round(y * 1e5)
        out += [x - last[0], y - last[1]]
        last = x, y
    return out


def read(path):
    with open(path, encoding="utf8") as f:
        for line in f:
            line = line.strip().rstrip(",")
            if not line.startswith('{"') or '"downhill"' not in line:
                continue
            try:
                r = json.loads(line)
            except ValueError:   # the first or last line
                continue
            g, p = r.get("geometry"), r.get("properties", {})
            if not g or "downhill" not in p.get("uses", []) or p.get("status", "operating") != "operating":
                continue
            parts = {"LineString": lambda c: [c], "MultiLineString": list, "Polygon": lambda c: c[:1], "MultiPolygon": lambda c: [q[0] for q in c]}.get(g["type"])
            for part in parts(g["coordinates"]) if parts else []:
                lon, lat = part[0][:2]
                if -180 <= lon <= -50 and 24 <= lat <= 72 and len(part) > 1:
                    yield p.get("name") or "", LEVELS.get(p.get("difficulty"), 4), int("Polygon" in g["type"]), part


def unflat(flat_):
    x = y = 0
    out = []
    for a, b in zip(flat_[::2], flat_[1::2]):
        x, y = x + a, y + b
        out.append((x / 1e5, y / 1e5))
    return out


def squares(points, z, margin):
    """The map tiles at zoom z that a line comes within `margin` tiles of"""
    n, found = 2 ** z, set()
    q = [((x + 180) / 360 * n, (1 - math.asinh(math.tan(math.radians(y))) / math.pi) / 2 * n) for x, y in points]
    for (a, b), (c, d) in zip(q, q[1:]):
        steps = max(1, math.ceil(max(abs(c - a), abs(d - b)) * 8))
        for k in range(steps + 1):
            x, y = a + (c - a) * k / steps, b + (d - b) * k / steps
            found |= {(i, j) for i in range(math.floor(x - margin), math.floor(x + margin) + 1)
                      for j in range(math.floor(y - margin), math.floor(y + margin) + 1)}
    return found


def publish(out, folder="runs"):
    """The runs cut up for the tile Worker (worker/worker.js): out/<zoom>/<x>/<y>.json, simpler and without names at zoom 10.

    Longest first, so that every tile agrees on which of two crowded names to keep."""
    all_ = []
    for f in Path(folder).glob("*_*.json"):
        for name, level, area, packed in json.loads(f.read_text(encoding="utf8")):
            p = unflat(packed)
            wide = math.cos(math.radians(p[0][1]))
            all_.append((-sum(math.hypot((c - a) * wide, d - b) for (a, b), (c, d) in zip(p, p[1:])), name, level, area, packed, p))
    count = 0
    for z, margin in ((10, .05), (12, .3)):   # names reach into the tiles beside them
        tiles = {}
        for _, name, level, area, packed, p in sorted(all_):
            run = [name, level, area, packed] if z == 12 else ["", level, area, flat(simplify(p, 3e-4))]
            for t in squares(p, z, margin):
                tiles.setdefault(t, []).append(run)
        for (x, y), found in tiles.items():
            d = Path(out) / str(z) / str(x)
            d.mkdir(parents=True, exist_ok=True)
            (d / f"{y}.json").write_text(json.dumps(found, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
        count += len(tiles)
    (Path(out) / "ok").write_text("ok")   # so that a missing file means no runs there
    return count


if __name__ == "__main__":
    files, count = {}, Counter()
    for name, level, area, part in read(sys.argv[1]):
        middle = part[len(part) // 2]
        files.setdefault((math.floor(middle[1] / SIDE), math.floor(middle[0] / SIDE)), []).append([name, level, area, flat(simplify(part))])
        count[level, area] += 1
    if not files:
        sys.exit("no runs found")
    out = Path("runs")
    shutil.rmtree(out, ignore_errors=True)
    out.mkdir()
    for (j, i), found in files.items():
        (out / f"{j}_{i}.json").write_text(json.dumps(found, ensure_ascii=False, separators=(",", ":")), encoding="utf8")
    (out / "index.json").write_text(json.dumps(sorted(f"{j}_{i}" for j, i in files)), encoding="utf8")
    print(dict(count), len(files), "files")
