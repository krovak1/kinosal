"""OneDrive proti simulovanému Microsoft Graph (jen složka aplikace): složky, zápis, nahrávání po částech, odkaz, mazání."""
import os
import sys
import tempfile

sys.path[:0] = [os.path.join(os.path.dirname(__file__), ".."), os.path.dirname(__file__)]
from kinosal import cloud  # noqa: E402

import fakegraph  # noqa: E402


def main():
    D, port = fakegraph.start()
    D.refresh["R0"] = False                                 # přihlášení ze starší verze: jen složka aplikace
    cloud.GRAPH = cloud.OD_AUTH = f"http://127.0.0.1:{port}"
    saved = []
    acc = {"id": "o", "type": "onedrive", "refresh": "R0"}
    od = cloud.make(acc, lambda: saved.append(acc["refresh"]))
    try:
        od.list_dir("na-cestu/stav")
        raise SystemExit("mělo být Missing")
    except cloud.Missing:
        pass
    od.makedirs("na-cestu/stav")
    od.write("na-cestu/stav/a b.json", b"{}")
    assert od.read("na-cestu/stav/a b.json") == b"{}" and saved == ["R1"] == [acc["refresh"]]
    data = os.urandom(cloud.OneDrive.PART * 2 + 12345)
    with tempfile.TemporaryDirectory() as d:
        f = os.path.join(d, "v.mkv")
        with open(f, "wb") as fh:
            fh.write(data)
        prog = []
        od.upload("na-cestu/video/1/Žlutý kůň (1999).mkv", f, lambda d, t: prog.append(d))
    assert D.files[fakegraph.APP + "/Kinosal/na-cestu/video/1/Žlutý kůň (1999).mkv"] == data and prog[-1] == len(data)
    assert od.link("na-cestu/video/1/Žlutý kůň (1999).mkv").startswith("http")
    od.delete_dir("na-cestu/video/1")
    assert not [x for x in D.files if "/video/" in x] and od.list_dir("na-cestu/video") == []
    # celá cesta: klient požádá, server nahraje, klient přečte video
    with tempfile.TemporaryDirectory() as d:
        os.environ["XDG_CONFIG_HOME"] = os.environ["APPDATA"] = d
        from kinosal import away
        from kinosal.server import core
        with open(os.path.join(d, "Žlutý kůň.mkv"), "wb") as fh:
            fh.write(data)

        class Cfg(dict):
            def __missing__(self, k):
                return core.DEFAULTS.get(k)

            def save(self):
                pass
        srv2 = core.Server(Cfg(clouds=[acc], claim=[], shares_manual={"video": d}))
        srv2.poll_once()
        r = {"share": "Video", "path": "Žlutý kůň.mkv", "host": ""}
        rid, _ = away.ensure(od, r, "Kůň")
        srv2.poll_once()
        st = away.find(od, r)[1]
        assert st["state"] == "ready", st
        srv2.poll_once()                                    # role serveru zůstává (server.json jde přečíst)
        assert srv2.replaced_by is None and srv2.items(acc)[0]["id"] == rid
    # jedna složka na všechno: výběr, přesun, ostatní zařízení ji najdou
    od.write("kinosal-sync/pc.json", b"{}")
    old = cloud.make(dict(acc))
    try:
        od.move_root("Databáze/Kinosál")
        raise SystemExit("bez nového přihlášení to nemá jít")
    except cloud.AuthError:
        pass
    acc2 = cloud.onedrive_from_code({"code": fakegraph.CODE, "state": "s"}, "s", "x" * 50, "http://localhost:1")
    assert acc2["wide"] and "folder" not in acc2 and acc2["user"] == "Zkušební Uživatel"
    od2 = cloud.make(acc2)
    D.mkdirs("Databáze/audioforge")
    assert od2.folders("") == ["Aplikace", "Databáze"] and od2.set_up()
    assert od2.move_root("databáze/Kinosál") == "Databáze/Kinosál"
    assert D.files["Databáze/Kinosál/kinosal-sync/pc.json"] == b"{}" and fakegraph.APP + "/Kinosal" not in D.dirs
    third = cloud.make(cloud.onedrive_from_code({"code": fakegraph.CODE, "state": "s"}, "s", "x" * 50, "http://localhost:1"))
    assert third.folder == "Databáze/Kinosál"               # nově přihlášené zařízení
    cloud.Cloud._scans.clear()
    assert old.read("kinosal-sync/pc.json") == b"{}"         # staré přihlášení: číst umí
    try:
        old.write("kinosal-sync/x.json", b"1")
        raise SystemExit("mělo chtít nové přihlášení")
    except cloud.AuthError as e:
        assert "Databáze/Kinosál" in str(e)
    third.upload("na-cestu/video/9/v.mkv", __file__)
    od2.move_root("Filmy/Kino")
    cloud.Cloud._scans.clear()
    third.write("kinosal-sync/mobil.json", b"[]")
    assert D.files["Filmy/Kino/kinosal-sync/mobil.json"] == b"[]" and "Databáze/Kinosál" not in D.dirs
    assert "Filmy/Kino/na-cestu/video/9/v.mkv" in D.files
    print("OneDrive OK")


if __name__ == "__main__":
    main()
