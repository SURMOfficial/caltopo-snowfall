import base64
import hashlib
import http.client
import re
import pytest
import build
import nbm


@pytest.mark.parametrize("page", ["ski.html", "page.html"])
def test_only_the_scripts_of_the_page_may_run(page, tmp_path):
    build.write_page(page, tmp_path / "x.html", build.MAP_SCRIPTS)
    html = (tmp_path / "x.html").read_bytes().decode()
    rules = re.search(r'Content-Security-Policy" content="([^"]*)"', html)[1]
    allowed = re.search(r"script-src ([^;]*)", rules)[1]
    assert "unsafe" not in allowed and " https: " not in allowed
    for script in re.findall(r"<script>(.*?)</script>", html, re.S):
        assert base64.b64encode(hashlib.sha256(script.encode()).digest()).decode() in allowed
    assert not re.search(r'<[^>]* on[a-z]+="', re.sub(r"<script>.*?</script>", "", html, flags=re.S))   # these would not run
    for address in re.findall(r'<script src="(https:[^"]*)"[^>]*', html):
        assert re.search(re.escape(address) + r'"[^>]* integrity="sha384-', html)


class Answer:
    status = 200
    def __init__(self, body): self.body = body
    def __enter__(self): return self
    def __exit__(self, *_): pass
    def read(self):
        if isinstance(self.body, Exception): raise self.body
        return self.body


def test_a_download_that_breaks_off_is_tried_again(monkeypatch):
    answers = [Answer(http.client.IncompleteRead(b"1")), Answer(ConnectionResetError()), Answer(b"all")]
    monkeypatch.setattr(nbm.urllib.request, "urlopen", lambda *a, **k: answers.pop(0))
    monkeypatch.setattr(nbm.time, "sleep", lambda s: None)
    assert nbm._get("https://x") == b"all"
    answers[:] = [Answer(http.client.IncompleteRead(b"1")) for _ in range(4)]
    with pytest.raises(OSError):
        nbm._get("https://x")
