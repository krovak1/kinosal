"""Simulovaný Microsoft Graph pro testy: celý OneDrive i vlastní složka aplikace, nahrávání po částech, přejmenování,
přihlášení se dvěma stupni oprávnění (zápis jen do složky aplikace / kamkoli)."""
import http.server
import json
import re
import threading
import urllib.parse

APP = "Aplikace/AudioForge"
CODE = "M.C5_BAY!*$$"


class Drive:
    def __init__(self):
        self.files, self.dirs, self.ids, self.parts = {}, {""}, {}, []
        self.tokens, self.refresh = {}, {}           # token → široké oprávnění?
        self.n, self.fail_once, self.log = 0, True, []
        self.lock = threading.RLock()

    def mkdirs(self, p):
        at = ""
        for x in p.split("/"):
            at = f"{at}/{x}".strip("/")
            self.dirs.add(at)

    def id(self, p):
        return self.ids.setdefault(p, f"ID{len(self.ids)}")

    def kids(self, p):
        return [x for x in [*self.dirs, *self.files] if x and x.rpartition("/")[0] == p]

    def move(self, old, new):
        def f(x):
            return new + x[len(old):] if x == old or x.startswith(old + "/") else x
        self.files = {f(k): v for k, v in self.files.items()}
        self.dirs = {f(k) for k in self.dirs}
        self.ids = {f(k): v for k, v in self.ids.items()}


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def out(self, code, obj=None, raw=None, head=()):
        b = raw if raw is not None else json.dumps(obj or {}).encode()
        self.send_response(code)
        for k, v in head:
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def go(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        with self.server.drive.lock:
            self.answer(self.server.drive, body)

    def answer(self, D, body):
        u = urllib.parse.urlsplit(self.path)
        p = urllib.parse.unquote(u.path)
        me = f"http://{self.headers.get('Host')}"
        if p == "/token":
            q = {k: v[0] for k, v in urllib.parse.parse_qs(body.decode()).items()}
            wide = "Files.ReadWrite" in q["scope"].split()
            if q["grant_type"] == "refresh_token":
                if q["refresh_token"] not in D.refresh or (wide and not D.refresh[q["refresh_token"]]):
                    return self.out(400, {"error": "invalid_grant", "error_description": "AADSTS65001: chybí souhlas"})
            elif q["code"] != CODE or len(q["code_verifier"]) < 43:
                return self.out(400, {"error": "invalid_request", "error_description": "AADSTS0: zkouška"})
            else:
                D.log.append("kód")
            D.n += 1
            D.tokens[f"A{D.n}"] = D.refresh[f"R{D.n}"] = wide
            return self.out(200, {"access_token": f"A{D.n}", "refresh_token": f"R{D.n}", "expires_in": 3600})
        if p.startswith("/up/"):
            assert "Authorization" not in self.headers
            if len(D.parts) == 1 and D.fail_once:
                D.fail_once = False
                return self.out(503)
            m = re.match(r"bytes (\d+)-(\d+)/(\d+)", self.headers["Content-Range"])
            assert int(m[2]) - int(m[1]) + 1 == len(body)
            D.parts.append(body)
            if int(m[2]) + 1 == int(m[3]):
                D.files[p[4:]] = b"".join(D.parts)
                return self.out(201)
            return self.out(202)
        if p.startswith("/dl/"):
            if "Authorization" in self.headers:         # předem podepsaná adresa; s přihlášením navíc vrací 401
                return self.out(401)
            data = D.files[p[4:]]
            m = re.match(r"bytes=(\d+)-", self.headers.get("Range") or "")
            if m:
                a = int(m[1])
                return self.out(206, raw=data[a:], head=[("Content-Range", f"bytes {a}-{len(data) - 1}/{len(data)}")])
            return self.out(200, raw=data)
        tok = (self.headers.get("Authorization") or "").removeprefix("Bearer ")
        if tok not in D.tokens:
            return self.out(401)
        if p == "/me/drive":
            return self.out(200, {"owner": {"user": {"displayName": "Zkušební Uživatel"}}, "quota": {"used": 1, "total": 100}})
        act = ""
        m = re.match(r"^/me/drive/items/(ID\d+)$", p)
        if m:
            path = next(k for k, v in D.ids.items() if v == m[1])
        else:
            m = re.match(r"^/me/drive/(root|special/approot)(?::/(.+?):?)?(/children|/content|/createUploadSession)?$", p)
            assert m, p
            if m[1] != "root":
                D.mkdirs(APP)
            path = "/".join(x for x in ("" if m[1] == "root" else APP, (m[2] or "").rstrip(":")) if x)
            act = m[3] or ""
        write = self.command != "GET"
        if write and not D.tokens[tok] and not (path + "/").startswith(APP + "/"):
            return self.out(403, {"error": {"code": "accessDenied", "message": "Access denied"}})
        if self.command == "PATCH":
            d = json.loads(body)
            parent = next(k for k, v in D.ids.items() if v == d["parentReference"]["id"])
            new = f"{parent}/{d['name']}".strip("/")
            if new in D.dirs or new in D.files:
                return self.out(409, {"error": {"code": "nameAlreadyExists"}})
            D.move(path, new)
            return self.out(200, {"id": D.id(new)})
        if act == "/children" and self.command == "POST":
            if path not in D.dirs:
                return self.out(404)
            d = f"{path}/{json.loads(body)['name']}".strip("/")
            if d in D.dirs:
                return self.out(409)
            D.dirs.add(d)
            return self.out(201)
        if act == "/children":
            if path not in D.dirs:
                return self.out(404)
            return self.out(200, {"value": [
                {"name": x.rsplit("/", 1)[-1], "folder": {}} if x in D.dirs else
                {"name": x.rsplit("/", 1)[-1], "size": len(D.files[x]), "lastModifiedDateTime": "2026-12-25T10:00:00Z"}
                for x in D.kids(path)]})
        if act == "/content" and self.command == "PUT":
            D.mkdirs(path.rpartition("/")[0])            # OneDrive chybějící složky založí sám
            D.files[path] = body
            return self.out(201)
        if act == "/content":
            if path not in D.files:
                return self.out(404)
            return self.out(302, raw=b"", head=[("Location", f"{me}/dl/{urllib.parse.quote(path)}")])
        if act == "/createUploadSession":
            D.parts.clear()
            return self.out(200, {"uploadUrl": f"{me}/up/{urllib.parse.quote(path)}"})
        if path not in D.files and path not in D.dirs:
            return self.out(404)
        if self.command == "DELETE":
            for f in [f for f in D.files if f == path or f.startswith(path + "/")]:
                del D.files[f]
            D.dirs = {d for d in D.dirs if d != path and not d.startswith(path + "/")}
            return self.out(204, raw=b"")
        o = {"id": D.id(path)}
        if path in D.files:
            o["@microsoft.graph.downloadUrl"] = f"{me}/dl/{urllib.parse.quote(path)}"
        else:
            o["folder"] = {}
        return self.out(200, o)

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = go


def start():
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.drive = Drive()
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv.drive, srv.server_port
