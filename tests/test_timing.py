from datetime import datetime, timezone
import numpy as np
import pytest
import models
import nbm
import timing

RUN = datetime(2026, 12, 18, 18, tzinfo=timezone.utc)
one = lambda v: np.full((1, 1), v, "float32")

def test_curve_is_the_share_fallen_so_far_and_even_when_dry():
    parts = [one(v) for v in (0, 0, 1, 1, 2, 0)]
    assert (timing.UNIT * timing.curve(parts, one(4), .1)[:, 0, 0]).tolist() == [0, 0, 24, 50, 100]   # 25% is stored as 24
    assert timing.curve([one(0)] * 6, one(0), .1)[:, 0, 0].tolist() == timing.even(6).tolist()
    assert timing.UNIT * timing.curve([one(3)], one(4), .1)[0, 0, 0] == 76

def test_load_uses_hourly_snow_and_skips_what_is_missing():
    def amount(run, hour):
        if hour == 20:
            raise LookupError("gone")
        return one(.01)
    got = timing.load(RUN, amount)
    assert sorted(got) == [6, 12, 18, 30, 36, 42, 48]
    assert got[48].shape == (5, 1, 1)
    assert got[6][:, 0, 0].tolist() == timing.even(6).tolist()

def test_best_estimate_follows_the_source_with_the_snow():
    inches = {"nbm": np.array([[1.]] + [[0]] + [[9.]] * 2), "a": np.array([[3.], [0], [3], [3]]), "b": np.array([[1.], [0], [1], [1]])}
    curves = {"nbm": [np.array([[0.]])] * 2 + [None] * 2, "a": [np.array([[100.]])] * 3 + [None], "b": [np.array([[50.]])] * 3 + [None]}
    first, dry, models_only, unknown = timing.combine(inches, curves)
    assert first[0, 0] == pytest.approx((1.5 * 100 + .5 * 50) / 3, abs=.5) and dry[0, 0] == pytest.approx(50)
    assert models_only[0, 0] == pytest.approx((3 * 100 + 1 * 50) / 4, abs=.5) and unknown is None

def test_even_steps_are_written_as_zero():
    steps = [timing.even(6)[:, None] * 2., np.array([[10], [20], [30], [40], [90.]]), np.array([[51.]]), np.array([[80.]]), None]
    assert timing.short(steps, 0) == [0, [10, 20, 30, 40, 90], 0, [80], 0]

@pytest.mark.parametrize("model", ["gfs", "ecmwf"])
def test_models_give_the_first_half_after_the_second_day(model, monkeypatch):
    def fetch(run, hour, span=6):
        if hour > 168 or hour == 57:
            raise LookupError("not there")
        if model == "ecmwf":   # totals so far: all of each step falls in its first 3 hours
            v = float((hour + 5) // 6)
        else:
            v = 1.
        return {"temp": one(270), "snow": one(v), "precip": one(v)}, "grid"
    monkeypatch.setattr(models, "_gfs", fetch)
    monkeypatch.setattr(models, "_ecmwf_total", fetch)
    steps, _ = models._load(model, RUN)
    assert "half" not in steps[48] and "half" not in steps[60] and steps[54]["half"][0, 0] * timing.UNIT == 100
    assert ("half" in steps[150]) == (model == "gfs")
    assert steps[54]["snow"][0, 0] == 1
