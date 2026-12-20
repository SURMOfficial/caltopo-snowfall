"""What is open at the ski areas whose resorts publish it: python status.py <output file> [previous file or address]

Runs every hour (.github/workflows/status.yml). Uses only feeds and pages the resorts make public, one request each.
"""
import html
import json
import re
import sys
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path

AGENT = "caltopo-snowfall (github.com/SURMOfficial/caltopo-snowfall)"
KEEP = timedelta(hours=24)   # how long to go on showing a report that can no longer be read
NOT_RUNS = re.compile(r"snowshoe (trail|route)|snowshoeing|nordic|cross.?country|uphill|\bgates?\b", re.I)


def fetch(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": AGENT}), timeout=30) as r:
        return r.read().decode("utf8", "replace")


def number(v):
    try:
        return float(str(v).replace(",", ""))
    except ValueError:
        return None


def run_state(text):
    """open, part (some of the run, or not for everyone) or closed"""
    t = text.lower().strip()
    if t == "open":
        return "open"
    return "part" if "open" in t and not t.startswith(("closed", "not")) else "closed"


def report(groups, opened=None, runs=None, lifts=None, acres=None, reported=None):
    """groups: [(name, [(run, state)])]. Percent open is by area where the resort gives that, otherwise by number of runs."""
    groups = [{"name": n, "runs": r} for n, r in groups if r]
    listed = [s for g in groups for _, s in g["runs"]]
    runs = runs or [sum(s != "closed" for s in listed), len(listed)]
    if runs[1] < 3 or not listed:
        raise ValueError("no runs found")
    # Some resorts leave the open area at 0 all season, so it only counts when it agrees with the runs.
    by_area = acres and None not in acres and acres[1] > 0 and acres[0] <= acres[1] and (acres[0] > 0 or runs[0] == 0)
    part = acres if by_area else runs
    if opened is None:   # not stated; lifts read as closed every evening, so go by the runs
        opened = runs[0] > 0
    return {"open": opened, "percent": round(100 * part[0] / part[1]), "by": "area" if by_area else "runs", "runs": runs,
            "lifts": lifts, "acres": [round(a) for a in acres] if by_area else None, "reported": reported, "groups": groups}


def snow(depth, fell, season, reported=None):
    """What the resort says about its snow, in inches. depth: {level: amount}, where 0 means not given; it counts machine-made
    snow, so it can be more than has fallen. fell: {level: {hours: new snow}}. None if it says nothing."""
    depth = {k: round(v) for k, v in depth.items() if v and 0 < v < 600}
    kept = {}
    for level, spans in fell.items():
        most = 0   # longer times cannot have less snow than shorter ones; where they do, the resort does not keep them up
        for hours, v in sorted(spans.items()):
            if v is not None and most <= v < 200:
                most = v
                kept.setdefault(level, {})[str(hours)] = round(v)
    season = round(season) if season and 0 < season < 2000 else None
    if not (depth or season or any(v for spans in kept.values() for v in spans.values())):
        return None
    return {"depth": depth, "fell": kept, "season": season, "reported": reported}


def powder_snow(s):
    """The same from the SnowReport of mountain_powder's feed"""
    places = {"base": "BaseArea", "middle": "MidMountainArea", "upper": "SummitArea"}
    of = lambda area, key: number((s.get(area) or {}).get(key))
    try:
        when = datetime.strptime(s.get("LastUpdate") or "", "%Y-%m-%dT%H:%M:%S%z").isoformat()
    except ValueError:
        when = None
    return snow({k: of(a, "BaseIn") for k, a in places.items()}, {k: {h: of(a, f"Last{h}HoursIn") for h in (24, 48, 72)} for k, a in places.items()}, number(s.get("SeasonTotalIn")), when)


def mountain_powder(text, areas=None):
    """The feed used by Alterra's resorts. areas: only these parts of the mountain."""
    d = json.loads(text)
    s = d["SnowReport"]
    parts = [a for a in d["MountainAreas"] if a.get("TotalTrailsCount") and not NOT_RUNS.search(a["Name"]) and (not areas or a["Name"] in areas)]
    groups = [(a["Name"], [(t["Name"].strip(), run_state(t["StatusEnglish"].replace("_", " "))) for t in a["Trails"]]) for a in parts]
    opened = {"open": True, "closed": False}.get((d.get("OperatingStatus") or "").lower())
    if areas:
        runs = [sum(a[k] for a in parts) for k in ("OpenTrailsCount", "TotalTrailsCount")]
        return report(groups, opened, runs, reported=max(a["LastUpdate"] for a in parts)) | {"snow": powder_snow(s)}
    return report(groups, opened, [s["TotalOpenTrails"], s["TotalTrails"]], [s["TotalOpenLifts"], s["TotalLifts"]],
                  [number(s["OpenTerrainAcres"]), number(s["TotalTerrainAcres"])], d.get("LastUpdate")) | {"snow": powder_snow(s)}


def table(text):
    rows = [[c.strip() for c in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return [dict(zip(rows[0], r)) for r in rows[2:] if len(r) >= 3] if rows else []


def powdr(trails, lifts):
    """The plain-text tables that Copper, Eldora and others offer to automated readers."""
    groups, up = {}, [r["Status"] for r in table(lifts)]
    for r in table(trails):
        if not NOT_RUNS.search(r["Sector"]):
            groups.setdefault(r["Sector"], []).append((r["Name"], run_state(r["Status"])))
    working = sum(s == "open" for s in up)
    return report(list(groups.items()), lifts=[working, len(up)] if up else None)


def plain(fragment):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def loveland(text, side):
    groups, lifts = [], []
    for title, body in re.findall(r'<h2[^>]*tablepress-table-name[^>]*>(.*?)</h2>\s*<table(.*?)</table>', text, re.S):
        named = re.match(r"(.*?)\s*-\s*(OPEN|CLOSED)\b", plain(title), re.I)
        runs = []
        for row in re.findall(r"<tr class=\"row-\d+\">(.*?)</tr>", body, re.S):
            cell = dict(re.findall(r'<td class="column-(\d)">(.*?)</td>', row, re.S))
            icon = re.search(r"icon_(open|closed)\.png", cell.get("2", ""))
            if icon and side.lower() in plain(cell.get("5", "")).lower():
                runs.append((plain(cell["3"]), icon[1]))
        if named and runs:
            groups.append((named[1].title() if named[1].isupper() else named[1], runs))
            lifts.append(named[2].upper() == "OPEN")
    return report(groups, lifts=[sum(lifts), len(lifts)])


def homewood(text):
    groups, lifts = [], []
    for title, body in re.findall(r'class="elementor-toggle-title"[^>]*>(.*?)</a>(.*?)(?=class="elementor-toggle-title"|$)', text, re.S):
        bits = [b.strip() for b in plain(title).split("|")]
        runs = [(plain(n), s) for s, n in re.findall(
            r'data-level="[^"]*" data-status="(open|closed)">.*?<span style="display: block;[^"]*">(.*?)</span>', body, re.S)]
        if runs:
            groups.append((bits[0], runs))
    for label in ("lifts", "runs"):
        m = re.search(rf"Open {label}\s*(\d+)\s*/\s*(\d+)", plain(text), re.I)
        lifts.append([int(m[1]), int(m[2])] if m else None)
    # Snow: 12 hours, 24 hours, depth and season total, for the summit and the base
    inches = r"\s+(\d+)\s*[″\"”]" * 4
    said = {k: [int(v) for v in m.groups()] for k, word in (("upper", "Summit"), ("base", "Base"))
            if (m := re.search(r"Current Depth\s+Season Total.{0,80}?\b" + word + inches, plain(text)))}
    return report(groups, None, lifts[1], lifts[0]) | {"snow": snow({k: v[2] for k, v in said.items()}, {k: {24: v[1]} for k, v in said.items()},
                                                                   max((v[3] for v in said.values()), default=None))}


def _powder(number, page, areas=None):
    return [f"https://mtnpowder.com/feed?resortId={number}"], lambda t: mountain_powder(t, areas), page


def _powdr(name, page):
    return [f"https://api.{name}.com/api/v1/dor/agent-friendly/{k}" for k in ("trails", "lifts")], powdr, page


ALPINE = {"Summit Peak", "Scott/Lakeview Peak", "Sherwood Bowl"}
OLYMPIC = {"Palisades Peak", "Emigrant Peak", "High Camp", "Granite Peak", "Snow King Peak", "KT Peak"}
LOVELAND, PALISADES = "https://skiloveland.com/trail-lift-report/", "https://www.palisadestahoe.com/mountain-information/mountain-report"
# id in resorts.json: (addresses, reader, the resort's own conditions page)
SOURCES = {
    "f3545b1a07": (["https://skihomewood.com/snowreport/"], homewood, "https://skihomewood.com/snowreport/"),
    "1dd2321e1d": ([LOVELAND], lambda t: loveland(t, "Basin"), LOVELAND),
    "e0538ef0f9": ([LOVELAND], lambda t: loveland(t, "Valley"), LOVELAND),
    "0bab310285": _powdr("coppercolorado", "https://www.coppercolorado.com/the-mountain/trail-lift-info/winter-trail-report/"),
    "a2909bf21b": _powdr("eldora", "https://www.eldora.com/the-mountain/current-conditions/trail-lift-status/"),
    "8cbbb46cda": _powdr("snowbird", "https://www.snowbird.com/the-mountain/mountain-report/"),
    "df0ebcea3d": _powdr("mtbachelor", "https://www.mtbachelor.com/the-mountain/lift-trail-report/"),
    "98b38e9df8": _powdr("woodwardparkcity", "https://www.woodwardparkcity.com/"),
    "eac3283b22": _powder(5, "https://www.winterparkresort.com/the-mountain/mountain-report"),
    "5267096488": _powder(6, "https://www.steamboat.com/the-mountain/mountain-report"),
    "fa7bea0bfe": _powder(61, PALISADES, OLYMPIC),
    "01fc91766c": _powder(61, PALISADES, ALPINE),
    "29d4f32576": _powder(1, "https://www.stratton.com/the-mountain/mountain-report"),
    "1facaf3d92": _powder(2, "https://www.snowshoemtn.com/mountain-info/mountain-report"),
    "c5f70b639b": _powder(3, "https://www.bluemountain.ca/mountain/mountain-report"),
    "b7cad93e85": _powder(4, "https://www.tremblant.ca/mountain-village/mountain-report"),
    "b7a200210f": _powder(49, "https://www.deervalley.com/explore-the-mountain/mountain-report"),
    "78bac1237b": _powder(57, "https://www.bigbearmountainresort.com/"),
    "553e5c0881": _powder(58, "https://www.bigbearmountainresort.com/"),
    "1f94daed2b": _powder(59, "https://www.junemountain.com/"),
    "ba4944ecd2": _powder(60, "https://www.mammothmountain.com/on-the-mountain/mountain-report"),
    "b40e925163": _powder(65, "https://www.solitudemountain.com/mountain-and-village/conditions-and-maps"),
    "51088afbd7": _powder(70, "https://www.sugarbush.com/mountain/conditions"),
    "89f555b5b8": _powder(80, "https://www.crystalmountainresort.com/the-mountain/mountain-report-and-webcams"),
    "1e281ff389": _powder(93, "https://www.arapahoebasin.com/snow-report/"),
}


def collect(now, previous, read=fetch):
    """{id: report}. A source that fails keeps its last report for a day, with the time it was read."""
    urls = sorted({u for s in SOURCES.values() for u in s[0]})

    def one(url):
        try:
            return read(url)
        except Exception as e:
            return e
    with ThreadPoolExecutor(6) as pool:
        got = dict(zip(urls, pool.map(one, urls)))
    out = {}
    for area, (wanted, reader, page) in SOURCES.items():
        try:
            for u in wanted:
                if isinstance(got[u], Exception):
                    raise got[u]
            out[area] = reader(*(got[u] for u in wanted)) | {"checked": now.isoformat(timespec="seconds"), "page": page}
        except Exception as e:
            print(f"::warning::no status for {area} from {wanted[0]}: {e!r}")
            old = previous.get(area)
            fresh = old and "checked" in old and now - datetime.fromisoformat(old["checked"]) < KEEP
            out[area] = old if fresh else {"page": page}
    return out


if __name__ == "__main__":
    before = {}
    if len(sys.argv) > 2:
        try:
            before = json.loads(fetch(sys.argv[2]) if sys.argv[2].startswith("http") else Path(sys.argv[2]).read_text("utf8"))["areas"]
        except Exception as e:
            print(f"No previous status: {e!r}")
    time = datetime.now(timezone.utc)
    found = collect(time, before)
    Path(sys.argv[1]).write_text(json.dumps({"updated": time.isoformat(timespec="seconds"), "areas": found}, ensure_ascii=False, separators=(",", ":")), "utf8")
    print(f"{sum('runs' in a for a in found.values())} of {len(found)} ski areas have a status")
