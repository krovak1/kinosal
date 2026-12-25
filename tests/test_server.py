"""Role serveru od požadavku po úklid proti simulovanému pCloudu. Běží na Linuxu i na skutečných Windows (CI):
  python tests/test_server.py                    jádro
  python tests/test_server.py --app Kinosal.exe  hotová aplikace spuštěná s --tray
Sdílení „Kinosál videa“ se bere ze systému (KINOSAL_TEST_SHARE=název;složka), jinak se nastaví ručně."""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
tmp = Path(tempfile.mkdtemp())
for k in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
    os.environ[k] = str(tmp)
sys.stdout.reconfigure(encoding="utf-8")
import fakepcloud  # noqa: E402
from kinosal import cloud  # noqa: E402
from kinosal.config import Settings  # noqa: E402
from kinosal.server import core  # noqa: E402

F, hosts = fakepcloud.start()
F.oauth = {"T"}
F.tokens["T"] = "test@example.com"
acc = {"id": "p1", "type": "pcloud", "host": hosts["eu"], "scheme": "http", "token": "T", "user": "test@example.com"}
c = cloud.make(acc)

env = os.environ.get("KINOSAL_TEST_SHARE")
if env:
    share, folder = env.split(";", 1)
    found = core.detect_shares()
    print("sdílení:", found)
    assert os.path.normcase(found[share.lower()]) == os.path.normcase(folder), found
    manual = {}
else:
    share, folder = "Kinosál videa", str(tmp / "videa")
    manual = {share: folder}
d = Path(folder) / "Žluťoučké filmy"
d.mkdir(parents=True, exist_ok=True)
data = os.urandom(3_000_000)
(d / "Příliš žlutý kůň (1999).mkv").write_bytes(data)
(d / "Příliš žlutý kůň (1999).cs.srt").write_text("1")
(d / "heslo.txt").write_text("tajné")


def ask(rid, path):
    c.write(f"na-cestu/pozadavky/{rid}.json", json.dumps(
        {"id": rid, "t": time.time(), "title": rid, "share": share.upper(), "path": path}).encode())


def state(rid):
    try:
        return json.loads(c.read(f"na-cestu/stav/{rid}.json"))
    except cloud.CloudError:
        return {}


ask("a1", "žluťoučké filmy/příliš žlutý kůň (1999).MKV")
ask("a2", "Žluťoučké filmy/heslo.txt")
st = Settings()
st["clouds"] = [acc]
st["remote"] = {"enabled": True, "shares_manual": manual, "poll_s": 5}
st["check_updates"] = False
st.save()
if "--app" in sys.argv:
    p = subprocess.Popen([sys.argv[sys.argv.index("--app") + 1], "--tray"])
    try:
        for _ in range(90):
            time.sleep(1)
            assert p.poll() is None, f"aplikace skončila ({p.returncode})"
            if state("a1").get("state") == state("a2").get("state") == "ready" or \
                    state("a1").get("state") in ("ready", "error") and state("a2").get("state") == "error":
                break
    finally:
        log = tmp / "Kinosal" / "cache" / "kinosal.log"
        if log.exists():
            print(log.read_text("utf-8", "replace")[-3000:])
        p.kill()
else:
    srv = core.Server(core.AppConfig(st))
    srv.poll_once()
    while srv.more:
        srv.poll_once()
s = state("a1")
print(s)
assert s["state"] == "ready" and s["size"] == len(data) and len(s["subs"]) == 1
assert c.read(s["file"]) == data
assert state("a2")["state"] == "error" and not [f for f in F.files.values() if f["data"] == "tajné".encode()]
if "--app" not in sys.argv:
    srv = core.Server(core.AppConfig(st))
    s["created"] = time.time() - 13.9 * 86400
    c.write("na-cestu/stav/a1.json", json.dumps(s).encode())
    srv.cleanup(acc)
    assert state("a1"), "smazáno moc brzy"
    s["created"] = time.time() - 14.1 * 86400
    c.write("na-cestu/stav/a1.json", json.dumps(s).encode())
    srv.cleanup(acc)
    assert not state("a1") and not c.list_dir("na-cestu/video"), "po 14 dnech mělo zmizet"
    from kinosal import autostart
    if autostart.IS_WINDOWS:
        autostart.set_enabled(True)
        assert autostart.enabled()
        autostart.set_enabled(False)
        assert not autostart.enabled()
print("Server OK")
