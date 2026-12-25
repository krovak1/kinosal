"""Společná databáze Kinosálu na NASu (PC ↔ Android ↔ další zařízení) – kromě průběhu sledování (sync.py):

  kinosal-sync/
    <zařízení>.json            průběh sledování (sync.py)
    matches/<zařízení>.json    rozpoznané soubory: cesta ve sdílení → TMDB (i ruční opravy)
    tmdb/<jazyk>/<dotaz>.json  odpovědi TMDB (metadata filmů, seriálů, řad, kolekcí, herců)
    img/<velikost>/<soubor>    plakáty a fotky z TMDB
    settings/common.json       společné nastavení (zdroje, TMDB klíč, jazyk, karta Domů)
    settings/pc.json           ostatní nastavení PC verze (pro obnovu po čisté instalaci)

Stejný formát čte a zapisuje Android verze (Nas.kt). Přístup přes síť je „pojistkou“ – když NAS
neodpovídá, na 5 minut se nepoužívá a vše jde postaru přímo z TMDB.
"""
import hashlib
import json
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from .sources import make_source

log = logging.getLogger("kinosal.nas")
ROOT = "kinosal-sync"

_cfg = None
_down_until = 0.0
_lock = threading.Lock()
_made = set()
_pool = ThreadPoolExecutor(2, thread_name_prefix="kinosal-nas")
_local = threading.local()


def configure(settings):
    """Nastaví složku na NASu (z nastavení „sync_location“); None = nepoužívat."""
    global _cfg
    from .sync import target_cfg
    cfg = target_cfg(settings) if settings.get("sync_progress", True) else None
    with _lock:
        if cfg != _cfg:
            _cfg = cfg
            _made.clear()
            _local.__dict__.clear()


def enabled():
    return _cfg is not None and time.time() >= _down_until


def _src():
    s = getattr(_local, "src", None)
    if s is None or getattr(_local, "cfg", None) is not _cfg:
        s = make_source(_cfg)
        _local.src, _local.cfg = s, _cfg
    return s


def _fail(e):
    global _down_until
    msg = str(e).lower()
    if any(w in msg for w in ("timed out", "timeout", "connection", "unreachable", "refused", "network", "broken pipe")):
        _down_until = time.time() + 300
        log.info("NAS nedostupný (%s) – 5 min bez společné databáze", e)


def _missing(e):
    from .cloud import Missing
    if isinstance(e, Missing):
        return True
    msg = f"{type(e).__name__} {e}".lower()
    return any(w in msg for w in ("no such file", "not found", "object_name_not_found", "path_not_found",
                                  "filenotfound", "0xc0000034", "0xc000003a", "status_object"))


def ensure_dir(rel):
    if rel in _made:
        return
    src = _src()
    if getattr(src, "is_cloud", False):
        try:
            src.makedirs(f"{ROOT}/{rel}")
            _made.add(rel)
        except Exception as e:
            log.debug("mkdir %s: %s", rel, e)
        return
    try:
        smb = src._connect()
        smb.makedirs(src.unc(f"{ROOT}/{rel}"), exist_ok=True, port=src.port)
        _made.add(rel)
    except Exception as e:
        log.debug("mkdir %s: %s", rel, e)


def read_bytes(rel):
    """Obsah souboru v kinosal-sync/…, nebo None (neexistuje / NAS nedostupný)."""
    if not enabled():
        return None
    try:
        with _src().open(f"{ROOT}/{rel}") as fh:
            return fh.read()
    except Exception as e:
        if not _missing(e):
            _fail(e)
        return None


def write_bytes(rel, data):
    if not enabled():
        return False
    try:
        d = rel.rsplit("/", 1)[0] if "/" in rel else ""
        if d:
            ensure_dir(d)
        _src().write_bytes(f"{ROOT}/{rel}", data)
        return True
    except Exception as e:
        log.info("zápis %s: %s", rel, e)
        _fail(e)
        return False


def read_json(rel):
    b = read_bytes(rel)
    if not b:
        return None
    try:
        return json.loads(b.decode("utf-8"))
    except Exception:
        return None


def write_json(rel, obj):
    return write_bytes(rel, json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def list_names(rel):
    if not enabled():
        return []
    try:
        return [n for n, is_dir, *_ in _src().list_dir(f"{ROOT}/{rel}") if not is_dir]
    except Exception as e:
        if not _missing(e):
            _fail(e)
        return []


def later(fn, *a):
    """Zápis na pozadí (nezdržuje stahování ani přehrávání)."""
    if enabled():
        _pool.submit(_safe, fn, *a)


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        log.debug("nas na pozadí: %s", e)


# ---------------------------------------------------------------- obrázky z TMDB
def _img_rel(size, tmdb_path):
    name = re.sub(r"[^A-Za-z0-9._-]", "_", (tmdb_path or "").strip("/"))
    return f"img/{size}/{name}" if name else None


def get_image(size, tmdb_path):
    rel = _img_rel(size, tmdb_path)
    return read_bytes(rel) if rel else None


def put_image(size, tmdb_path, data):
    rel = _img_rel(size, tmdb_path)
    if rel and data:
        later(write_bytes, rel, data)


# ---------------------------------------------------------------- odpovědi TMDB
_CACHEABLE = re.compile(r"^/(movie|tv|collection|person)/\d+(/season/\d+)?(/[a-z_]+)?$")
TTL = {"movie": 60, "collection": 60, "person": 60, "tv": 7, "season": 7}      # dní


def _tmdb_rel(path, params):
    lang = re.sub(r"[^A-Za-z-]", "", params.get("language") or "xx") or "xx"
    name = path.strip("/").replace("/", "_")
    return f"tmdb/{lang}/{name}.json"


def tmdb_cacheable(path):
    return bool(_CACHEABLE.match(path))


def tmdb_get(path, params):
    """Uložená odpověď TMDB, pokud je čerstvá a obsahuje všechny požadované přílohy (append_to_response)."""
    d = read_json(_tmdb_rel(path, params))
    if not isinstance(d, dict):
        return None
    kind = "season" if "/season/" in path else path.strip("/").split("/")[0]
    if time.time() - float(d.get("_kinosal_t", 0)) > TTL.get(kind, 30) * 86400:
        return None
    for k in (params.get("append_to_response") or "").split(","):
        k = k.strip()
        if k and k not in d:
            return None
    d = dict(d)
    d.pop("_kinosal_t", None)
    return d


def tmdb_put(path, params, data):
    if not isinstance(data, dict):
        return
    rel = _tmdb_rel(path, params)

    def run():
        old = read_json(rel)
        merged = dict(old) if isinstance(old, dict) else {}
        merged.update(data)                    # sjednotit přílohy, které chtějí PC i Android
        merged["_kinosal_t"] = time.time()
        write_json(rel, merged)
    later(run)


# ---------------------------------------------------------------- rozpoznané soubory
def write_matches(device, items):
    digest = hashlib.sha1(json.dumps(items, sort_keys=True).encode()).hexdigest()
    return digest, write_json(f"matches/{device}.json", {"v": 1, "updated": time.time(), "items": items})


def read_all_matches(me):
    """{cesta ve sdílení: položka} sloučené ze všech ostatních zařízení (ruční oprava > automatická, novější > starší)."""
    out = {}
    for n in list_names("matches"):
        if not n.endswith(".json") or n[:-5] == me:
            continue
        d = read_json(f"matches/{n}") or {}
        for e in d.get("items") or []:
            f = e.get("f")
            if not f or not e.get("k"):
                continue
            cur = out.get(f)
            if cur is None or (e.get("m", 0), e.get("t", 0)) > (cur.get("m", 0), cur.get("t", 0)):
                out[f] = e
    return out
