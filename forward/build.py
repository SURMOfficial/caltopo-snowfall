"""Makes the site for the old address, https://surmofficial.github.io/caltopo-snowfall/: python forward/build.py <folder>"""
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent))
import build

HERE, out = Path(__file__).parent, Path(sys.argv[1])
(out / "ski").mkdir(parents=True, exist_ok=True)
for name in ("index.html", "ski/index.html", "404.html"):   # the last one for every other address
    build.write_page(HERE / "page.html", out / name)
shutil.copy(HERE / "sw.js", out / "ski" / "sw.js")
(out / ".nojekyll").touch()
