import json
import threading
import time
from datetime import datetime, timedelta, timezone
import numpy as np
import pytest
import models

NOW = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)

def test_snow_ratio_keeps_sane_values_and_fills_gaps():
    assert models.snow_ratio([0, np.nan, 0.2, 5, 14, 60]).tolist() == [10, 10, 5, 5, 14, 25]

FLAT = np.ones((1, 2), "float32")

def test_totals_turn_water_into_depth():
    steps = {h: {"snow": np.array([[2.54, -0.01]]), "precip": np.array([[2.54, 0]]), "temp": FLAT * 260} for h in models.HOURS}
    ratios = {h: FLAT * 10 for h in models.HOURS}
    plain, adjusted = models.depth_totals(steps, ratios, lambda f: f, FLAT * 1.5, FLAT * 0)
    assert plain[3][0] == pytest.approx([12, 0]) and plain[7][0] == pytest.approx([28, 0])
    assert adjusted[3][0] == pytest.approx([18, 0]) and adjusted[7][0] == pytest.approx([42, 0])

def test_totals_of_an_older_run_start_with_the_blend():
    run = datetime(2026, 12, 18, 0, tzinfo=timezone.utc)
    assert models.skip(run, run + timedelta(hours=12), 192) == 12
    assert models.skip(run, run + timedelta(hours=12), 174) == 6      # no further than the data goes
    assert models.skip(run + timedelta(hours=6), run, 192) == 0
    steps = {h: {"snow": FLAT * (25.4 if h <= 12 else 2.54), "precip": FLAT * 2.54, "temp": FLAT * 260} for h in models.HOURS + models.EXTRA}
    plain, _ = models.depth_totals(steps, {h: FLAT * 10 for h in steps}, lambda f: f, FLAT, FLAT * 0, 12)
    assert [plain[d][0, 0] for d in (1, 2, 3, 7)] == pytest.approx([4, 8, 12, 28])

def test_mix_is_half_blend_with_the_range_of_everything():
    amount, low, high = models.mix(np.array([10.0]), [np.array([20.0]), np.array([30.0]), np.array([4.0])])
    assert (amount[0], low[0], high[0]) == (14, 4, 30)

def test_ratio_comes_from_the_same_valid_time():
    run = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
    assert models.ratio_hour(run + timedelta(hours=48), run) == 48
    assert models.ratio_hour(run - timedelta(hours=12), run) == 6
    assert models.ratio_hour(run + timedelta(hours=180), run) == 168
    assert models.ratio_hour(run + timedelta(hours=300), run, 264) == 264

@pytest.mark.parametrize("west", [-180, 0, 180])
def test_crop_finds_the_same_place_whatever_longitude_the_grid_starts_at(west):
    lons = (west + np.arange(1440) * .25 + 180) % 360 - 180
    grid = np.tile(lons, (721, 1)) + (90 - np.arange(721) * .25)[:, None] * 1000
    part, t = models._crop(grid, west, 90, .25)
    col, row = ~t * (-121.0, 47.75)
    assert part[int(row), int(col)] == pytest.approx(47750 - 121, abs=.01)

def test_newest_falls_back_then_gives_up():
    def load(model, run):
        if run.hour == 12 and run.day == 18:
            raise LookupError("not finished")
        return {}, None
    assert models.newest("ecmwf", NOW, load)[0] == datetime(2026, 12, 18, 0, tzinfo=timezone.utc)
    def never(model, run):
        raise LookupError("down")
    with pytest.raises(RuntimeError):
        models.newest("gfs", NOW, never)

def test_ecmwf_files_are_decoded_one_at_a_time(monkeypatch):
    busy, clashes = threading.Lock(), []
    def decode(blob, hour, param):
        if not busy.acquire(blocking=False):
            clashes.append(hour)
            return None, None
        time.sleep(.005)
        busy.release()
        return None, None
    index = "\n".join(json.dumps({"param": p, "levtype": "sfc", "_offset": 0, "_length": 1}) for p in ("sf", "tp", "2t"))
    monkeypatch.setattr(models, "_decode_ecmwf", decode)
    monkeypatch.setattr(models.nbm, "_get", lambda url, rng=None: index.encode())
    threads = [threading.Thread(target=models._ecmwf_total, args=(NOW, h)) for h in range(6)]
    [t.start() for t in threads]; [t.join() for t in threads]
    assert clashes == []

def test_ecmwf_running_totals_become_six_hour_amounts(monkeypatch):
    def fetch(run, h):
        return {"temp": FLAT * h} | ({"snow": FLAT * h, "precip": FLAT * 2 * h} if h else {}), "grid"
    monkeypatch.setattr(models, "_ecmwf_total", fetch)
    steps, _ = models._load("ecmwf", NOW)
    assert all(steps[h]["snow"][0, 0] == 6 and steps[h]["precip"][0, 0] == 12 and steps[h]["temp"][0, 0] == h - 3 for h in models.HOURS)

def test_ecmwf_uses_the_second_copy_when_the_first_fails(monkeypatch):
    import urllib.error
    def source(root, run, hour):
        if root == models.ECMWF[0]:
            raise urllib.error.HTTPError(root, 503, "busy", {}, None)
        return "data", "grid"
    monkeypatch.setattr(models, "_ecmwf_from", source)
    assert models._ecmwf_total(NOW, 6) == ("data", "grid")

def test_a_server_error_falls_back_to_the_run_before_once():
    from datetime import datetime, timezone
    now, tried = datetime(2026, 12, 19, 1, tzinfo=timezone.utc), []
    def load(model, run, broken=1):
        tried.append(run.hour)
        if len(tried) <= broken:
            raise OSError("503")
        return "steps", "grid"
    assert models.newest("ecmwf", now, load)[0].hour == 12 and tried == [0, 12]
    tried.clear()
    with pytest.raises(OSError):
        models.newest("ecmwf", now, lambda m, r: load(m, r, 9))
    assert len(tried) == 2
