import gzip
import io
import tarfile
from datetime import datetime, timezone

import numpy as np
import pytest

import snodas

NOW = datetime(2026, 12, 18, 20, tzinfo=timezone.utc)


def archive(mm, day, units="Meters / 1000.000000"):
    head = f"""Data units: {units}
Data bytes per pixel: 2
Number of columns: {mm.shape[1]}
Number of rows: {mm.shape[0]}
Minimum x-axis coordinate: -122.0
Maximum y-axis coordinate: 49.0
X-axis resolution: 0.01
Y-axis resolution: 0.01
Start year: {day:%Y}
Start month: {day:%m}
Start day: {day:%d}
Start hour: 6
"""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for code, values in (("11034", mm * 0), ("11036", mm)):
            for end, data in (("txt", head.encode()), ("dat", values.astype(">i2").tobytes())):
                data = gzip.compress(data)
                info = tarfile.TarInfo(f"zz_ssmv{code}tS__T0001.{end}.gz")
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def server(days):
    def get(url):
        for (month, day), mm in days.items():
            if url.endswith(f"SNODAS_unmasked_2026{month:02d}{day:02d}.tar"):
                return archive(mm, datetime(2026, month, day))
        raise LookupError(url)
    return get


def grids():
    now, summer = np.full((30, 40), 1270), np.zeros((30, 40))
    now[:, :3] = -9999
    now[10:13, 20:24] = summer[10:13, 20:24] = 32767
    return now, summer


def test_reads_inches_place_and_time_and_replaces_glaciers():
    now, summer = grids()
    inches, transform, at = snodas.load(NOW, server({(12, 18): now, (8, 25): summer}))
    assert np.isnan(inches[:, :3]).all()
    assert np.allclose(inches[:, 3:], 50, atol=0.01)
    assert transform * (0, 0) == pytest.approx((-122, 49)) and transform * (1, 1) == pytest.approx((-121.99, 48.99))
    assert at == datetime(2026, 12, 18, 6, tzinfo=timezone.utc)


def test_uses_the_day_before_but_nothing_too_old():
    now, summer = grids()
    assert snodas.load(NOW, server({(12, 17): now, (8, 25): summer}))[2].day == 17
    with pytest.raises(LookupError):
        snodas.load(NOW, server({(12, 10): now, (8, 25): summer}))


def test_before_late_august_the_summer_before_is_used():
    asked = []

    def get(url):
        asked.append(url[-12:-4])
        return archive(grids()[0], datetime(2027, 3, 1))
    snodas.load(datetime(2027, 3, 1, tzinfo=timezone.utc), get)
    assert asked == ["20270301", "20260825"]


def test_a_changed_format_is_refused():
    with pytest.raises(RuntimeError):
        snodas.read(archive(grids()[0], NOW, units="Feet"))


def test_depth_at_places_leaves_out_what_the_map_does_not_cover():
    from rasterio.transform import from_origin
    grid = np.array([[1, 2.26], [np.nan, 44.44]], "float32")   # two rows and columns of 1 degree from 50 N, 120 W
    spots = {"a": (49.9, -119.1), "b": (49.1, -118.1), "c": (48.1, -118.9 + .5), "sea": (48.5, -119.5), "alaska": (61, -149), "east": (49.5, -117.5), "south": (47.5, -119.5)}
    places = [{"id": k, "lat": la, "lon": lo} for k, (la, lo) in spots.items()]
    assert snodas.at(places, grid, from_origin(-120, 50, 1, 1)) == {"a": 1.0, "b": 2.3, "c": 44.4}
