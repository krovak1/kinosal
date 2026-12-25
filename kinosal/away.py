"""Přehrávání mimo domov (bez Qt): požadavek na server přes pCloud / OneDrive, stav a čtení videa z cloudu.

Klient (notebook i mobil) zapíše požadavek, server doma video nahraje a klient ho odsud přehraje jako stream.
Id požadavku je „<čas>-<otisk sdílení a cesty>“ – podle otisku se dá už nahrané video najít jediným výpisem.
Předpona „z“ = příprava dalšího dílu předem; server ji bere až po požadavcích, na které někdo čeká.
"""
import hashlib
import json
import logging
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.request

from . import cloud
from .server.core import BASE

log = logging.getLogger("kinosal.away")
QUIET_S = 90          # po téhle době bez odpovědi serveru to klient řekne


def reachable(cfg, timeout=2.0):
    """Vidím odsud úložiště s videi? (doma ano, v lese na 5G ne)"""
    if cfg.get("type") == "local":
        import os
        return os.path.isdir(os.path.expanduser(cfg.get("folder", "")))
    try:
        socket.create_connection((cfg.get("host", "").strip().strip("\\/"), int(cfg.get("port") or 445)), timeout).close()
        return True
    except OSError:
        return False


def ref(cfg, rel):
    """Čím se video na serveru najde. Místní složky (type=local) server nezná → None."""
    if not cfg or cfg.get("type", "smb") != "smb":
        return None
    base = (cfg.get("path") or "").replace("\\", "/").strip("/")
    return {"share": (cfg.get("share") or "").strip().strip("\\/"), "host": (cfg.get("host") or "").strip().strip("\\/"),
            "path": "/".join(x for x in (base, rel.strip("/")) if x)}


def digest(r):
    s = unicodedata.normalize("NFC", f"{r['share']}/{r['path']}").lower()
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:12]


def find(c, r):
    """(id, stav) posledního požadavku na totéž video, jinak (None, None)."""
    d = "-" + digest(r)
    names = set()
    for folder in ("stav", "pozadavky"):
        try:
            names |= {n[:-5] for n, is_dir, *_ in c.list_dir(f"{BASE}/{folder}") if not is_dir and n.endswith(d + ".json")}
        except cloud.Missing:
            pass
    hits = sorted(names, key=lambda n: n.lstrip("z"))
    return (hits[-1], status(c, hits[-1])) if hits else (None, None)


def status(c, rid):
    """Stav ze serveru, None = server se ještě neozval."""
    try:
        return json.loads(c.read(f"{BASE}/stav/{rid}.json"))
    except (cloud.Missing, ValueError):
        return None


def request(c, r, title, auto=False):
    rid = f"{'z' if auto else ''}{int(time.time() * 1000)}-{digest(r)}"
    c.write(f"{BASE}/pozadavky/{rid}.json", json.dumps(
        dict(r, v=1, id=rid, t=time.time(), title=title, device=socket.gethostname()), ensure_ascii=False).encode())
    return rid


def ensure(c, r, title, auto=False):
    """Vrátí (id, stav) hotového či rozdělaného požadavku; když žádný není (nebo skončil chybou), založí nový."""
    rid, st = find(c, r)
    if rid and st and st.get("state") == "error":
        delete(c, rid)
        rid = None
    if rid and rid.startswith("z") and not auto and not st:      # zatím jen předpříprava → předběhne ostatní
        delete(c, rid)
        rid = None
    return (rid, st) if rid else (request(c, r, title, auto), None)


def pick(mode, accounts, client):
    """Účet podle volby „Výchozí cloud“, None = zeptat se."""
    if mode == "space" and accounts:
        if len(accounts) == 1:
            return accounts[0]
        free = []
        for a in accounts:
            try:
                used, total = client(a).quota()
                free.append((total - used, a))
            except Exception as e:                    # nedostupný cloud se do výběru nepočítá
                log.info("místo v %s: %s", cloud.label(a), e)
        return max(free, key=lambda x: x[0])[1] if free else None
    return next((a for a in accounts if a.get("type") == mode), None)


def delete(c, rid):
    c.delete(f"{BASE}/pozadavky/{rid}.json")      # nejdřív požadavek: server podle toho pozná zrušení
    c.delete_dir(f"{BASE}/video/{rid}")
    c.delete(f"{BASE}/stav/{rid}.json")


# ---------------------------------------------------------------- čtení videa z cloudu
_links = {}
_links_lock = threading.Lock()


class CloudFile:
    """Soubor v cloudu čtený po částech (Range). Výpadek signálu, změna sítě i vypršelý odkaz řeší sám:
    naváže od stejného místa s čerstvým odkazem."""
    PATIENCE = 25          # s; déle to nezkouší a chybu předá výš (přehrávač pak čeká na signál)

    def __init__(self, c, rel, size):
        self.c, self.rel, self.size, self.pos, self.r = c, rel, size, 0, None
        self.key = (c.acc["id"], rel)

    def seek(self, pos):
        if pos != self.pos:
            self.close()
        self.pos = pos

    def _link(self):
        with _links_lock:
            u, t = _links.get(self.key, (None, 0))
        if u is None or time.time() - t > 1800:
            u = self.c.link(self.rel)
            with _links_lock:
                _links[self.key] = (u, time.time())
        return u

    def _open(self):
        req = urllib.request.Request(self._link(), headers={"User-Agent": cloud.UA, "Range": f"bytes={self.pos}-"})
        r = urllib.request.urlopen(req, timeout=12)
        if self.pos and r.status != 206:
            r.close()
            raise OSError("cloud neumí číst od zadaného místa")
        self.r = r

    def read(self, n):
        n = min(n, self.size - self.pos)
        if n <= 0:
            return b""
        t0, wait = time.time(), 0.5
        while True:
            try:
                if self.r is None:
                    self._open()
                # read1: předat hned, co přišlo – na pomalém signálu se nečeká na celý blok
                b = self.r.read1(min(n, 256 * 1024))
                if b:
                    self.pos += len(b)
                    return b
                raise OSError("spojení skončilo předčasně")
            except cloud.Missing:
                raise
            except (OSError, cloud.CloudError, ValueError) as e:
                self.close()
                with _links_lock:
                    _links.pop(self.key, None)
                if time.time() - t0 > self.PATIENCE:
                    raise OSError(f"cloud: {e}") from e
                time.sleep(wait)
                wait = min(4, wait * 2)

    def close(self):
        if self.r is not None:
            try:
                self.r.close()
            except OSError:
                pass
            self.r = None


class CloudVideo:
    """Zdroj pro místní streamer: video a titulky jednoho hotového požadavku."""
    is_cloud = True

    def __init__(self, cfg):
        self.cfg = cfg
        self.c = cloud.make(cfg["acc"], lambda: cloud.SAVE and cloud.SAVE())

    def size(self, rel):
        n = self.cfg["sizes"].get(rel)
        if n is None:
            parent, _, name = rel.rpartition("/")
            n = next((s for x, _d, s, _t in self.c.list_dir(parent) if x == name), None)
            if n is None:
                raise cloud.Missing(rel)
            self.cfg["sizes"][rel] = n
        return n

    def open(self, rel):
        return CloudFile(self.c, rel, self.size(rel))

    def local_path(self, _rel):
        return None


def video_cfg(acc, st):
    return {"type": "cloudvideo", "id": "cloud", "acc": acc, "sizes": {st["file"]: int(st["size"])}}
