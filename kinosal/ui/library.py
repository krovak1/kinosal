"""Převod řádků z databáze na položky pro UI."""
import posixpath

from ..config import fmt_time
from ..scanner import parse


def _progress(row):
    try:
        if row["watched"]:
            return 1.0, True
        if row["duration"] and row["position"]:
            return min(0.99, row["position"] / row["duration"]), False
    except (IndexError, KeyError):
        pass
    return 0.0, False


def file_title(row):
    return row["title_guess"] or posixpath.splitext(posixpath.basename(row["rel_path"]))[0]


def ep_file_title(row):
    """Záložní název dílu: z názvu souboru („S01E02 - Angláni jsou tady“), jinak název seriálu."""
    try:
        t = row["ep_title"]
    except (IndexError, KeyError):
        t = None
    if t:
        return t[:1].upper() + t[1:].lower() if t.isupper() else t
    return file_title(row)


def movie_key(row):
    """Klíč ručních úprav filmu – sdílí ho všechny verze (soubory) stejného filmu."""
    return f"movie:{row['tmdb_id']}" if row["tmdb_id"] else f"file:{row['id']}"


def movie_base(db, row):
    return (db.meta(f"movie:{row['tmdb_id']}") if row["tmdb_id"] else None) or {}


def movie_info(db, row):
    meta = dict(movie_base(db, row))
    meta.update(db.override(movie_key(row)))
    return meta


def movie_item(db, row):
    meta = movie_info(db, row)
    prog, watched = _progress(row)
    year = meta.get("year") or (str(row["year_guess"]) if row["year_guess"] else "")
    sub = " · ".join(x for x in (year, f"★ {meta['vote']:.1f}" if meta.get("vote") else "") if x)
    try:
        last = row["pupdated"] or 0
    except (IndexError, KeyError):
        last = 0
    return {
        "type": "movie", "media_id": row["id"], "tmdb_id": row["tmdb_id"],
        "title": meta.get("title") or file_title(row), "subtitle": sub,
        "image": meta.get("poster_path"), "progress": prog if prog < 1 else 0, "watched": watched,
        "in_progress": 0 < prog < 1,
        "year": int(year) if str(year).isdigit() else 0, "vote": meta.get("vote", 0),
        "runtime": meta.get("runtime") or 0, "last_watched": last,
        "genres": meta.get("genres", []), "added": row["added"] or 0,
        "collection_id": (meta.get("collection") or {}).get("id"),
        "collection_name": (meta.get("collection") or {}).get("name"),
        "collection_poster": (meta.get("collection") or {}).get("poster_path"),
        "original": meta.get("original_title") or "",
        "tooltip": (meta.get("overview") or row["rel_path"])[:400],
    }


def show_base(db, show):
    return (db.meta(f"tv:{show['tmdb_id']}") if show["tmdb_id"] else None) or {}


def show_info(db, show):
    """Metadata seriálu – ruční úpravy platí pro celý seriál (všechny díly)."""
    meta = dict(show_base(db, show))
    meta.update(db.override(f"show:{show['id']}"))
    return meta


def show_item(db, show):
    meta = show_info(db, show)
    n, w = show["n_files"], show["n_watched"] or 0
    left = n - w
    sub = meta.get("year") or ""
    sub = " · ".join(x for x in (sub, f"{n} dílů") if x)
    return {
        "type": "show", "show_id": show["id"], "tmdb_id": show["tmdb_id"],
        "title": meta.get("title") or show["title"] or "?", "subtitle": sub,
        "image": meta.get("poster_path"), "watched": left == 0 and n > 0,
        "badge": str(left) if 0 < left < n else "",
        "year": int(meta["year"]) if str(meta.get("year", "")).isdigit() else 0,
        "vote": meta.get("vote", 0), "genres": meta.get("genres", []),
        "runtime": (meta.get("runtime") or 0) * n, "in_progress": bool(show["n_progress"]) or 0 < w < n,
        "last_watched": show["last_watched"] or 0,
        "added": show["last_added"] or 0, "original": meta.get("original_title") or "",
        "tooltip": (meta.get("overview") or "")[:400],
    }


def episode_code(row):
    if row["season"] is None or row["episode"] is None:
        return ""
    return f"S{int(row['season']):02d}E{int(row['episode']):02d}"


def episode_base(db, show, row):
    if not show or not show["tmdb_id"] or row["season"] is None:
        return {}
    season = db.meta(f"season:{show['tmdb_id']}:{row['season']}") or {}
    for e in season.get("episodes", []):
        if e.get("episode_number") == row["episode"]:
            return e
    return {}


def episode_meta(db, show, row):
    e = dict(episode_base(db, show, row))
    e.update(db.override(f"ep:{row['id']}"))
    return e


def media_title(db, row):
    """Titulek pro okno přehrávače."""
    if row["kind"] == "episode" and row["show_id"]:
        show = db.show(row["show_id"])
        sm = show_info(db, show) if show else {}
        em = episode_meta(db, show, row)
        name = sm.get("title") or (show["title"] if show else "")
        parts = [name, episode_code(row)]
        ep_name = em.get("name") or (ep_file_title(row) if row["ep_title"] else "")
        if ep_name:
            parts.append(ep_name)
        return " – ".join(p for p in parts if p)
    if row["kind"] == "movie":
        m = movie_info(db, row)
        if m.get("title"):
            return f"{m['title']} ({m['year']})" if m.get("year") else m["title"]
    return file_title(row)


def continue_item(db, row):
    prog, _ = _progress(row)
    left = (row["duration"] or 0) - (row["position"] or 0)
    remain = f"zbývá {fmt_time(left)}" if left > 0 else ""
    if row["kind"] == "episode" and row["show_id"]:
        show = db.show(row["show_id"])
        sm = show_info(db, show) if show else {}
        title = sm.get("title") or (show["title"] if show else file_title(row))
        image = sm.get("poster_path")
        sub = " · ".join(x for x in (episode_code(row), remain) if x)
    else:
        m = movie_info(db, row)
        title = m.get("title") or file_title(row)
        image = m.get("poster_path")
        sub = remain
    return {"type": "resume", "media_id": row["id"], "title": title, "subtitle": sub,
            "image": image, "progress": prog, "position": row["position"] or 0,
            "show_id": row["show_id"], "tmdb_id": row["tmdb_id"]}


def next_up(db, limit=20):
    """Další nezhlédnutý díl u seriálů, které se právě sledují."""
    out = []
    shows = db.q("""SELECT s.id, MAX(p.updated) AS last FROM shows s
                    JOIN media m ON m.show_id=s.id JOIN progress p ON p.media_id=m.id
                    GROUP BY s.id ORDER BY last DESC LIMIT ?""", (limit,))
    for s in shows:
        eps = db.episodes(s["id"])
        last_watched = -1
        for i, e in enumerate(eps):
            if e["watched"]:
                last_watched = i
        if last_watched < 0 or last_watched + 1 >= len(eps):
            continue
        e = eps[last_watched + 1]
        if (e["position"] or 0) > 30:
            continue   # už je v „Pokračovat“
        show = db.show(s["id"])
        sm = show_info(db, show)
        em = episode_meta(db, show, e)
        out.append({"type": "resume", "media_id": e["id"], "position": 0,
                    "title": sm.get("title") or show["title"],
                    "subtitle": " · ".join(x for x in (episode_code(e), em.get("name", "")) if x),
                    "image": sm.get("poster_path"), "show_id": s["id"]})
    return out


def _norm_name(n):
    import unicodedata
    return unicodedata.normalize("NFKD", n or "").encode("ascii", "ignore").decode().lower().strip()


def person_roles(meta, pid, name):
    """Role osoby v titulu (herec / režie / tvůrce), nebo None."""
    nn = _norm_name(name)
    roles = []
    for c in meta.get("cast", []):
        if (pid and c.get("id") == pid) or (not c.get("id") or not pid) and _norm_name(c.get("name")) == nn:
            roles.append(f"jako {c['character']}" if c.get("character") else "herec")
            break
    people = meta.get("directors_people") or [{"id": None, "name": n} for n in meta.get("directors", [])]
    for p in people:
        if (pid and p.get("id") == pid) or (not p.get("id") or not pid) and _norm_name(p.get("name")) == nn:
            roles.append("režie" if meta.get("kind") == "movie" else "tvůrce")
            break
    return ", ".join(roles) or None


def person_library(db, pid, name):
    """Všechny filmy a seriály v knihovně, kde osoba hraje nebo je režisér/tvůrce."""
    out, tmdb_ids = [], set()
    for r in db.movies():
        meta = movie_info(db, r)
        if not meta:
            continue
        role = person_roles(meta, pid, name)
        if role:
            it = movie_item(db, r)
            it["role"] = role
            it["subtitle"] = " · ".join(x for x in (str(it["year"] or ""), role) if x)
            out.append(it)
            tmdb_ids.add(("movie", r["tmdb_id"]))
    for s in db.shows():
        meta = show_info(db, s)
        if not meta:
            continue
        role = person_roles(meta, pid, name)
        if role:
            it = show_item(db, s)
            it["role"] = role
            it["subtitle"] = " · ".join(x for x in (str(it["year"] or ""), role) if x)
            out.append(it)
            tmdb_ids.add(("tv", s["tmdb_id"]))
    return out, tmdb_ids


__all__ = ["movie_item", "show_item", "continue_item", "next_up", "media_title", "episode_meta",
           "episode_code", "movie_info", "show_info", "file_title", "parse"]


# ---------------------------------------------------------------- rozpoznané / nerozpoznané
def movie_recognized(db, row):
    """Film s údaji z TMDB, nebo ručně upraveným názvem. Ostatní patří jen do „Nerozpoznané“."""
    if row["tmdb_id"]:
        return True
    return bool((db.override(movie_key(row)) or {}).get("title"))


def show_recognized(db, show):
    if show["tmdb_id"]:
        return True
    return bool((db.override(f"show:{show['id']}") or {}).get("title"))
