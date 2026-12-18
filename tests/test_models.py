from datetime import datetime, timedelta, timezone
import numpy as np
import pytest
import models

NOW = datetime(2026, 12, 18, 21, 30, tzinfo=timezone.utc)

def test_snow_ratio_keeps_sane_values_and_fills_gaps():
    assert models.snow_ratio([0, np.nan, 0.2, 5, 14, 60]).tolist() == [10, 10, 5, 5, 14, 25]

def test_totals_turn_water_into_depth():
    steps = {h: np.array([[2.54, -0.01]]) for h in models.HOURS}
    ratios = {h: np.array([[10.0, 10.0]]) for h in models.HOURS}
    t = models.total_inches(steps, ratios)
    assert t[3][0] == pytest.approx([12, 0]) and t[7][0] == pytest.approx([28, 0])

def test_ratio_comes_from_the_same_valid_time():
    run = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
    assert models.ratio_hour(run + timedelta(hours=48), run) == 48
    assert models.ratio_hour(run - timedelta(hours=12), run) == 6
    assert models.ratio_hour(run + timedelta(hours=180), run) == 168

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
