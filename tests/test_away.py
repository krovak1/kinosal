"""Klient mimo domov (bez okna): požadavek, fronta, čtení videa s výpadkem signálu a změnou sítě, zrušení."""
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE.parent), str(HERE)]
tmp = Path(tempfile.mkdtemp())
for k in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME"):
    os.environ[k] = str(tmp)
sys.stdout.reconfigure(encoding="utf-8")
import fakepcloud  # noqa: E402
from kinosal import away, cloud  # noqa: E402
from kinosal.config import Settings  # noqa: E402
from kinosal.server import core  # noqa: E402
from kinosal.sources import make_source  # noqa: E402

F, hosts = fakepcloud.start()
F.oauth, F.tokens["T"] = {"T"}, "test@example.com"
acc = {"id": "p1", "type": "pcloud", "host": hosts["eu"], "scheme": "http", "token": "T", "user": ""}
c = cloud.make(acc)
data = {}
for n in ("Díl 1.mkv", "Díl 2.mkv", "Film.mkv"):
    data[n] = os.urandom(4_000_000)
    (tmp / n).write_bytes(data[n])
st = Settings()
st["clouds"], st["remote"] = [acc], {"enabled": True, "shares_manual": {"video": str(tmp)}, "poll_s": 5}
srv = core.Server(core.AppConfig(st))
src = {"type": "smb", "host": "127.0.0.1", "port": 1, "share": "Video", "path": ""}
assert not away.reachable(src)
r1, r2, r3 = (away.ref(src, n) for n in data)
a1, _ = away.ensure(c, r1, "Díl 1")
time.sleep(0.01)
a2, _ = away.ensure(c, r2, "Díl 2", auto=True)
time.sleep(0.01)
a3, _ = away.ensure(c, r3, "Film")
assert away.ensure(c, r1, "Díl 1")[0] == a1, "stejné video se nesmí nahrávat dvakrát"
order = []
srv.on_event = lambda k, d: order.append(d["id"]) if k == "ready" else None
srv.poll_once()
assert away.status(c, a3)["state"] == "waiting"
while srv.more:
    srv.poll_once()
assert order == [a1, a3, a2], order                  # předpříprava dalšího dílu až nakonec
s = away.find(c, r1)[1]
f = make_source(away.video_cfg(acc, s)).open(s["file"])
F.throttle = 0.05
got = f.read(1_000_000)
F.down = True
threading.Timer(3, lambda: (setattr(F, "net", F.net + 1), setattr(F, "down", False))).start()
while len(got) < s["size"]:
    got += f.read(1_000_000)
assert got == data["Díl 1.mkv"], "po výpadku se data liší"
f.seek(3_999_990)
assert f.read(100) == data["Díl 1.mkv"][-10:]
F.throttle = 0
away.delete(c, a1)
assert away.find(c, r1) == (None, None)
# zrušení během nahrávání
rid, _ = away.ensure(c, r1, "Díl 1")
watch = srv._watch
srv._watch = lambda *a: (away.delete(cloud.make(acc), rid), setattr(srv, "_watched", 0), watch(*a))
srv.poll_once()
assert away.find(c, r1) == (None, None) and rid not in [n for n, *_ in c.list_dir("na-cestu/video")]
assert c.folder == "Databáze/Kinosál", c.folder          # výchozí umístění v novém pCloudu
c.move_root("Kinosal")                                   # starší verze ho měly v kořeni
# přesun složky Kinosálu jinam: data zůstanou a druhé zařízení ji samo najde
for F.no_recursive_root in (False, True):
    cloud.PCloud._scans.clear()
    F.mkdirs("/Fotky/2024")
    F.mkdirs("/Databáze/AudioForge")
    other = cloud.make(dict(acc))                    # mobil / notebook, které o přesunu nevědí
    third = cloud.make(dict(acc))
    rid, _ = away.ensure(c, r1, "Díl 1")
    c.write("kinosal-sync/pc.json", b"{}")
    target = "Databáze/kinosál" if not F.no_recursive_root else "databáze/Filmy/Kino"
    assert c.move_root(target) == target.replace("databáze", "Databáze"), acc
    assert F.folder_by_path("/Kinosal") is None
    assert away.find(other, r1)[0] == rid and other.read("kinosal-sync/pc.json") == b"{}"
    third.write("kinosal-sync/mobil.json", b"[]")
    assert c.read("kinosal-sync/mobil.json") == b"[]" and F.folder_by_path("/Kinosal") is None
    st["clouds"] = [acc]
    srv = core.Server(core.AppConfig(st))
    srv.poll_once()
    while srv.more:
        srv.poll_once()
    assert away.find(third, r1)[1]["state"] == "ready"
    for bad in ("", "Databáze", c.folder + "/x"):
        try:
            c.move_root(bad)
            raise SystemExit("mělo selhat: " + bad)
        except cloud.CloudError:
            pass
    assert c.folders("Databáze")[0] == "AudioForge"
    assert cloud.target_folder("Databáze") == "Databáze/Kinosál" and cloud.target_folder("X/kinosál") == "X/kinosál"
    F.mkdirs("/Prázdná")
    c.move_root("Prázdná")
    c.move_root("Kinosal")
    away.delete(c, rid)
# výchozí cloud
two = [acc, dict(acc, id="o1", type="onedrive")]


class Q:
    def __init__(self, a):
        self.a = a

    def quota(self):
        return (50, 100) if self.a["type"] == "pcloud" else (10, 100)


assert away.pick("ask", two, Q) is None and away.pick("pcloud", two, Q) is two[0]
assert away.pick("space", two, Q) is two[1] and away.pick("onedrive", two[:1], Q) is None
print("Mimo domov OK")
