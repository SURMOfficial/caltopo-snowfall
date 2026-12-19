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
    for script in (tmp_path / "page.js", "features.js", "point.js", "sync.js", "app/sw.js"):
        done = subprocess.run(["node", "--check", str(script)], capture_output=True, text=True)
        assert done.returncode == 0, done.stderr
