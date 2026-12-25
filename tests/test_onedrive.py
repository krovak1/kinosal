"""OneDrive proti simulovanému Microsoft Graph (jen složka aplikace): složky, zápis, nahrávání po částech, odkaz, mazání."""
import http.server
import json
import os
import re
import sys
import tempfile
import threading
import urllib.parse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from kinosal import cloud  # noqa: E402

files, dirs, parts, state = {}, {""}, [], {"token": 0, "fail_once": True}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, obj=None, raw=None):
        b = raw if raw is not None else json.dumps(obj or {}).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        p = urllib.parse.unquote(urllib.parse.urlsplit(self.path).path)
        me = f"http://127.0.0.1:{self.server.server_port}"
        if p == "/token":
            state["token"] += 1
            return self.out(200, {"access_token": f"A{state['token']}", "refresh_token": f"R{state['token']}",
                                  "expires_in": 3600})
        if p.startswith("/up/"):
            assert "Authorization" not in self.headers
            if len(parts) == 1 and state["fail_once"]:
                state["fail_once"] = False
                return self.out(503)
            m = re.match(r"bytes (\d+)-(\d+)/(\d+)", self.headers["Content-Range"])
            assert int(m[2]) - int(m[1]) + 1 == len(body)
            parts.append(body)
            if int(m[2]) + 1 == int(m[3]):
                files[p[4:]] = b"".join(parts)
                return self.out(201)
            return self.out(202)
        if p.startswith("/dl/"):
            if "Authorization" in self.headers:         # předem podepsaná adresa; s přihlášením navíc vrací 401
                return self.out(401)
            return self.out(200, raw=files[p[4:]])
        assert self.headers["Authorization"].startswith("Bearer A")
        r = "/me/drive/special/approot"
        if p == r + "/children":
            parent, act = "", "/children"
        else:
            m = re.match(re.escape(r) + r":/(.+?):(/\w+)?$", p)
            assert m, p
            parent, act = m[1], m[2] or ""
        if act == "/children" and self.command == "POST":
            if parent not in dirs:
                return self.out(404)
            d = "/".join(x for x in (parent, json.loads(body)["name"]) if x)
            if d in dirs:
                return self.out(409)
            dirs.add(d)
            return self.out(201)
        if act == "/children":
            if parent not in dirs:
                return self.out(404)
            v = [{"name": d.rsplit("/", 1)[-1], "folder": {}} for d in dirs if d and d.rpartition("/")[0] == parent]
            v += [{"name": f.rsplit("/", 1)[-1], "size": len(b), "lastModifiedDateTime": "2026-12-25T10:00:00Z"}
                  for f, b in files.items() if f.rpartition("/")[0] == parent]
            return self.out(200, {"value": v})
        if act == "/content" and self.command == "PUT":
            files[parent] = body
            return self.out(201)
        if act == "/content":
            if parent not in files:
                return self.out(404)
            self.send_response(302)
            self.send_header("Location", f"{me}/dl/{urllib.parse.quote(parent)}")
            self.send_header("Content-Length", "0")
            return self.end_headers()
        if act == "/createUploadSession":
            parts.clear()
            return self.out(200, {"uploadUrl": f"{me}/up/{urllib.parse.quote(parent)}"})
        if self.command == "DELETE":
            hit = [f for f in files if f == parent or f.startswith(parent + "/")]
            if not hit and parent not in dirs:
                return self.out(404)
            for f in hit:
                del files[f]
            dirs.difference_update({d for d in dirs if d == parent or d.startswith(parent + "/")})
            return self.out(204, raw=b"")
        if parent in files:
            return self.out(200, {"@microsoft.graph.downloadUrl": f"{me}/dl/{urllib.parse.quote(parent)}"})
        return self.out(404)

    do_GET = do_POST = do_PUT = do_DELETE = go


def main():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    cloud.GRAPH = cloud.OD_AUTH = f"http://127.0.0.1:{srv.server_port}"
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
    assert files["Kinosal/na-cestu/video/1/Žlutý kůň (1999).mkv"] == data and prog[-1] == len(data)
    assert od.link("na-cestu/video/1/Žlutý kůň (1999).mkv").startswith("http")
    od.delete_dir("na-cestu/video/1")
    assert not [x for x in files if "/video/" in x] and od.list_dir("na-cestu/video") == []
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
    print("OneDrive OK")


if __name__ == "__main__":
    main()
