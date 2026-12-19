import json
import os
import re
import shutil
import subprocess
from pathlib import Path
import pytest

PAGE = Path("ski.html").read_text(encoding="utf8")


@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
def test_scripts_have_no_syntax_errors(tmp_path):
    (tmp_path / "page.js").write_text(max(re.findall(r"<script>(.*?)</script>", PAGE, re.S), key=len), encoding="utf8")
    for script in (tmp_path / "page.js", "features.js", "point.js", "sync.js", "snow.js", "app/sw.js"):
        done = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr


NAMES = {
    "DW9019 Olympic Valley": "Olympic Valley", "EW6216 RENO": "Reno", "N7FEQ Reno": "Reno", "AJ7E Sun Valley": "Sun Valley", "MUL1296-Woodfords": "Woodfords",
    "TAH-5201 Lake Forest": "Lake Forest", "TAH7300-DL Bliss": "DL Bliss", "TPZ1261Park Ranch": "Park Ranch", "070E17110RWS1RP1 at Dowd Junction": "Dowd Junction",
    "070W15580RWS1RHS - 0.9 mi W of CO-131": "0.9 mi W of CO-131", "NR-11P Leeburn - Pilot": "Leeburn", "WR-3 Kitchener": "Kitchener", "PEMBERTON CS": "Pemberton",
    "OTTAWA CDA RCS": "Ottawa", "PILOT MOUND (AUT)": "Pilot Mound", "Camp Creek RWIS": "Camp Creek", "SCE June Lake": "June Lake", "DW9019": "a nearby station",
    # names that only look like codes stay as they are
    "SR-224 at Meadows Drive": None, "SR904 INTERCHANGE TYLER": "Sr904 Interchange Tyler", "WY28 - South Pass": None, "111Line-Columbine Trail": None, "Garrison I-90 MP 174.4": None,
    "Top of 22 - 10,067ft": None, "Santa Rosa Route 66 Airport": None, "Quai 42": None, "HOPE AIRPORT": "Hope Airport", "Truckee-Tahoe": None, "Ward Creek #3": None, "WHISTLER - NESTERS": "Whistler - Nesters",
}


@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
def test_station_names_lose_their_codes(tmp_path):
    code = "\n".join(re.findall(r"^const (?:calm|CODES|placeName)=.*$", PAGE, re.M))
    (tmp_path / "names.js").write_text(code + f"\nprocess.stdout.write(JSON.stringify({json.dumps(list(NAMES))}.map(placeName)))", encoding="utf8")
    done = subprocess.run(["node", str(tmp_path / "names.js")], capture_output=True, text=True, encoding="utf8")
    assert done.returncode == 0, done.stderr
    assert dict(zip(NAMES, json.loads(done.stdout))) == {k: v or k for k, v in NAMES.items()}


def test_ski_passes_list_places_that_have_a_forecast():
    data = json.loads(Path("passes.json").read_text(encoding="utf8"))
    known = {a["id"] for a in json.loads(Path("resorts.json").read_text(encoding="utf8"))}
    passes = data["passes"]
    assert data["season"] in PAGE   # the About text names the season too
    assert len({p["name"] for p in passes}) == len(passes) > 30
    assert [p["name"] for p in passes if p.get("popular")][:3] == ["Epic Pass", "Ikon Pass", "Indy Pass"]
    for p in passes:
        assert len(p["areas"]) >= 2 and len(set(p["areas"])) == len(p["areas"]), p["name"]
        assert set(p["areas"]) <= known, p["name"]
        assert p["web"].startswith("https://")


@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
def test_past_snow_runs_up_to_now():
    start = 1_797_000_000_000
    hour = 3_600_000
    place = {"start": start_iso(start), "past": {"in": [1] * 8 + [0, 0, 6, 0]}, "levels": {"middle": {"best": [0, 12, 12, 12, 12]}}}
    cases = [[place, start, h] for h in (24, 48, 72)]                     # at the start of the forecast: only what fell before it
    cases += [[place, start + 6 * hour, 24], [place, start + 3 * hour, 6], [place, start + 3 * hour, 12]]
    cases += [[place, start + 30 * hour, 24]]                             # an old forecast: all of it from the forecast
    cases += [[place | {"past": {"in": {"base": [0] * 12, "middle": [2] * 12}}}, start, 24]]   # one list for each elevation
    cases += [[{k: v for k, v in place.items() if k != "past"}, start, 24]]
    done = subprocess.run(["node", "tests/run_fell.mjs", "ski.html"], input=json.dumps(cases), capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    # the sixth: half of the 6 inches in the step 12 to 6 hours before the start, then half of the first 12 forecast
    assert json.loads(done.stdout) == [6, 10, 14, 18, 6, 3 + 6, 0, 8, None]


def start_iso(ms):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(ms / 1000, timezone.utc).isoformat()
