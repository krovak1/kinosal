"""Synchronizace knihovny přes NAS mezi PC a Androidem: rozpoznané soubory (i ruční opravy),
společné nastavení (zdroje, TMDB klíč, jazyk, karta Domů) a záloha nastavení PC pro obnovu po čisté instalaci.
Formát viz nas.py (stejný v Android verzi)."""
import hashlib
import json
import logging
import time
import uuid

from . import nas
from .sync import _share_path, device_id

log = logging.getLogger("kinosal.libsync")

COMMON = ("tmdb_key", "language", "home_layout")
NOT_IN_PC_BACKUP = set(COMMON) | {"sources", "device_id", "sync_hash", "common_hash", "common_t", "pc_hash",
                                  "window_geometry", "last_update_check", "sync_location", "sync_asked",
                                  "matches_hash", "clouds", "remote"}


def _h(obj):
    return hashlib.sha1(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


# ---------------------------------------------------------------- společné nastavení
def _src_out(s):
    return {"id": s.get("id"), "name": s.get("name", ""), "host": s.get("host", ""), "share": s.get("share", ""),
            "path": (s.get("path") or "").replace("\\", "/").strip("/"), "username": s.get("username", ""),
            "password": s.get("password", ""), "domain": s.get("domain", ""),
            "server_name": s.get("server_name", "")}


def _src_key(s):
    return (s.get("host", "").lower(), s.get("share", "").lower(), (s.get("path") or "").replace("\\", "/").strip("/").lower())


def _common_local(settings):
    return {"tmdb_key": settings.get("tmdb_key") or "", "language": settings.get("language") or "cs-CZ",
            "home_layout": settings.get("home_layout") or [],
            "sources": sorted((_src_out(s) for s in settings.sources() if s.get("type") == "smb"),
                              key=lambda s: _src_key(s))}


def _apply_common(settings, remote):
    """Převzít společné nastavení; vrací True, pokud se změnily zdroje (→ znovu skenovat)."""
    if remote.get("tmdb_key"):
        settings["tmdb_key"] = remote["tmdb_key"]
    if remote.get("language"):
        settings["language"] = remote["language"]
    if isinstance(remote.get("home_layout"), list):
        settings["home_layout"] = remote["home_layout"]
    old = settings.sources()
    by_key = {_src_key(s): s for s in old if s.get("type") == "smb"}
    new = [s for s in old if s.get("type") != "smb"]          # místní složky zůstávají jen na tomto PC
    for r in remote.get("sources") or []:
        if not r.get("host") or not r.get("share"):
            continue
        cur = by_key.get(_src_key(r))
        cfg = dict(cur) if cur else {"id": r.get("id") or uuid.uuid4().hex[:8], "type": "smb", "port": 445}
        cfg.update({"name": r.get("name") or f"{r['host']}/{r['share']}", "host": r["host"], "share": r["share"],
                    "path": r.get("path", ""), "username": r.get("username", ""), "password": r.get("password", ""),
                    "domain": r.get("domain", "")})
        if r.get("server_name"):
            cfg["server_name"] = r["server_name"]
        new.append(cfg)
    changed = sorted(map(_src_key, (s for s in old if s.get("type") == "smb"))) != \
        sorted(map(_src_key, (s for s in new if s.get("type") == "smb")))
    settings.data["sources"] = new
    return changed


def sync_settings(settings):
    """→ (převzato?, změnily se zdroje?)"""
    remote = nas.read_json("settings/common.json")
    local = _common_local(settings)
    digest = _h(local)
    last = settings.get("common_hash")
    took, src_changed = False, False
    fresh = last is None
    # porovnávat obsah (hash zapsaný Androidem se počítá jinak)
    rdig = _h({k: remote.get(k) for k in ("tmdb_key", "language", "home_layout", "sources")}) \
        if isinstance(remote, dict) else None
    if isinstance(remote, dict) and remote.get("hash") and rdig != digest and \
            (fresh or (digest == last and float(remote.get("t", 0)) > float(settings.get("common_t") or 0))):
        # čistá instalace nebo změna na jiném zařízení → převzít
        if fresh:
            mine = [s for s in settings.sources() if s.get("type") == "smb"]
            src_changed = _apply_common(settings, remote)
            known = {_src_key(s) for s in settings.sources()}
            settings.data["sources"] += [s for s in mine if _src_key(s) not in known]   # nic místního neztratit
            pc = nas.read_json("settings/pc.json") if not mine else None   # jen opravdu čistá instalace
            if isinstance(pc, dict):
                for k, v in pc.items():
                    if k not in NOT_IN_PC_BACKUP:
                        settings.data[k] = v
        else:
            src_changed = _apply_common(settings, remote)
        took = True
        local = _common_local(settings)
        digest = _h(local)
        if digest != rdig:                    # po sloučení se liší → zapsat sloučené
            nas.write_json("settings/common.json", dict(local, t=time.time(), hash=digest))
            settings["common_t"] = time.time()
        else:
            settings["common_t"] = float(remote.get("t", 0))
        settings["common_hash"] = digest
    elif digest != last or not isinstance(remote, dict):
        t = time.time()
        if nas.write_json("settings/common.json", dict(local, t=t, hash=digest)):
            settings["common_hash"], settings["common_t"] = digest, t
    # záloha ostatního nastavení PC (motiv, přehrávání, titulky, …) pro obnovu po čisté instalaci
    pc = {k: v for k, v in settings.data.items() if k not in NOT_IN_PC_BACKUP}
    ph = _h(pc)
    if ph != settings.get("pc_hash") and nas.write_json("settings/pc.json", pc):
        settings["pc_hash"] = ph
    settings.save()
    return took, src_changed


# ---------------------------------------------------------------- rozpoznané soubory
def _local_matches(db, settings):
    cfgs = {s["id"]: s for s in settings.sources() if s.get("type") == "smb"}
    rows = db.q("""SELECT m.id, m.source_id, m.rel_path, m.kind, m.tmdb_id, m.season, m.episode, m.match_state,
                          s.tmdb_id AS show_tmdb, s.title AS show_title
                   FROM media m LEFT JOIN shows s ON s.id = m.show_id""")
    out = []
    for r in rows:
        cfg = cfgs.get(r["source_id"])
        if not cfg:
            continue
        k = None
        if r["kind"] == "movie" and r["tmdb_id"]:
            k = f"movie:{r['tmdb_id']}"
        elif r["kind"] == "episode" and r["show_tmdb"] and r["season"] is not None and r["episode"] is not None:
            k = f"tv:{r['show_tmdb']}:{r['season']}:{r['episode']}"
        out.append((r, _share_path(cfg, r["rel_path"]), k))
    return out


def sync_matches(db, settings):
    """Zapíše vlastní shody a převezme ruční opravy z ostatních zařízení. → [(druh, tmdb_id)] k doplnění metadat."""
    me = device_id(settings)
    local = _local_matches(db, settings)
    remote = nas.read_all_matches(me)
    jobs = set()
    for r, f, k in local:
        e = remote.get(f)
        if not e or e.get("k") == k:
            continue
        # převzít: ruční opravu z jiného zařízení (pokud tady není ruční), nebo shodu pro nerozpoznaný soubor
        if not ((e.get("m") and r["match_state"] != "manual") or r["match_state"] in ("failed", "new")):
            continue
        p = e["k"].split(":")
        try:
            if p[0] == "movie":
                db.assign_movie(r["id"], int(p[1]))
                if not e.get("m"):
                    db.x("UPDATE media SET match_state='matched' WHERE id=?", (r["id"],))
                jobs.add(("movie", int(p[1])))
            elif p[0] == "tv" and len(p) == 4:
                sid = db.assign_show([r["id"]], int(p[1]), r["show_title"] or r["rel_path"].split("/")[0])
                db.x("UPDATE media SET season=?, episode=?, match_state=? WHERE id=? AND show_id=?",
                     (int(p[2]), int(p[3]), "manual" if e.get("m") else "matched", r["id"], sid))
                jobs.add(("tv", int(p[1])))
        except Exception as ex:
            log.info("shoda %s: %s", f, ex)
    if jobs:
        db.cleanup_shows()
        local = _local_matches(db, settings)
    items = sorted(({"f": f, "k": k, "m": 1 if r["match_state"] == "manual" else 0}
                    for r, f, k in local if k and r["match_state"] in ("matched", "manual")), key=lambda e: e["f"])
    digest = _h(items)
    if digest != settings.get("matches_hash"):
        for e in items:
            e["t"] = 0
        d, ok = nas.write_matches(me, items)
        if ok:
            settings["matches_hash"] = digest
            settings.save()
    return sorted(jobs)


def sync_all(db, settings):
    """Vše kromě průběhu (ten řeší sync.py). → dict pro UI."""
    nas.configure(settings)
    if not nas.enabled():
        return {}
    took, src_changed = sync_settings(settings)
    jobs = sync_matches(db, settings)
    return {"settings": took, "sources": src_changed, "jobs": jobs}
