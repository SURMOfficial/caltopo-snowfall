import json
from pathlib import Path
import runs


def test_lines_survive_packing():
    line = [[-120.2 + i * .0005, 39.1 + (i % 2) * .0004, 2000] for i in range(20)]
    x = y = 0
    back = []
    packed = runs.flat(runs.simplify(line))
    for a, b in zip(packed[::2], packed[1::2]):
        x, y = x + a, y + b
        back.append((x / 1e5, y / 1e5))
    assert len(back) == 20 and all(abs(p[0] - q[0]) < 2e-5 and abs(p[1] - q[1]) < 2e-5 for p, q in zip(line, back))


def test_straight_lines_need_two_points():
    assert len(runs.simplify([[-120 + i * .001, 39 + i * .001] for i in range(9)])) == 2


def test_reads_only_open_downhill_runs_here(tmp_path):
    def run(lon=-120.2, **p):
        return json.dumps({"geometry": {"type": "LineString", "coordinates": [[lon, 39.1], [lon, 39.2]]}, "properties": {"uses": ["downhill"], "status": "operating", "difficulty": "easy", "name": "A", **p}})
    (tmp_path / "r").write_text('{"features":[\n' + ",\n".join([run(), run(status="abandoned"), run(uses=["nordic"], name="downhill"), run(lon=9), run(difficulty=None, name=None)]) + "\n]}", encoding="utf8")
    assert [r[:3] for r in runs.read(tmp_path / "r")] == [("A", 0, 0), ("", 4, 0)]


def test_published_files_match_the_index():
    index = json.loads(Path("runs/index.json").read_text())
    assert sorted(p.stem for p in Path("runs").glob("*_*.json")) == index and len(index) > 400
