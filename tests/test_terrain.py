import numpy as np
import pytest
from rasterio.transform import from_bounds
import outlook
import terrain

GRID = from_bounds(-115, 40, -110, 45, 500, 500)

def test_flat_ground_changes_nothing():
    wetter, higher = terrain.differences(np.full((500, 500), 80, "float32"), np.full((500, 500), 900, "float32"), "EPSG:4326", GRID, .25)
    assert np.allclose(wetter, 1, atol=1e-3) and np.allclose(higher, 0, atol=.5)

def test_a_peak_is_wetter_and_higher_than_a_coarse_model_thinks():
    precip, height = np.full((500, 500), 50, "float32"), np.full((500, 500), 1000, "float32")
    precip[248:253, 248:253], height[248:253, 248:253] = 150, 2500
    wetter, higher = terrain.differences(precip, height, "EPSG:4326", GRID, .25)
    assert wetter[250, 250] > 1.5 and higher[250, 250] > 1000
    assert wetter[250, 262] < 1 and higher[250, 262] < 0

def test_height_changes_rain_to_snow_and_back():
    f = lambda snow, kelvin, higher: terrain.adjust(np.array(snow), np.array(10.0), np.array(kelvin), 1, np.array(higher))
    assert f(0.0, 276.0, 1000) > 9            # rain in the model, snow on the peak
    assert f(10.0, 272.5, -1000) < 1.5        # snow in the model, rain in the valley
    assert f(10.0, 262.0, -300) == pytest.approx(10, abs=.1)
    assert terrain.adjust(np.array(0.0), np.array(0.0), np.array(260.0), 2, np.array(0)) == 0

def test_only_real_rain_counts():
    rain = lambda snow, precip, wetter=1: bool(terrain.rainy(np.array(snow), np.array(precip), wetter))
    assert rain(0.0, 5.0) and rain(3.0, 5.0)      # all rain, and a mix
    assert not rain(0.0, 0.3) and rain(0.0, 0.3, 2)   # a trace, unless the place is much wetter
    assert not rain(27.0, 30.0)                   # heavy snow with a little rain
    assert not rain(0.0, 0.0)

def test_saved_terrain_matches_the_blend_grid():
    precip, height = terrain.load()
    assert precip.shape == height.shape == (1597, 2345)
    assert 5000 < precip.max() < 15000 and 3500 < height.max() < 6500

def test_outlook_average_and_range():
    totals = np.arange(31, dtype="float32")[:, None, None] * 2.54
    steps = {h: np.full((1, 1), 15 * 2.54 / 60, "float32") for h in outlook.HOURS}
    mean, low, high = outlook.outlook(totals, steps, lambda h: np.full((1, 1), 10 if h <= 180 else 20), lambda f: f, np.full((1, 1), 2))
    assert (mean[0, 0], low[0, 0], high[0, 0]) == pytest.approx((45, 9, 81), rel=1e-4)

def test_outlook_adds_up_all_runs_and_steps():
    def water(run, m, h):
        grid = np.full((1, 1), outlook.MEMBERS.index(m) + (h == 6), "float32")
        return grid, grid * 2, "grid"
    totals, steps, _, places = outlook.load_runs(None, water, lambda grid, transform: grid[0])
    assert len(places[384][0]) == 31 and places[6][1][3][0] == 8
    assert totals[3, 0, 0] == 3 * 60 + 1 and steps[6][0, 0] == pytest.approx(16) and steps[12][0, 0] == pytest.approx(15)
