import os
import shutil
import subprocess
import pytest

@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
def test_devices_stay_in_step():
    r = subprocess.run(["node", "--no-warnings", "tests/run_sync.mjs"], capture_output=True, text=True, encoding="utf8")
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr


@pytest.mark.skipif(not shutil.which("node") and not os.environ.get("CI"), reason="needs Node; runs on GitHub")
def test_several_lists_share_one_code():
    r = subprocess.run(["node", "--no-warnings", "tests/run_lists.mjs"], capture_output=True, text=True, encoding="utf8")
    assert r.returncode == 0 and r.stdout.strip() == "ok", r.stderr
