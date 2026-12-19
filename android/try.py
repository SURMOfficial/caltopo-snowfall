"""Tries the app on a running emulator: try.py <debug.apk> <picture folder>"""
import json, pathlib, re, subprocess, sys, time, urllib.request
import websocket

APP = "io.github.surmofficial.snowstake"
out = pathlib.Path(sys.argv[2]); out.mkdir(exist_ok=True)
def adb(*a, raw=False):
    r = subprocess.run(["adb", *a], capture_output=True, timeout=90)
    return r.stdout if raw else r.stdout.decode(errors="replace")
def shell(c): return adb("shell", c)
n = 0
def look(name):
    global n; n += 1
    (out / f"{n:02d}-{name}.png").write_bytes(adb("exec-out", "screencap", "-p", raw=True))
def front(): return re.search(r"mCurrentFocus=(.*)", shell("dumpsys window")).group(1)
def page(js, gesture=False):
    pid = shell(f"pidof {APP}").strip()
    adb("forward", "tcp:9333", f"localabstract:webview_devtools_remote_{pid}")
    t = [t for t in json.load(urllib.request.urlopen("http://localhost:9333/json", timeout=20)) if t["type"] == "page"][0]
    ws = websocket.create_connection(t["webSocketDebuggerUrl"], suppress_origin=True, timeout=60)
    ws.send(json.dumps({"id": 1, "method": "Runtime.evaluate", "params": {"expression": js, "awaitPromise": True, "returnByValue": True, "userGesture": gesture}}))
    while True:
        m = json.loads(ws.recv())
        if m.get("id") == 1: ws.close(); return m["result"]["result"].get("value", m["result"].get("exceptionDetails"))
def tap(text):
    shell("uiautomator dump /sdcard/u.xml")
    m = re.search(r'text="%s"[^>]*bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"' % re.escape(text), shell("cat /sdcard/u.xml"), re.I)
    assert m, f"no {text} on the screen"
    a, b, c, d = map(int, m.groups()); shell(f"input tap {(a+c)//2} {(b+d)//2}")
bad = []
def check(what, ok, more=""):
    print("ok  " if ok else "BAD ", what, more, flush=True)
    if not ok: bad.append(what)

print(adb("install", "-r", sys.argv[1])); shell("input keyevent 82")
shell(f"am start -W -n {APP}/.Main"); time.sleep(40); look("start")
check("page is open", page("document.querySelectorAll('#compare tbody tr, .spot').length") > 5, page("navigator.userAgent + ' ' + innerWidth + 'x' + innerHeight"))
check("offline copy is kept", page("navigator.serviceWorker.ready.then(r=>!!r.active)") is True)
page("mode='map';show()"); time.sleep(15); look("map")
size = list(map(int, re.search(r"(\d+)x(\d+)", shell("wm size")).groups()))
x, y = size[0] // 2, size[1] * 6 // 10
shell(f"input swipe {x} {y} {x} {y} 1200"); time.sleep(12); look("held")
check("press and hold opens a forecast", page("!!document.querySelector('.leaflet-popup')"))
page("big.closePopup();mode='table';show();openPlace(mine[0])"); time.sleep(8); look("place")
page("$('about').showModal()"); shell("input keyevent 4"); time.sleep(2)
check("Back closes a window first", page("[$('about').open,!!chosen]") == [False, True])
shell("input keyevent 4"); time.sleep(3)
check("Back returns from a place", page("!!chosen") is False)
page("SnowStakeApp.save('trip.geojson','application/geo+json','{\"features\":[]}')"); time.sleep(5); look("save")
tap("SAVE"); time.sleep(4)
got = shell("cat /sdcard/Download/trip.geojson /sdcard/Documents/trip.geojson /sdcard/trip.geojson 2>/dev/null")
check("a file is saved", '{"features":[]}' in got, got)
page("(()=>{const i=document.createElement('input');i.type='file';document.body.append(i);i.click()})()", True); time.sleep(4); look("choose")
check("choosing a file opens the file list", APP not in front(), front()); shell("input keyevent 4"); time.sleep(2)
page("(()=>{const a=document.createElement('a');a.href='https://www.example.com/';a.target='_blank';document.body.append(a);a.click()})()", True); time.sleep(8); look("link")
check("links open outside the app", APP not in front(), front())
shell(f"am start -n {APP}/.Main"); time.sleep(3); check("the page is still there", page("location.pathname") == "/caltopo-snowfall/ski/")
page("location.reload()"); time.sleep(20)   # a second visit, as the live page may not keep its first one yet
shell("cmd connectivity airplane-mode enable; svc wifi disable; svc data disable"); time.sleep(4)
shell(f"am force-stop {APP}"); shell(f"am start -W -n {APP}/.Main"); time.sleep(15); look("offline")
check("opens without a connection", page("document.querySelectorAll('#compare tbody tr').length") > 5)
shell("input keyevent 3"); time.sleep(2); look("home")
print("problems:", bad); sys.exit(bool(bad))
