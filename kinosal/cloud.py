"""pCloud a OneDrive pro Kinosál (PC i Kinosál Server) – přihlášení stejné jako v AudioForge a pCloud/OneDrive Klientovi.

pCloud: OAuth (token flow) přes registraci Marka Chromého v pCloud My Apps, návrat na http://localhost:53682/.
OneDrive: Microsoft Graph, PKCE, registrace v Microsoft Entra; jen vlastní složka aplikace (Files.ReadWrite.AppFolder).

Všechny cesty jsou relativní ke kořeni Kinosálu v cloudu:  pCloud /Kinosal/…,  OneDrive  Aplikace/<aplikace>/Kinosal/…
"""
import base64
import datetime
import hashlib
import http.server
import json
import logging
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

log = logging.getLogger("kinosal.cloud")
UA = "Kinosal (https://github.com/krovak1/kinosal)"
ROOT = "Kinosal"                 # OneDrive: uvnitř složky aplikace; pCloud: tak to bylo do verze 2.7.3
PC_DEFAULT = "Databáze/Kinosál"  # pCloud: výchozí složka, když tam Kinosál ještě není (dá se vybrat jiná)

PCLOUD_ID = "FP1Y84oXQ18"
PCLOUD_PORT = 53682
PCLOUD_HOSTS = ("eapi.pcloud.com", "api.pcloud.com")

OD_CLIENT = "e42f2a6e-a6ac-4eb8-8a51-2e8083291ecc"
OD_AUTH = "https://login.microsoftonline.com/common/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
OD_SCOPES_OLD = "Files.Read Files.ReadWrite.AppFolder offline_access"  # přihlášení do verze 2.7.4: zápis jen do složky aplikace
OD_SCOPES = "Files.Read Files.ReadWrite Files.ReadWrite.AppFolder offline_access"     # zápis i do složky, kterou uživatel vybere
OD_WHERE = "umisteni-kinosal.json"        # ve složce aplikace: kde na OneDrivu je složka Kinosálu
APPROOT = "/me/drive/special/approot"


class CloudError(Exception):
    pass


class AuthError(CloudError):
    pass


class Missing(CloudError):
    pass


def _b64(b):
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def _page(ok, name):
    return ("<!doctype html><meta charset=utf-8><title>Kinosál</title><body style='font:18px sans-serif;background:#0d1014;"
            "color:#e8ebf0;display:grid;place-items:center;height:90vh'><div><h2>"
            + (f"Hotovo, {name} je připojený." if ok else "Přihlášení se nepovedlo.")
            + "</h2>Okno můžete zavřít a vrátit se do Kinosálu.</div>").encode()


# ---------------------------------------------------------------- přihlášení
def login_pcloud(open_url, cancel=None, timeout=900):
    """Přihlášení na stránce pCloudu (funguje i s dvoufázovým ověřením). → účet dict."""
    state = _b64(secrets.token_bytes(12))
    got = {}
    js = ("<!doctype html><meta charset=utf-8><body style='font:18px sans-serif;text-align:center;margin-top:20vh'>"
          "<h2 id=m>Dokončuji přihlášení…</h2><script>var q=location.hash.substring(1)||location.search.substring(1);"
          "fetch('/cb?'+q).then(function(){document.getElementById('m').textContent='Hotovo, pCloud je připojený. Okno můžete zavřít.'})"
          "</script>").encode()

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            body = b"ok"
            if self.path.startswith("/cb"):
                got["q"] = self.path[4:]
            else:
                body = js
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    try:
        srv = http.server.HTTPServer(("127.0.0.1", PCLOUD_PORT), H)
    except OSError as e:
        raise CloudError(f"Port {PCLOUD_PORT} pro přihlášení je obsazený ({e})") from None
    srv.timeout = 0.4
    try:
        open_url("https://my.pcloud.com/oauth2/authorize?" + urllib.parse.urlencode({
            "client_id": PCLOUD_ID, "response_type": "token", "redirect_uri": f"http://localhost:{PCLOUD_PORT}/",
            "state": state}))
        end = time.time() + timeout
        while "q" not in got:
            if (cancel is not None and cancel.is_set()) or time.time() > end:
                raise CloudError("Přihlášení bylo zrušeno nebo vypršel čas.")
            srv.handle_request()
    finally:
        srv.server_close()
    return pcloud_from_redirect("#" + got["q"], state)


def pcloud_from_redirect(url, state=None):
    """Z adresy, na kterou pCloud přesměroval (i ručně vložené), udělá účet."""
    part = urllib.parse.urlsplit(url)
    q = {k: v[0] for k, v in urllib.parse.parse_qs(part.fragment or part.query).items()}
    if q.get("error") or not q.get("access_token"):
        raise AuthError(q.get("error_description") or q.get("error") or "pCloud nevrátil přihlášení")
    if state is not None and q.get("state") != state:
        raise AuthError("Neplatná odpověď přihlášení")
    host = q.get("hostname") if q.get("hostname") in PCLOUD_HOSTS else \
        ("eapi.pcloud.com" if q.get("locationid") == "2" else "api.pcloud.com")
    acc = {"id": secrets.token_hex(4), "type": "pcloud", "host": host, "token": q["access_token"], "user": ""}
    c = PCloud(acc)
    acc["user"] = c.call("userinfo").get("email", "")
    try:
        p = c.scan()
        if p:
            acc["folder"] = p
    except CloudError as e:                           # najde se při prvním použití
        log.info("hledání složky: %s", e)
    return acc


def onedrive_auth_url(redirect, state, verifier):
    return OD_AUTH + "/authorize?" + urllib.parse.urlencode({
        "client_id": OD_CLIENT, "response_type": "code", "redirect_uri": redirect, "response_mode": "query",
        "scope": OD_SCOPES, "state": state, "code_challenge": _b64(hashlib.sha256(verifier.encode()).digest()),
        "code_challenge_method": "S256", "prompt": "select_account"})


def login_onedrive(open_url, cancel=None, timeout=900):
    verifier, state = _b64(secrets.token_bytes(48)), _b64(secrets.token_bytes(16))
    res = {}
    done = threading.Event()

    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            q = {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).items()}
            if "code" not in q and "error" not in q:
                return self.send_error(404)
            b = _page("code" in q, "OneDrive")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)
            res.update(q)
            done.set()

    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    redirect = f"http://localhost:{srv.server_port}"
    try:
        open_url(onedrive_auth_url(redirect, state, verifier))
        end = time.monotonic() + timeout
        while not done.wait(.3):
            if time.monotonic() > end or (cancel is not None and cancel.is_set()):
                raise CloudError("Přihlášení bylo zrušeno nebo vypršel čas.")
        time.sleep(.2)
    finally:
        srv.shutdown()
        srv.server_close()
    return onedrive_from_code(res, state, verifier, redirect)


def onedrive_from_code(q, state, verifier, redirect):
    if q.get("state") != state:
        raise AuthError("Neplatná odpověď přihlášení")
    if q.get("error"):
        raise AuthError(q.get("error_description") or q["error"])
    t = _token({"client_id": OD_CLIENT, "grant_type": "authorization_code", "code": q["code"],
                "redirect_uri": redirect, "code_verifier": verifier, "scope": OD_SCOPES})
    acc = {"id": secrets.token_hex(4), "type": "onedrive", "refresh": t.get("refresh_token", ""), "user": "", "wide": True}
    od = OneDrive(acc)
    od._keep(t)
    try:
        o = (od._get("/me/drive?$select=owner").get("owner") or {}).get("user") or {}
        acc["user"] = o.get("displayName") or o.get("email") or "OneDrive"
    except CloudError:
        acc["user"] = "OneDrive"
    acc["refresh"] = od.acc.get("refresh", acc["refresh"])
    try:
        p = od.scan()
        if p:
            acc["folder"] = p
    except CloudError as e:                           # najde se při prvním použití
        log.info("hledání složky: %s", e)
    return acc


def _token(form):
    req = urllib.request.Request(OD_AUTH + "/token", data=urllib.parse.urlencode(form).encode(), headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read(500_000))
    except urllib.error.HTTPError as e:
        try:
            d = json.loads(e.read(100_000))
        except ValueError:
            d = {}
        if d.get("error") in ("invalid_grant", "interaction_required"):
            raise AuthError("Přihlášení k OneDrivu vypršelo – přihlaste se znovu" if form.get("grant_type") == "refresh_token" else
                            "Microsoft přihlášení nepřijal: " + (d.get("error_description") or d["error"]).splitlines()[0]) from e
        raise CloudError((d.get("error_description") or f"HTTP {e.code}").splitlines()[0]) from e
    except OSError as e:
        raise CloudError(str(getattr(e, "reason", e))) from e


def target_folder(path):
    """Složka, kterou uživatel vybral → kam se Kinosál uloží: do vybrané „Kinosál“, jinak do nové složky v ní."""
    import unicodedata
    last = path.strip("/").rpartition("/")[2]
    plain = "".join(x for x in unicodedata.normalize("NFD", last) if not unicodedata.combining(x)).casefold()
    return path.strip("/") if plain == "kinosal" else (path.strip("/") + "/Kinosál").strip("/")


def folder_label(acc):
    if acc.get("type") == "pcloud":
        return acc.get("folder") or ROOT
    return acc.get("folder") or f"Aplikace › … › {ROOT}"


def label(acc):
    return f"{'pCloud' if acc.get('type') == 'pcloud' else 'OneDrive'}" + (f" ({acc['user']})" if acc.get("user") else "")


def make(acc, on_change=None):
    return PCloud(acc) if acc.get("type") == "pcloud" else OneDrive(acc, on_change)


# ---------------------------------------------------------------- společné rozhraní
def _size(local):
    return local.size if hasattr(local, "size") else os.path.getsize(local)


class _Body:
    """Tělo požadavku čtené po blocích s hlášením průběhu."""

    def __init__(self, head, path, tail, size, progress, start=0, length=None):
        self.head, self.tail, self.size, self.progress = head, tail, size, progress
        self.f = path.open() if hasattr(path, "size") else open(path, "rb")
        self.f.seek(start)
        self.left = size - start if length is None else length
        self.sent = start

    def read(self, n=65536):
        if self.head:
            b, self.head = self.head[:n], self.head[n:]
            return b
        if self.f is not None and self.left > 0:
            b = self.f.read(min(n, self.left))
            if b:
                self.left -= len(b)
                self.sent += len(b)
                if self.progress:
                    self.progress(self.sent, self.size)
                return b
        if self.f is not None:
            self.f.close()
            self.f = None
        if self.tail:
            b, self.tail = self.tail[:n], self.tail[n:]
            return b
        return b""

    def close(self):
        if self.f is not None:
            self.f.close()
            self.f = None


class Cloud:
    """Rozhraní: list/read/write/upload/delete/link; cesty relativní ke složce Kinosálu.

    Složka je v každém cloudu jedna na všechno (videa na cestu, databáze, metadata) a dá se přesunout. Ostatní zařízení
    si ji po přesunu najdou sama, viz scan() u jednotlivých služeb."""
    kind = ""
    _scans = {}                         # účet → kdy se naposledy hledala přesunutá složka

    def _moved(self, force=False):
        """Složka na svém místě není → zkusit ji najít jinde. True = nalezena, operaci zopakovat."""
        if self._here():
            return False
        if not force and time.time() - self._scans.get(self.acc["id"], 0) < 300:
            return False
        self._scans[self.acc["id"]] = time.time()
        p = self.scan()
        if not p or p == self.folder:
            return False
        log.info("složka Kinosálu je teď %s", p)
        self._set_folder(p)
        return True

    def _set_folder(self, p):
        self.acc["folder"] = p
        if SAVE:
            SAVE()

    def set_up(self):
        """Má už Kinosál v tomhle cloudu svou složku? (najde i přesunutou)"""
        return self._here() or self._moved(force=True)

    def move_root(self, target):
        """Přesune složku Kinosálu i s obsahem. Je to jen přejmenování v cloudu, nic se nenahrává znovu."""
        import unicodedata

        def same(s):
            return unicodedata.normalize("NFC", s).casefold()
        want = [unicodedata.normalize("NFC", x.strip()) for x in target.replace("\\", "/").split("/") if x.strip()]
        if not want or any(x in (".", "..") for x in want):
            raise CloudError("Zadejte název složky, třeba Databáze/Kinosál.")
        here = self.set_up()
        at, found = "", True
        for part in want:                             # existující složky použít tak, jak jsou napsané
            have = self.folders(at) if found else []
            hit = next((n for n in have if n == part), None) or next((n for n in have if same(n) == same(part)), None)
            found = hit is not None
            at = f"{at}/{hit or part}".strip("/")
        new, old = at, self.folder
        if new == old and here:
            return new
        if here and old and (new + "/").startswith(old + "/"):
            raise CloudError("Složku nejde přesunout do ní samotné.")
        if found:
            inside = self._ls(new)
            if any(n == "na-cestu" for n, _d in inside):
                raise CloudError(f"Ve složce {new} už Kinosál jednou je.")
            if inside:
                raise CloudError(f"Složka {new} není prázdná. Zadejte novou, třeba {new}/Kinosál.")
        up = ""
        for part in new.split("/")[:-1]:
            up = f"{up}/{part}".strip("/")
            self._mk(up)
        if here:
            if found:
                self._rm_empty(new)
            self._relocate(new)
        else:
            self._mk(new)
        self._mk(new + "/na-cestu")
        self._announce(new)
        self._set_folder(new)
        return new

    def list_dir(self, rel):            # → [(jméno, složka?, velikost, čas změny)]
        raise NotImplementedError

    def read(self, rel):                # → bytes, Missing když není
        raise NotImplementedError

    def write(self, rel, data):
        raise NotImplementedError

    def upload(self, rel, local, progress=None):
        raise NotImplementedError

    def delete(self, rel):
        raise NotImplementedError

    def link(self, rel):                # přímá adresa pro přehrání (platí několik hodin)
        raise NotImplementedError

    def makedirs(self, rel):
        raise NotImplementedError

    # kompatibilita se Samba zdrojem (sync.py / nas.py)
    def open(self, rel):
        import io
        return io.BytesIO(self.read(rel))

    def write_bytes(self, rel, data):
        self.write(rel, data)


# ---------------------------------------------------------------- pCloud
class PCloud(Cloud):
    kind = "pcloud"

    def __init__(self, acc):
        self.acc = acc

    # --- složka Kinosálu: výchozí /Kinosal, dá se přesunout (Nastavení → Mimo domov). Kde je, se pozná podle podsložky
    # „na-cestu“ – ostatní zařízení si ji po přesunu najdou sama, nic se na nich nenastavuje.
    @property
    def folder(self):
        return self.acc.get("folder") or ROOT

    def _exists(self, path):
        try:
            self.call("listfolder", path=path, nofiles=1)
            return True
        except Missing:
            return False

    def scan(self):
        """Najde složku Kinosálu kdekoli v pCloudu; vrátí cestu bez úvodního lomítka, nebo None."""
        hits = []

        def walk(node, at):
            for c in node.get("contents") or []:
                if c.get("isfolder"):
                    if c["name"] == "na-cestu" and at:
                        hits.append(at)
                    walk(c, f"{at}/{c['name']}".strip("/"))
        try:
            walk(self.call("listfolder", path="/", recursive=1, nofiles=1)["metadata"], "")
        except AuthError:
            raise
        except CloudError:                    # celý kořen naráz pCloud někdy odmítne → po složkách
            for c in self.call("listfolder", path="/", nofiles=1)["metadata"].get("contents", []):
                if c.get("isfolder"):
                    walk({"contents": [self.call("listfolder", path="/" + c["name"], recursive=1, nofiles=1)["metadata"]]}, "")
        hits.sort(key=lambda p: (p == ROOT, p.count("/"), p))      # přesunutá má přednost před výchozí
        return hits[0] if hits else None

    def _rooted(self, method, rel, **kw):
        try:
            return self.call(method, path=self._p(rel), **kw)
        except Missing:
            if self._moved():
                return self.call(method, path=self._p(rel), **kw)
            raise

    # základní operace s cestami od kořene pCloudu
    def _here(self):
        return self._exists("/" + self.folder)

    def _ls(self, path):
        return [(c["name"], bool(c.get("isfolder"))) for c in
                self.call("listfolder", path="/" + path)["metadata"].get("contents", [])]

    def folders(self, path):
        r = self.call("listfolder", path="/" + path.strip("/"), nofiles=1)["metadata"].get("contents", [])
        return sorted((c["name"] for c in r if c.get("isfolder")), key=str.casefold)

    def _mk(self, path):
        self.call("createfolderifnotexists", path="/" + path)

    def _rm_empty(self, path):
        self.call("deletefolder", path="/" + path)

    def _relocate(self, new):
        self.call("renamefolder", path="/" + self.folder, topath="/" + new)

    def _announce(self, new):
        pass                            # ostatní zařízení složku najdou podle podsložky „na-cestu“

    def _url(self, method):
        return f"{self.acc.get('scheme', 'https')}://{self.acc['host']}/{method}"

    def _p(self, rel):
        return "/" + "/".join(x for x in (self.folder, rel.strip("/")) if x)

    def call(self, method, **params):
        params = {k: v for k, v in params.items() if v is not None}
        params["access_token"] = self.acc["token"]
        for attempt in range(5):
            req = urllib.request.Request(self._url(method), urllib.parse.urlencode(params).encode(),
                                         {"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA})
            try:
                with urllib.request.urlopen(req, timeout=60) as r:
                    res = json.load(r)
            except (OSError, ValueError) as e:
                if attempt < 3:
                    time.sleep(2 ** attempt)
                    continue
                raise CloudError(str(getattr(e, "reason", e))) from None
            code = res.get("result", -1)
            if code == 0:
                return res
            if code in (4000, 5000, 5001) and attempt < 4:
                time.sleep(min(2 ** attempt * 2, 30))
                continue
            if code in (1000, 2000, 2094, 2095):
                raise AuthError("Přihlášení k pCloudu vypršelo – přihlaste se znovu")
            if code in (2005, 2009, 2002):
                raise Missing(res.get("error", "nenalezeno"))
            raise CloudError(f"pCloud: {res.get('error', code)}")
        raise CloudError("pCloud nestíhá")

    def makedirs(self, rel):
        if self._exists("/" + self.folder) or self._moved(force=True):
            at = "/" + self.folder
        else:
            if not self.acc.get("folder"):            # Kinosál v tomhle pCloudu ještě není
                self.acc["folder"] = PC_DEFAULT
                if SAVE:
                    SAVE()
            at = ""
            for part in self.folder.split("/") + ["na-cestu"]:
                at += "/" + part
                self.call("createfolderifnotexists", path=at)
            at = "/" + self.folder
        for part in [x for x in rel.split("/") if x]:
            at += "/" + part
            self.call("createfolderifnotexists", path=at)

    def list_dir(self, rel):
        r = self._rooted("listfolder", rel)
        return [(c["name"], bool(c.get("isfolder")), int(c.get("size", 0)), _t(c.get("modified")))
                for c in r["metadata"].get("contents", [])]

    def link(self, rel):
        r = self._rooted("getfilelink", rel)
        return f"{self.acc.get('scheme', 'https')}://{r['hosts'][0]}{r['path']}"

    def read(self, rel):
        u = self.link(rel)
        try:
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=60) as r:
                return r.read()
        except OSError as e:
            raise CloudError(str(getattr(e, "reason", e))) from e

    def write(self, rel, data):
        import tempfile
        with tempfile.NamedTemporaryFile(delete=False) as f:
            f.write(data)
        try:
            self.upload(rel, f.name)
        finally:
            os.unlink(f.name)

    def upload(self, rel, local, progress=None):
        parent, _, name = rel.strip("/").rpartition("/")
        try:
            self.makedirs(parent)
        except CloudError:
            pass
        size = _size(local)
        q = {"path": self._p(parent), "filename": name, "nopartial": 1, "access_token": self.acc["token"]}
        boundary = "----kinosal" + secrets.token_hex(12)
        safe = name.replace('"', "%22").replace("\r", "").replace("\n", "")
        head = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{safe}"\r\n'
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{boundary}--\r\n".encode()
        url = self._url("uploadfile") + "?" + urllib.parse.urlencode(q)
        last = None
        for attempt in range(3):
            body = _Body(head, local, tail, size, progress)
            req = urllib.request.Request(url, body, {"Content-Type": f"multipart/form-data; boundary={boundary}",
                                                     "Content-Length": str(len(head) + size + len(tail)),
                                                     "User-Agent": UA}, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=300) as r:
                    res = json.load(r)
            except (OSError, ValueError) as e:
                last = e
                time.sleep(2 ** attempt)
                continue
            finally:
                body.close()
            if res.get("result") == 0:
                return
            if res.get("result") in (4000, 5000, 5001):
                time.sleep(2 ** attempt)
                continue
            raise CloudError(f"pCloud: {res.get('error', res.get('result'))}")
        raise CloudError(f"Nahrávání do pCloudu se nepodařilo ({last})")

    def delete(self, rel):
        try:
            self._rooted("deletefile", rel)
        except Missing:
            pass

    def delete_dir(self, rel):
        try:
            self._rooted("deletefolderrecursive", rel)
        except Missing:
            pass

    def quota(self):
        u = self.call("userinfo")
        return int(u.get("usedquota", 0)), int(u.get("quota", 0))


def _t(s):
    if not s:
        return 0.0
    try:
        import email.utils
        return email.utils.parsedate_to_datetime(s).timestamp()
    except (TypeError, ValueError):
        try:
            return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).timestamp()
        except ValueError:
            return 0.0


# ---------------------------------------------------------------- OneDrive
class OneDrive(Cloud):
    kind = "onedrive"
    PART = 320 * 1024 * 32           # 10 MiB, musí být násobek 320 KiB

    def __init__(self, acc, on_change=None):
        self.acc = acc
        self.on_change = on_change   # zavolá se, když Microsoft vydá nový obnovovací token (uložit nastavení)
        self._access = None
        self._lock = threading.Lock()

    def _keep(self, t):
        if t.get("refresh_token") and t["refresh_token"] != self.acc.get("refresh"):
            self.acc["refresh"] = t["refresh_token"]
            if self.on_change:
                try:
                    self.on_change()
                except Exception:
                    pass
        self._access = (t["access_token"], time.time() + int(t.get("expires_in", 3600)) - 120)

    def token(self):
        with self._lock:
            if self._access and time.time() < self._access[1]:
                return self._access[0]
            if not self.acc.get("refresh"):
                raise AuthError("Přihlaste se k OneDrivu")
            self._keep(_token({"client_id": OD_CLIENT, "grant_type": "refresh_token",
                               "refresh_token": self.acc["refresh"],
                               "scope": OD_SCOPES if self.acc.get("wide") else OD_SCOPES_OLD}))
            return self._access[0]

    def _req(self, url, method="GET", data=None, headers=None, again=True, timeout=30):
        u = url if url.startswith("http") else GRAPH + url
        h = {"User-Agent": UA, "Authorization": "Bearer " + self.token(), **(headers or {})}
        req = urllib.request.Request(u, data=data, method=method, headers=h)
        try:
            return urllib.request.urlopen(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            if e.code == 401 and again:
                self._access = None
                return self._req(url, method, data, headers, False, timeout)
            if e.code in (429, 503) and again:
                time.sleep(min(20, int(e.headers.get("Retry-After") or 2)))
                return self._req(url, method, data, headers, False, timeout)
            if e.code == 404:
                raise Missing(u) from e
            try:
                d = json.loads(e.read(100_000)).get("error") or {}
                why = f"{d.get('code', '')}: {d.get('message', '')}".strip(": ")[:200]
            except (ValueError, OSError, AttributeError):
                why = ""
            (log.debug if e.code == 409 else log.warning)("OneDrive HTTP %s %s %s: %s", e.code, method, urllib.parse.urlsplit(u).path, why)
            if e.code == 401:
                raise AuthError(f"Přihlášení k OneDrivu neplatí, odhlaste se a přihlaste znovu ({why or 401})") from e
            if e.code == 403 and self.folder and not self.acc.get("wide"):
                raise AuthError(f"Složka Kinosálu je teď na OneDrivu v „{self.folder}“. Přihlaste se k OneDrivu znovu, "
                                "aby do ní tohle zařízení smělo zapisovat.") from e
            raise CloudError(f"OneDrive HTTP {e.code}" + (f" ({why})" if why else "")) from e
        except OSError as e:
            raise CloudError(str(getattr(e, "reason", e))) from e

    def _get(self, url):
        with self._req(url) as r:
            return json.loads(r.read(30_000_000) or b"{}")

    # --- složka Kinosálu: "" = ve složce aplikace (Aplikace/…/Kinosal), jinak cesta od kořene OneDrivu
    @property
    def folder(self):
        return self.acc.get("folder") or ""

    @staticmethod
    def _abs(path):
        q = urllib.parse.quote(path.strip("/"))
        return f"/me/drive/root:/{q}:" if q else "/me/drive/root"

    def _there(self, url):
        try:
            self._get(url)
            return True
        except Missing:
            return False

    def _here(self):
        return self._there(self._item(""))

    def scan(self):
        try:
            u = self._get(f"{APPROOT}:/{OD_WHERE}:").get("@microsoft.graph.downloadUrl")
            with urllib.request.urlopen(urllib.request.Request(u, headers={"User-Agent": UA}), timeout=30) as r:
                return json.loads(r.read(10_000)).get("folder") or None
        except Missing:
            return None
        except (OSError, ValueError, AttributeError) as e:
            raise CloudError(f"OneDrive: {e}") from e

    def _children(self, url):
        out = []
        url += "/children?$top=200&$select=name,size,folder,file,lastModifiedDateTime"
        while url:
            d = self._get(url)
            out += d.get("value", [])
            url = d.get("@odata.nextLink")
        return out

    def _ls(self, path):
        return [(i["name"], "folder" in i) for i in self._children(self._abs(path))]

    def folders(self, path):
        return sorted((n for n, d in self._ls(path) if d), key=str.casefold)

    def _mk(self, path):
        parent, _, name = path.strip("/").rpartition("/")
        self._child(self._abs(parent), name)

    def _child(self, parent_url, name):
        body = json.dumps({"name": name, "folder": {}, "@microsoft.graph.conflictBehavior": "fail"}).encode()
        try:
            self._req(parent_url + "/children", "POST", body, {"Content-Type": "application/json"}).close()
        except CloudError as e:
            if "HTTP 409" not in str(e):
                raise

    def _rm_empty(self, path):
        self._req(self._abs(path), "DELETE").close()

    def _relocate(self, new):
        parent, _, name = new.rpartition("/")
        i = self._get(self._item(""))["id"]
        body = {"name": name, "parentReference": {"id": self._get(self._abs(parent))["id"]}}
        self._req(f"/me/drive/items/{i}", "PATCH", json.dumps(body).encode(), {"Content-Type": "application/json"}).close()
        self._made = set()

    def _announce(self, new):
        self._req(f"{APPROOT}:/{OD_WHERE}:/content", "PUT", json.dumps({"folder": new}, ensure_ascii=False).encode(),
                  {"Content-Type": "application/json"}).close()

    def move_root(self, target):
        if not self.acc.get("wide"):
            raise AuthError("OneDrive potřebuje nové přihlášení, aby Kinosál směl zapisovat do vybrané složky.")
        return super().move_root(target)

    def _rooted(self, fn):
        try:
            return fn()
        except Missing:
            if self._moved():
                return fn()
            raise

    def _item(self, rel):
        q = urllib.parse.quote("/".join(x for x in (self.folder or ROOT, rel.strip("/")) if x))
        return f"/me/drive/root:/{q}:" if self.folder else f"{APPROOT}:/{q}:"

    def makedirs(self, rel):
        # složka zmizela (přesunuta z jiného zařízení)? → nezakládat ji znovu na starém místě
        if not self._here():
            self._made = set()
            self._moved(force=True)
        top = "/me/drive/root" if self.folder else APPROOT
        parts = [x for x in f"{self.folder or ROOT}/{rel}".split("/") if x]
        for i, part in enumerate(parts):
            parent = "/".join(parts[:i + 1])
            if parent in getattr(self, "_made", set()):
                continue
            up = "/".join(parts[:i])
            self._child(top if not up else f"{top}:/{urllib.parse.quote(up)}:", part)
            self._made = getattr(self, "_made", set()) | {parent}

    def list_dir(self, rel):
        return [(i["name"], "folder" in i, int(i.get("size") or 0), _t(i.get("lastModifiedDateTime")))
                for i in self._rooted(lambda: self._children(self._item(rel)))]

    def link(self, rel):
        u = self._rooted(lambda: self._get(self._item(rel))).get("@microsoft.graph.downloadUrl")
        if not u:
            raise Missing(rel)
        return u

    def read(self, rel):
        # ne přes /content: to přesměruje na jiný server a urllib by mu poslal i přihlášení, které on odmítne (401)
        try:
            with urllib.request.urlopen(urllib.request.Request(self.link(rel), headers={"User-Agent": UA}), timeout=60) as r:
                return r.read()
        except OSError as e:
            raise CloudError(f"OneDrive: soubor nejde stáhnout ({getattr(e, 'reason', e)})") from e

    def write(self, rel, data):
        self.makedirs(rel.strip("/").rpartition("/")[0])
        self._req(self._item(rel) + "/content", "PUT", data, {"Content-Type": "application/octet-stream"}).close()

    def upload(self, rel, local, progress=None):
        parent = rel.strip("/").rpartition("/")[0]
        self.makedirs(parent)
        body = json.dumps({"item": {"@microsoft.graph.conflictBehavior": "replace"}}).encode()
        with self._req(self._item(rel) + "/createUploadSession", "POST", body, {"Content-Type": "application/json"}) as r:
            url = json.loads(r.read())["uploadUrl"]
        size, at = _size(local), 0
        while at < size:
            n = min(self.PART, size - at)
            for attempt in range(5):
                body = _Body(b"", local, b"", size, progress, at, n)
                req = urllib.request.Request(url, data=body, method="PUT", headers={
                    "User-Agent": UA, "Content-Length": str(n), "Content-Range": f"bytes {at}-{at + n - 1}/{size}"})
                try:
                    urllib.request.urlopen(req, timeout=300).close()
                    break
                except OSError as e:
                    code = getattr(e, "code", 0)
                    if code == 416 and attempt:
                        break
                    if attempt == 4 or (400 <= code < 500 and code not in (408, 429)):
                        raise CloudError(f"Nahrávání na OneDrive selhalo ({e})") from e
                    time.sleep(1 + 2 * attempt)
                finally:
                    body.close()
            at += n

    def delete(self, rel):
        try:
            self._rooted(lambda: self._req(self._item(rel), "DELETE")).close()
        except Missing:
            pass

    delete_dir = delete

    def quota(self):
        q = self._get("/me/drive?$select=quota").get("quota") or {}
        return int(q.get("used", 0)), int(q.get("total", 0))


# ---------------------------------------------------------------- databáze Kinosálu v cloudu
SAVE = None          # aplikace sem dá funkci, která uloží nastavení (OneDrive občas vydá nový obnovovací token)


class CloudSource:
    """Stejné rozhraní jako Samba zdroj (list_dir / open / write_bytes) – pro databázi v pCloudu / na OneDrivu."""
    is_cloud = True

    def __init__(self, cfg):
        self.cfg = cfg
        self.c = make(cfg["acc"], lambda: SAVE and SAVE())
        self.base = (cfg.get("path") or "").strip("/")

    def _r(self, rel):
        return "/".join(x for x in (self.base, rel.strip("/")) if x)

    def list_dir(self, rel):
        return self.c.list_dir(self._r(rel))

    def open(self, rel):
        import io
        return io.BytesIO(self.c.read(self._r(rel)))

    def write_bytes(self, rel, data):
        self.c.write(self._r(rel), data)

    def makedirs(self, rel):
        self.c.makedirs(self._r(rel))
