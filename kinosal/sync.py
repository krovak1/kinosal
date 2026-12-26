"""Společná databáze sledování na NASu (PC ↔ Android ↔ další počítače).

Ve složce na NASu, kterou vyberete při prvním spuštění (na všech zařízeních stejnou), vzniká `kinosal-sync/`, kde má každé zařízení svůj soubor `<id zařízení>.json`
(každé zapisuje jen do svého → žádné kolize ani zamykání přes síť). Při spuštění, po přehrávání a pravidelně
každé zařízení přečte soubory ostatních a převezme novější stav (pokračovat od, zhlédnuto/nezhlédnuto).

Položka: {"k": "movie:603" | "tv:1399:1:3" | null, "f": "video/filmy/matrix/the.matrix.mkv",
          "p": pozice s, "d": délka s, "w": 0/1, "t": čas změny (unix s)}
`k` = shoda podle TMDB (funguje i pro jiné verze souboru a jiné cesty), `f` = cesta ve sdílení (malými písmeny).
"""
import hashlib
import json
import logging
import platform
import time
import uuid

from .sources import make_source

DIR = "kinosal-sync"           # podsložka ve zvolené složce, jeden soubor na zařízení
log = logging.getLogger("kinosal.sync")


def device_id(settings):
    if not settings.get("device_id"):
        settings["device_id"] = "pc-" + uuid.uuid4().hex[:10]
        settings.save()
    return settings["device_id"]


def device_name():
    return f"PC – {platform.node() or 'počítač'}"


def target_cfg(settings):
    """Složka na NASu zvolená pro databázi (stejnou vyberete na všech zařízeních), jinak None."""
    loc = settings.get("sync_location")
    if isinstance(loc, dict) and loc.get("kind") == "cloud":
        acc = next((a for a in settings.get("clouds") or [] if a.get("id") == loc.get("account")), None)
        return {"type": "cloud", "id": "sync", "acc": acc, "path": loc.get("path", "")} if acc else None
    return dict(loc, type="smb", id="sync") if isinstance(loc, dict) and loc.get("host") and loc.get("share") else None


def target_label(cfg):
    if not cfg:
        return "není vybraná"
    if cfg.get("type") == "cloud":
        from .cloud import folder_label, label
        return f"{label(cfg['acc'])} – {folder_label(cfg['acc'])}"
    p = (cfg.get("path") or "").replace("/", "\\").strip("\\")
    return f"\\\\{cfg.get('server_name') or cfg.get('host')}\\{cfg.get('share')}" + (f"\\{p}" if p else "")


def _share_path(cfg, rel):
    base = (cfg.get("path") or "").replace("\\", "/").strip("/")
    p = "/".join(x for x in (cfg.get("share", ""), base, rel.replace("\\", "/")) if x)
    return p.lower()


def _mkdirs(src):
    if getattr(src, "is_cloud", False):
        try:
            src.makedirs(DIR)
        except Exception as e:
            log.debug("mkdir sync (cloud): %s", e)
        return
    try:
        smb = src._connect()
        smb.makedirs(src.unc(DIR), exist_ok=True, port=src.port)
    except Exception as e:
        log.debug("mkdir sync: %s", e)


def _local_rows(db, settings):
    """Místní průběh s klíči k (TMDB) a f (cesta ve sdílení)."""
    cfgs = {s["id"]: s for s in settings.sources()}
    rows = db.q("""SELECT m.id, m.source_id, m.rel_path, m.kind, m.tmdb_id, m.season, m.episode, s.tmdb_id AS show_tmdb,
                          p.position, p.duration, p.watched, p.updated
                   FROM media m LEFT JOIN shows s ON s.id = m.show_id LEFT JOIN progress p ON p.media_id = m.id""")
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
        f = _share_path(cfg, r["rel_path"]) if cfg.get("type") == "smb" else None
        out.append((r, k, f))
    return out


def sync(db, settings):
    """→ (převzato, [názvy zařízení], chyba nebo None)."""
    cfg = target_cfg(settings)
    if not cfg:
        return 0, [], "Není vybraná složka pro databázi (Nastavení → Metadata → Databáze na NASu)."
    src = make_source(cfg)
    me = device_id(settings)
    try:
        entries = src.list_dir(DIR)
    except Exception:
        _mkdirs(src)
        try:
            entries = src.list_dir(DIR)
        except Exception as e:
            return 0, [], f"Na {target_label(cfg)} nejde číst ani vytvořit složku ({e})"
    local = _local_rows(db, settings)
    by_k, by_f = {}, {}
    for r, k, f in local:
        if k:
            by_k.setdefault(k, []).append(r)
        if f:
            by_f.setdefault(f, []).append(r)
    newest = {}                       # media_id → (t, p, d, w) z ostatních zařízení
    devices = []
    for name, is_dir, _sz, _mt in entries:
        if is_dir or not name.endswith(".json") or name[:-5] == me:
            continue
        try:
            with src.open(f"{DIR}/{name}") as fh:
                data = json.loads(fh.read().decode("utf-8"))
        except Exception as e:
            log.info("sync čtení %s: %s", name, e)
            continue
        devices.append({"name": data.get("device") or name[:-5], "t": data.get("updated") or 0})
        for e in data.get("items") or []:
            try:
                t = float(e.get("t") or 0)
            except Exception:
                continue
            targets = {r["id"]: r for r in (by_k.get(e.get("k")) or []) + (by_f.get(e.get("f")) or [])}
            for r in targets.values():
                cur = newest.get(r["id"])
                if cur is None or t > cur[0]:
                    newest[r["id"]] = (t, float(e.get("p") or 0), float(e.get("d") or 0), 1 if e.get("w") else 0)
    taken = 0
    upd = {r["id"]: r["updated"] for r, _k, _f in local}
    for mid, (t, p, d, w) in newest.items():
        lu = upd.get(mid)
        if lu is None or t > float(lu) + 1:
            db.conn.execute("INSERT OR REPLACE INTO progress(media_id, position, duration, watched, updated) "
                            "VALUES(?,?,?,?,?)", (mid, p, d, w, t))
            taken += 1
    if taken:
        db.conn.commit()
        local = _local_rows(db, settings)
    # vlastní soubor: celý místní stav (jen když se změnil)
    items, seen = [], set()
    for r, k, f in local:
        if r["updated"] is None or (not k and not f):
            continue
        key = k or f
        if key in seen:
            continue
        seen.add(key)
        items.append({"k": k, "f": f, "p": round(float(r["position"] or 0), 1), "d": round(float(r["duration"] or 0), 1),
                      "w": 1 if r["watched"] else 0, "t": round(float(r["updated"]), 3)})
    items.sort(key=lambda e: (e["k"] or "", e["f"] or ""))
    digest = hashlib.sha1(json.dumps(items, sort_keys=True).encode()).hexdigest()
    if digest != settings.get("sync_hash") or not any(n == f"{me}.json" for n, *_ in entries):
        doc = {"v": 2, "device": device_name(), "updated": time.time(), "items": items}
        try:
            src.write_bytes(f"{DIR}/{me}.json", json.dumps(doc, ensure_ascii=False).encode("utf-8"))
            settings["sync_hash"] = digest
            settings.save()
        except Exception as e:
            return taken, devices, f"Nejde zapsat na {target_label(cfg)} – zkontrolujte právo zápisu ({e})"
    return taken, devices, None
