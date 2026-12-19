"""SQLite knihovna: soubory, seriály, metadata z TMDB a průběh sledování."""
import json
import sqlite3
import threading
import time

from .config import data_dir

SCHEMA = """
CREATE TABLE IF NOT EXISTS media (
    id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL,
    rel_path TEXT NOT NULL,
    size INTEGER, mtime REAL,
    kind TEXT DEFAULT 'unknown',          -- movie | episode | unknown
    title_guess TEXT, year_guess INTEGER,
    season INTEGER, episode INTEGER,
    tmdb_id INTEGER,                      -- u filmu id filmu
    show_id INTEGER,                      -- u epizody odkaz do shows
    match_state TEXT DEFAULT 'new',       -- new | matched | failed | manual
    subs TEXT DEFAULT '[]',
    added REAL,
    UNIQUE(source_id, rel_path)
);
CREATE INDEX IF NOT EXISTS ix_media_tmdb ON media(tmdb_id);
CREATE INDEX IF NOT EXISTS ix_media_show ON media(show_id);
CREATE TABLE IF NOT EXISTS shows (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE,                      -- tmdb:123 nebo name:xyz
    tmdb_id INTEGER,
    title TEXT
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,                 -- movie:123 / tv:55 / season:55:1
    lang TEXT, data TEXT, fetched REAL
);
CREATE TABLE IF NOT EXISTS overrides (
    key TEXT PRIMARY KEY,                 -- movie:123 / file:7 / show:4 / ep:9  (ruční úpravy)
    data TEXT
);
CREATE TABLE IF NOT EXISTS progress (
    media_id INTEGER PRIMARY KEY,
    position REAL, duration REAL,
    watched INTEGER DEFAULT 0,
    updated REAL
);
"""


class Database:
    def __init__(self, path=None):
        self.path = str(path or (data_dir() / "library.db"))
        self._local = threading.local()
        self.conn.executescript(SCHEMA)
        cols = {r["name"] for r in self.conn.execute("PRAGMA table_info(media)")}
        if "ep_title" not in cols:                # migrace: název dílu z názvu souboru
            self.conn.execute("ALTER TABLE media ADD COLUMN ep_title TEXT")
        self.conn.commit()

    @property
    def conn(self):
        c = getattr(self._local, "conn", None)
        if c is None:
            c = sqlite3.connect(self.path, timeout=30)
            c.row_factory = sqlite3.Row
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA foreign_keys=ON")
            self._local.conn = c
        return c

    def close_thread(self):
        """Zavře připojení aktuálního vlákna (volat na konci vláken na pozadí)."""
        c = getattr(self._local, "conn", None)
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
            self._local.conn = None

    def q(self, sql, args=()):
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql, args=()):
        return self.conn.execute(sql, args).fetchone()

    def x(self, sql, args=()):
        cur = self.conn.execute(sql, args)
        self.conn.commit()
        return cur

    # ---------- media ----------
    def upsert_file(self, source_id, rel_path, size, mtime, subs):
        row = self.one("SELECT id, size FROM media WHERE source_id=? AND rel_path=?", (source_id, rel_path))
        if row:
            self.conn.execute("UPDATE media SET size=?, mtime=?, subs=? WHERE id=?",
                              (size, mtime, json.dumps(subs), row["id"]))
            return row["id"], False
        cur = self.conn.execute(
            "INSERT INTO media(source_id, rel_path, size, mtime, subs, added) VALUES(?,?,?,?,?,?)",
            (source_id, rel_path, size, mtime, json.dumps(subs), time.time()))
        return cur.lastrowid, True

    def remove_missing(self, source_id, keep_paths):
        rows = self.q("SELECT id, rel_path FROM media WHERE source_id=?", (source_id,))
        gone = [r["id"] for r in rows if r["rel_path"] not in keep_paths]
        for mid in gone:
            self.conn.execute("DELETE FROM media WHERE id=?", (mid,))
            self.conn.execute("DELETE FROM progress WHERE media_id=?", (mid,))
        self.conn.commit()
        self.cleanup_shows()
        return len(gone)

    def remove_source(self, source_id):
        self.x("DELETE FROM progress WHERE media_id IN (SELECT id FROM media WHERE source_id=?)", (source_id,))
        self.x("DELETE FROM media WHERE source_id=?", (source_id,))
        self.cleanup_shows()

    def cleanup_shows(self):
        self.x("DELETE FROM shows WHERE id NOT IN (SELECT DISTINCT show_id FROM media WHERE show_id IS NOT NULL)")

    def media(self, mid):
        return self.one("SELECT * FROM media WHERE id=?", (mid,))

    def unmatched(self):
        return self.q("SELECT * FROM media WHERE match_state='new'")

    def commit(self):
        self.conn.commit()

    def get_show(self, key, tmdb_id=None, title=None):
        row = self.one("SELECT id FROM shows WHERE key=?", (key,))
        if row:
            return row["id"]
        cur = self.x("INSERT INTO shows(key, tmdb_id, title) VALUES(?,?,?)", (key, tmdb_id, title))
        return cur.lastrowid

    # ---------- meta ----------
    def meta(self, key):
        row = self.one("SELECT data FROM meta WHERE key=?", (key,))
        return json.loads(row["data"]) if row else None

    def set_meta(self, key, lang, data):
        self.x("INSERT OR REPLACE INTO meta(key, lang, data, fetched) VALUES(?,?,?,?)",
               (key, lang, json.dumps(data, ensure_ascii=False), time.time()))

    # ---------- ruční úpravy metadat ----------
    def override(self, key):
        row = self.one("SELECT data FROM overrides WHERE key=?", (key,))
        return json.loads(row["data"]) if row else {}

    def set_override(self, key, data):
        if data:
            self.x("INSERT OR REPLACE INTO overrides(key, data) VALUES(?,?)", (key, json.dumps(data, ensure_ascii=False)))
        else:
            self.x("DELETE FROM overrides WHERE key=?", (key,))

    # ---------- předvolby seriálu (zvuk/titulky, úvodní znělka) ----------
    def show_pref(self, show_id):
        return (self.meta(f"pref:show:{show_id}") or {}) if show_id else {}

    def set_show_pref(self, show_id, **kv):
        if not show_id:
            return
        d = self.show_pref(show_id)
        for k, v in kv.items():
            if v is None:
                d.pop(k, None)
            else:
                d[k] = v
        self.set_meta(f"pref:show:{show_id}", "", d)

    # ---------- průběh ----------
    def progress(self, mid):
        return self.one("SELECT * FROM progress WHERE media_id=?", (mid,))

    def set_progress(self, mid, position, duration, watched=None):
        old = self.progress(mid)
        w = old["watched"] if (old and watched is None) else (1 if watched else 0)
        self.x("INSERT OR REPLACE INTO progress(media_id, position, duration, watched, updated) VALUES(?,?,?,?,?)",
               (mid, position, duration, w, time.time()))

    def set_watched(self, mids, watched=True):
        for mid in mids:
            p = self.progress(mid)
            dur = p["duration"] if p else 0
            self.conn.execute(
                "INSERT OR REPLACE INTO progress(media_id, position, duration, watched, updated) VALUES(?,?,?,?,?)",
                (mid, 0, dur, 1 if watched else 0, time.time()))
        self.conn.commit()

    # ---------- dotazy pro UI ----------
    def movies(self):
        """Jedna položka na film (více verzí stejného filmu se sloučí)."""
        rows = self.q("""
            SELECT m.*, p.position, p.duration, p.watched, p.updated AS pupdated
            FROM media m LEFT JOIN progress p ON p.media_id = m.id
            WHERE m.kind='movie' ORDER BY m.added""")
        seen, out = {}, []
        for r in rows:
            k = r["tmdb_id"] or f"f{r['id']}"
            if k in seen:
                continue
            seen[k] = True
            out.append(r)
        return out

    def movie_files(self, tmdb_id):
        return self.q("SELECT * FROM media WHERE kind='movie' AND tmdb_id=? ORDER BY size DESC", (tmdb_id,))

    def shows(self):
        return self.q("""
            SELECT s.*, COUNT(m.id) AS n_files, MAX(m.added) AS last_added,
                   SUM(CASE WHEN p.watched=1 THEN 1 ELSE 0 END) AS n_watched,
                   SUM(CASE WHEN p.watched=0 AND p.position > 30 THEN 1 ELSE 0 END) AS n_progress,
                   MAX(p.updated) AS last_watched
            FROM shows s JOIN media m ON m.show_id = s.id
            LEFT JOIN progress p ON p.media_id = m.id
            GROUP BY s.id""")

    def show(self, show_id):
        return self.one("SELECT * FROM shows WHERE id=?", (show_id,))

    def episodes(self, show_id):
        return self.q("""
            SELECT m.*, p.position, p.duration, p.watched
            FROM media m LEFT JOIN progress p ON p.media_id = m.id
            WHERE m.show_id=? ORDER BY COALESCE(m.season, 0), COALESCE(m.episode, 0), m.rel_path""", (show_id,))

    def others(self):
        return self.q("""
            SELECT m.*, p.position, p.duration, p.watched
            FROM media m LEFT JOIN progress p ON p.media_id = m.id
            WHERE m.kind='unknown' OR (m.kind='movie' AND m.tmdb_id IS NULL)
            ORDER BY m.rel_path""")

    def unmatched_shows(self):
        return self.q("SELECT * FROM shows WHERE tmdb_id IS NULL ORDER BY title")

    def assign_movie(self, mid, tmdb_id):
        self.x("UPDATE media SET kind='movie', tmdb_id=?, show_id=NULL, season=NULL, episode=NULL, "
               "match_state='manual' WHERE id=?", (tmdb_id, mid))
        self.cleanup_shows()

    def assign_show(self, media_ids, tmdb_id, title):
        sid = self.get_show(f"tmdb:{tmdb_id}", tmdb_id, title)
        for mid in media_ids:
            m = self.media(mid)
            season, episode = m["season"], m["episode"]
            if m["kind"] != "episode":
                season, episode = season or 1, episode
            self.conn.execute("UPDATE media SET kind='episode', tmdb_id=NULL, show_id=?, season=?, episode=?, "
                              "match_state='manual' WHERE id=?", (sid, season, episode, mid))
        self.conn.commit()
        self.cleanup_shows()
        return sid

    def continue_watching(self, limit=30):
        return self.q("""
            SELECT m.*, p.position, p.duration, p.watched, p.updated AS pupdated
            FROM progress p JOIN media m ON m.id = p.media_id
            WHERE p.watched=0 AND p.position > 30
            ORDER BY p.updated DESC LIMIT ?""", (limit,))

    def recent(self, limit=30):
        return self.q("""
            SELECT m.*, p.position, p.duration, p.watched
            FROM media m LEFT JOIN progress p ON p.media_id = m.id
            ORDER BY m.added DESC LIMIT ?""", (limit * 4,))

    def next_episode(self, mid):
        m = self.media(mid)
        if not m or not m["show_id"]:
            return None
        eps = self.episodes(m["show_id"])
        ids = [e["id"] for e in eps]
        if mid in ids:
            i = ids.index(mid)
            if i + 1 < len(eps):
                return eps[i + 1]
        return None

    def counts(self):
        mv = self.movies()
        rec = sum(1 for r in mv if r["tmdb_id"])
        return {
            "movies": rec,
            "shows": self.one("SELECT COUNT(*) c FROM shows WHERE tmdb_id IS NOT NULL")["c"],
            "unmatched": len(self.others()) + self.one("SELECT COUNT(*) c FROM shows WHERE tmdb_id IS NULL")["c"],
            "files": self.one("SELECT COUNT(*) c FROM media")["c"],
        }
