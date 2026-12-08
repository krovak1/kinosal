"""Společný průběh sledování s Android verzí (a dalšími počítači).

V kořeni každého zdroje leží `.kinosal-sync.json`:
    {"v":1,"items":{"Filmy/Matrix/The.Matrix.1999.mkv":{"p":125.0,"d":8160.0,"w":0,"t":1765000000.0}}}
p/d = pozice a délka (s), w = zhlédnuto, t = čas změny (unix s). U každé položky vyhrává novější změna.
"""
import json
import logging

from .sources import make_source

NAME = ".kinosal-sync.json"
log = logging.getLogger("kinosal.sync")


def _read(src):
    try:
        with src.open(NAME) as f:
            return json.loads(f.read().decode("utf-8"))
    except Exception:
        return None


def sync_source(db, cfg):
    """Vrátí počet převzatých položek, nebo None když soubor nejde ani číst, ani zapsat."""
    src = make_source(cfg)
    remote = _read(src)
    items = (remote or {}).get("items") or {}
    sid = cfg["id"]
    rows = db.q("""SELECT m.id, m.rel_path, p.position, p.duration, p.watched, p.updated
                   FROM media m LEFT JOIN progress p ON p.media_id = m.id WHERE m.source_id=?""", (sid,))
    by_path = {r["rel_path"]: r for r in rows}
    taken, changed = 0, False
    for rel, e in list(items.items()):
        r = by_path.get(rel)
        if r is None or not isinstance(e, dict):
            continue
        t = float(e.get("t") or 0)
        lu = float(r["updated"] or 0)
        if r["updated"] is None or t > lu + 1:
            db.x("INSERT OR REPLACE INTO progress(media_id, position, duration, watched, updated) VALUES(?,?,?,?,?)",
                 (r["id"], float(e.get("p") or 0), float(e.get("d") or 0), 1 if e.get("w") else 0, t))
            taken += 1
        elif lu > t + 1:
            items[rel] = _entry(r)
            changed = True
    for rel, r in by_path.items():
        if rel in items or r["updated"] is None:
            continue
        if not r["watched"] and not (r["position"] or 0) > 0:
            continue
        items[rel] = _entry(r)
        changed = True
    if changed or remote is None:
        try:
            src.write_bytes(NAME, json.dumps({"v": 1, "items": items}, ensure_ascii=False).encode("utf-8"))
        except Exception as e:
            log.info("sync zápis %s: %s", cfg.get("name"), e)
            if remote is None:
                return None
    return taken


def _entry(r):
    return {"p": float(r["position"] or 0), "d": float(r["duration"] or 0),
            "w": 1 if r["watched"] else 0, "t": float(r["updated"] or 0)}


def sync_all(db, sources):
    taken, failed = 0, []
    for cfg in sources:
        try:
            r = sync_source(db, cfg)
        except Exception as e:
            log.info("sync %s: %s", cfg.get("name"), e)
            r = None
        if r is None:
            failed.append(cfg.get("name") or cfg.get("host") or "?")
        else:
            taken += r
    return taken, failed
