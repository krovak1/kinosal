"""Procházení zdrojů, rozpoznání filmů/epizod z názvů souborů a párování s TMDB."""
import logging
import posixpath
import re
import unicodedata

from .config import SUB_EXT, VIDEO_EXT
from .sources import make_source
from . import recognize as rz
from .tmdb import Tmdb, TmdbError

log = logging.getLogger("kinosal.scan")

try:
    from guessit import guessit as _guessit
except Exception:  # pragma: no cover
    _guessit = None

SXE = re.compile(r"[Ss](\d{1,2})[ ._-]*[Ee](\d{1,3})|(\d{1,2})x(\d{2,3})")
YEAR = re.compile(r"[\(\[ ._-]((?:19|20)\d{2})[\)\] ._-]")
JUNK = re.compile(r"\b(1080p|720p|2160p|4k|uhd|bluray|blu-ray|brrip|bdrip|web-?dl|webrip|hdtv|dvdrip|x264|x265|"
                  r"h\.?264|h\.?265|hevc|aac|ac3|dts|cz|sk|en|dabing|titulky|subs?|multi|remux|hdr|dv)\b.*", re.I)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _first(v):
    return v[0] if isinstance(v, list) and v else v


def parse(rel_path):
    """Vrátí dict: kind, title, year, season, episode."""
    name = posixpath.basename(rel_path)
    parent = posixpath.basename(posixpath.dirname(rel_path))
    if _guessit:
        try:
            g = _guessit(rel_path)
            kind = "episode" if g.get("type") == "episode" and g.get("episode") is not None else "movie"
            title = _first(g.get("title")) or ""
            if isinstance(title, list):
                title = " ".join(title)
            season = _first(g.get("season"))
            episode = _first(g.get("episode"))
            if kind == "episode" and season is None:
                season = 1
            year = _first(g.get("year"))
            if kind == "movie" and g.get("part") and title:
                title = f"{title} Part {_first(g.get('part'))}"
            if kind == "episode" and title and re.fullmatch(r"(season|serie|řada|rada)\s*\d+", title, re.I):
                title = posixpath.basename(posixpath.dirname(posixpath.dirname(rel_path))) or title
            if title:
                ep_title = g.get("episode_title")
                if isinstance(ep_title, list):
                    ep_title = " ".join(map(str, ep_title))
                return {"kind": kind, "title": str(title), "year": year,
                        "season": season, "episode": episode,
                        "ep_title": str(ep_title).strip() if ep_title and kind == "episode" else None}
        except Exception as e:
            log.debug("guessit %s: %s", rel_path, e)

    # záložní jednoduché parsování
    stem = name.rsplit(".", 1)[0]
    m = SXE.search(stem)
    if m:
        s = int(m.group(1) or m.group(3))
        e = int(m.group(2) or m.group(4))
        title = stem[:m.start()].replace(".", " ").replace("_", " ").strip(" -") or parent
        rest = stem[m.end():].replace(".", " ").replace("_", " ").strip(" -")
        rest = JUNK.sub("", rest).strip(" -([")
        return {"kind": "episode", "title": title, "year": None, "season": s, "episode": e,
                "ep_title": rest or None}
    y = YEAR.search(" " + stem + " ")
    year = int(y.group(1)) if y else None
    title = stem[:y.start()] if y else stem
    title = JUNK.sub("", title.replace(".", " ").replace("_", " ")).strip(" -([")
    return {"kind": "movie", "title": title or parent, "year": year, "season": None, "episode": None,
            "ep_title": None}


def _pick(results, title, year, date_key):
    if not results:
        return None
    nt = norm(title)
    top = results[:8]

    def score(r):
        sc = 0
        names = (r.get("title") or r.get("name") or "", r.get("original_title") or r.get("original_name") or "")
        if any(norm(n) == nt for n in names):
            sc += 50
        ry = (r.get(date_key) or "")[:4]
        if year and ry.isdigit():
            d = abs(int(ry) - int(year))
            sc += 40 if d == 0 else (15 if d == 1 else -20)
        sc += min(r.get("popularity", 0), 100) / 10
        sc -= top.index(r) * 2
        return sc

    return max(top, key=score)


class Scanner:
    def __init__(self, db, settings, progress=None, cancelled=None, changed=None):
        self.db = db
        self.settings = settings
        self.progress = progress or (lambda msg, cur=0, tot=0: None)
        self.cancelled = cancelled or (lambda: False)
        self.changed = changed or (lambda: None)      # průběžné obnovení UI
        self._last_changed = 0.0
        self.tmdb = Tmdb(settings["tmdb_key"], settings["language"], settings["fallback_language"])
        self._search_cache = {}
        self._q_cache = {}
        self._parts_cache = {}
        self._alt_cache = {}
        self._series = None             # [(analyze(název), id kolekce)] z už rozpoznaných filmů
        self._remote = None             # shody z jiných zařízení (NAS)
        self._seasons_done = set()
        self.errors = []
        self.stats = {"new": 0, "removed": 0, "matched": 0, "failed": 0}

    # ---------- 1) procházení ----------
    def scan_sources(self, only=None):
        min_size = int(self.settings["min_size_mb"] or 0) * 1024 * 1024
        for cfg in self.settings.sources():
            if only and cfg["id"] not in only:
                continue
            if self.cancelled():
                return
            src = make_source(cfg)
            self.progress(f"Procházím {src.name}…")
            videos, subs_by_dir = [], {}
            try:
                for rel, size, mtime in src.walk(on_dir=lambda d: self.progress(f"{src.name}: {d or '/'}")):
                    if self.cancelled():
                        return
                    ext = posixpath.splitext(rel)[1].lower()
                    low = posixpath.basename(rel).lower()
                    if ext in VIDEO_EXT:
                        if size < min_size and ext != ".iso":
                            continue
                        if "sample" in low and size < 400 * 1024 * 1024:
                            continue
                        videos.append((rel, size, mtime))
                    elif ext in SUB_EXT:
                        subs_by_dir.setdefault(posixpath.dirname(rel), []).append(rel)
            except Exception as e:
                log.exception("scan %s", src.name)
                self.errors.append(f"{src.name}: {e}")
                continue  # při chybě nic nemažeme

            vids_per_dir = {}
            for rel, _, _ in videos:
                d = posixpath.dirname(rel)
                vids_per_dir[d] = vids_per_dir.get(d, 0) + 1

            keep = set()
            for rel, size, mtime in videos:
                d = posixpath.dirname(rel)
                stem = posixpath.splitext(posixpath.basename(rel))[0].lower()
                cand = list(subs_by_dir.get(d, []))
                for sd in ("subs", "sub", "titulky", "subtitles"):
                    for k, v in subs_by_dir.items():
                        if k.lower() == posixpath.join(d, sd).lower():
                            cand += v
                if vids_per_dir[d] > 1:
                    cand = [s for s in cand if posixpath.basename(s).lower().startswith(stem)]
                _, new = self.db.upsert_file(cfg["id"], rel, size, mtime, sorted(cand))
                if new:
                    self.stats["new"] += 1
                keep.add(rel)
            self.db.commit()
            self.stats["removed"] += self.db.remove_missing(cfg["id"], keep)

    # ---------- 2) rozpoznání + TMDB ----------
    def _remote_match(self, r):
        """Shoda z ostatních zařízení podle cesty ve sdílení (načte se jednou za sken)."""
        if self._remote is None:
            self._remote = {}
            try:
                from . import nas, sync
                if nas.enabled():
                    self._remote = nas.read_all_matches(sync.device_id(self.settings))
            except Exception as e:
                log.debug("matches: %s", e)
        if not self._remote:
            return None
        from .sync import _share_path
        cfg = next((s for s in self.settings.sources() if s.get("id") == r["source_id"]), None)
        if not cfg or cfg.get("type") != "smb":
            return None
        return self._remote.get(_share_path(cfg, r["rel_path"]))

    def _search(self, kind, title, year):
        k = (kind, norm(title), year)
        if k not in self._search_cache:
            prev, self._last_cands = getattr(self, "_last_cands", []), []
            if kind == "movie":
                hit = self.match_movie(title, year)
            else:
                hit = self._best("tv", rz.analyze(title), year, series=True)
            self._search_cache[k] = (hit, self._last_cands)
            self._last_cands = prev
        hit, cands = self._search_cache[k]
        self._last_cands = list(cands) + [c for c in self._last_cands if c not in cands]
        return hit

    # ---------- chytré rozpoznání (překlepy, překlady, díly kolekcí) ----------
    def _q(self, kind, q, year):
        k = (kind, q, year)
        if k not in self._q_cache:
            self._q_cache[k] = (self.tmdb.search_movie(q, year) if kind == "movie" else self.tmdb.search_tv(q, year))
        return self._q_cache[k]

    def _alt(self, kind, hit):
        k = (kind, hit["id"])
        if k not in self._alt_cache:
            self._alt_cache[k] = self.tmdb.other_titles(kind, hit["id"])
        return self._alt_cache[k]

    def _best(self, kind, info, year, series=False):
        if series:          # u seriálu je číslo součást názvu, ne díl
            info = dict(info, base=info["full"], num=None, sub="")
        if not info["full"]:
            return None
        cands = []
        hit, sim = rz.best(info, year, lambda q, y: self._q(kind, q, y), lambda h: self._alt(kind, h), out=cands)
        for c in cands:
            c.setdefault("_kind", kind)
        self._last_cands = cands + getattr(self, "_last_cands", [])
        return hit

    @staticmethod
    def slim_cand(c):
        return {"kind": c.get("_kind", "movie"), "id": c["id"], "title": c.get("title") or c.get("name"),
                "original": c.get("original_title") or c.get("original_name"),
                "year": (c.get("release_date") or c.get("first_air_date") or "")[:4],
                "poster_path": c.get("poster_path")}

    def save_suggestions(self, media_id, title):
        """Nejpravděpodobnější tituly pro nerozpoznaný soubor (Nerozpoznané → Návrhy shod)."""
        seen, out = set(), []
        info = rz.analyze(title)
        for c in self._last_cands:
            if (c.get("_kind"), c["id"]) in seen:
                continue
            seen.add((c.get("_kind"), c["id"]))
            d = self.slim_cand(c)
            d["sim"] = round(max(rz.similarity(info, d["title"] or ""), rz.similarity(info, d["original"] or "")), 2)
            out.append(d)
        out.sort(key=lambda d: -d["sim"])
        self.db.set_meta(f"sugg:{media_id}", "", out[:5])

    def collection_id(self, tid):
        meta = self.db.meta(f"movie:{tid}")
        if (meta is None or "collection" not in meta) and self.tmdb.ok:
            meta = self.tmdb.movie(tid)
            if meta:
                self.db.set_meta(f"movie:{tid}", self.tmdb.language, meta)
        c = (meta or {}).get("collection")
        return c.get("id") if c else None

    def parts(self, cid):
        if cid not in self._parts_cache:
            self._parts_cache[cid] = self.tmdb.collection_parts(cid) if self.tmdb.ok else []
        return self._parts_cache[cid]

    def _known_series(self):
        """Řady filmů, které už knihovna zná (např. ručně opravený Big Man 1) – další díly se přiřadí bez hledání."""
        if self._series is None:
            self._series = []
            for r in self.db.q("""SELECT DISTINCT title_guess, tmdb_id FROM media WHERE kind='movie' AND tmdb_id IS NOT NULL
                                  AND match_state IN ('manual','matched') AND title_guess IS NOT NULL"""):
                a = rz.analyze(r["title_guess"])
                meta = self.db.meta(f"movie:{r['tmdb_id']}") or {}
                c = meta.get("collection")
                if a["base"] and c:
                    self._series.append((a, c["id"]))
        return self._series

    def match_movie(self, title, year):
        info = rz.analyze(title)
        if not info["full"]:
            return None
        n = info["num"]
        if n:
            for a, cid in self._known_series():
                if rz.same_series(a, info):
                    ps = self.parts(cid)
                    if n <= len(ps):
                        return ps[n - 1]
        hit = self._best("movie", info, year)
        if hit and n:
            names = (hit.get("title"), hit.get("original_title"))
            try:
                cid = self.collection_id(hit["id"])
            except TmdbError:
                raise
            except Exception:
                cid = None
            if cid:
                self._known_series().append((info, cid))
                if rz.num_in(names[0] or "") != n and rz.num_in(names[1] or "") != n:
                    ps = self.parts(cid)
                    if n <= len(ps):
                        hit = ps[n - 1]
        return hit

    def _notify(self, force=False):
        import time
        now = time.time()
        if force or now - self._last_changed > 5:
            self._last_changed = now
            self.changed()

    def _ensure_meta(self, kind, tid):
        """Stáhne metadata titulu hned po rozpoznání (aby se plakát objevil co nejdřív)."""
        key = f"{kind}:{tid}"
        if self.db.meta(key) is None:
            meta = self.tmdb.movie(tid) if kind == "movie" else self.tmdb.tv(tid)
            if meta:
                self.db.set_meta(key, self.tmdb.language, meta)

    def fetch_title(self, kind, tid, force=True):
        """Metadata jednoho titulu (po „Opravit shodu“ / úpravě) – nezávisle na skenu knihovny."""
        key = f"{kind}:{tid}"
        if force or self.db.meta(key) is None:
            meta = self.tmdb.movie(tid) if kind == "movie" else self.tmdb.tv(tid)
            if meta:
                self.db.set_meta(key, self.tmdb.language, meta)
        if kind == "tv":
            self.fetch_seasons(tid, force)

    def match_new(self):
        rows = self.db.unmatched()
        total = len(rows)
        for i, r in enumerate(rows, 1):
            if self.cancelled():
                return
            cur = self.db.one("SELECT match_state FROM media WHERE id=?", (r["id"],))
            if not cur or cur["match_state"] != "new":
                continue      # mezitím ručně opraveno nebo smazáno – nepřepisovat
            p = parse(r["rel_path"])
            self._last_cands = []
            self.progress(f"Rozpoznávám: {p['title']}", i, total)
            tmdb_id, show_id, state = None, None, "new"
            rm = self._remote_match(r)
            try:
                if rm:
                    # už rozpoznané na jiném zařízení (společná databáze na NASu) – bez hledání
                    k = rm["k"].split(":")
                    tmdb_id = int(k[1])
                    state = "manual" if rm.get("m") else "matched"
                    if k[0] == "tv" and len(k) == 4:
                        p = dict(p, kind="episode", season=int(k[2]), episode=int(k[3]))
                    else:
                        p = dict(p, kind="movie")
                    try:
                        self._ensure_meta("movie" if p["kind"] == "movie" else "tv", tmdb_id)
                    except Exception as e:
                        log.debug("meta %s: %s", rm["k"], e)
                elif self.tmdb.ok:
                    hit = self._search("movie" if p["kind"] == "movie" else "tv", p["title"], p["year"])
                    if not hit and p["kind"] == "movie":
                        # „Bigman 3“ může být na TMDB vedený jako seriál (TV filmy) → díl 3 1. řady
                        info = rz.analyze(p["title"])
                        if info["num"] and info["base"]:
                            tv = self._best("tv", dict(info, full=info["base"], num=None, sub=""), None)
                            if tv and rz.similarity(info, tv.get("name") or "") >= rz.GOOD:
                                hit = tv
                                p = dict(p, kind="episode", title=tv.get("name") or info["base"],
                                         season=1, episode=info["num"], ep_title=info["sub"] or None)
                    if not hit and p["kind"] == "episode":
                        # epizoda bez shody – zkusit název složky seriálu
                        parts = r["rel_path"].split("/")
                        for folder in reversed(parts[:-1]):
                            fp = parse(folder + "/x.mkv")
                            if fp["title"] and not re.search(r"(season|serie|řada)\s*\d", folder, re.I):
                                hit = self._search("tv", fp["title"], None)
                                if hit:
                                    break
                    state = "matched" if hit else "failed"
                    if hit:
                        tmdb_id = hit["id"]
                        self._ensure_meta("movie" if p["kind"] == "movie" else "tv", tmdb_id)
            except TmdbError as e:
                self.errors.append(str(e))
                self.tmdb.key = ""   # dál se TMDB nezkouší, položky zůstanou 'new'
            except Exception as e:
                log.warning("match %s: %s", r["rel_path"], e)
                state = "new"

            if p["kind"] == "episode":
                key = f"tmdb:{tmdb_id}" if tmdb_id else f"name:{norm(p['title'])}"
                show_id = self.db.get_show(key, tmdb_id, p["title"])
                self.db.x("""UPDATE media SET kind='episode', title_guess=?, year_guess=?, season=?, episode=?,
                             tmdb_id=NULL, show_id=?, match_state=?, ep_title=? WHERE id=? AND match_state='new'""",
                          (p["title"], p["year"], p["season"], p["episode"], show_id, state,
                           p.get("ep_title"), r["id"]))
                if tmdb_id and p["season"] is not None and self.tmdb.ok:
                    key = f"season:{tmdb_id}:{p['season']}"
                    if key not in self._seasons_done and self.db.meta(key) is None:
                        self._seasons_done.add(key)      # názvy a náhledy dílů hned, ne až na konci skenu
                        try:
                            data = self.tmdb.season(tmdb_id, p["season"])
                            if data:
                                self.db.set_meta(key, self.tmdb.language, data)
                        except TmdbError as e:
                            self.errors.append(str(e))
                            self.tmdb.key = ""
                        except Exception as e:
                            log.warning("season %s: %s", key, e)
            else:
                self.db.x("""UPDATE media SET kind='movie', title_guess=?, year_guess=?, season=NULL, episode=NULL,
                             tmdb_id=?, show_id=NULL, match_state=? WHERE id=? AND match_state='new'""",
                          (p["title"], p["year"], tmdb_id, state, r["id"]))
            if state == "matched":
                self.stats["matched"] += 1
            elif state == "failed":
                self.stats["failed"] += 1
                try:
                    self.save_suggestions(r["id"], p["title"])
                except Exception as e:
                    log.debug("sugg: %s", e)
            self._notify()
        self.db.cleanup_shows()        # jednou na konci (po každém souboru by to s 20 000 soubory trvalo věčnost)

    # ---------- 3) stažení metadat a obrázků ----------
    def fetch_meta(self, force=False):
        if not self.tmdb.ok:
            return
        movies = [r["tmdb_id"] for r in self.db.q("SELECT DISTINCT tmdb_id FROM media WHERE kind='movie' AND tmdb_id IS NOT NULL")]
        shows = self.db.q("SELECT * FROM shows WHERE tmdb_id IS NOT NULL")
        jobs = [("movie", t) for t in movies] + [("tv", s["tmdb_id"]) for s in shows]
        total = len(jobs)
        for i, (kind, tid) in enumerate(jobs, 1):
            if self.cancelled():
                return
            key = f"{kind}:{tid}"
            meta = None if force else self.db.meta(key)
            try:
                # starší metadata filmů bez údaje o kolekci (Matrix 1–3, Rocky…) jednou doplnit
                if meta is None or (kind == "movie" and "collection" not in meta):
                    self.progress("Stahuji metadata…", i, total)
                    meta = self.tmdb.movie(tid) if kind == "movie" else self.tmdb.tv(tid)
                    if meta:
                        self.db.set_meta(key, self.tmdb.language, meta)
                if kind == "tv":
                    self.fetch_seasons(tid, force)
                self._notify()
            except TmdbError as e:
                self.errors.append(str(e))
                return
            except Exception as e:
                log.warning("meta %s: %s", key, e)

    def fetch_seasons(self, tv_id, force=False):
        seasons = self.db.q("""SELECT DISTINCT m.season FROM media m JOIN shows s ON s.id=m.show_id
                               WHERE s.tmdb_id=? AND m.season IS NOT NULL""", (tv_id,))
        for row in seasons:
            key = f"season:{tv_id}:{row['season']}"
            if force or self.db.meta(key) is None:
                data = self.tmdb.season(tv_id, row["season"])
                if data:
                    self.db.set_meta(key, self.tmdb.language, data)

    def backfill_ep_titles(self):
        """Jednorázově doplní názvy dílů z názvů souborů u už rozpoznaných epizod (rychle, bez guessit)."""
        if self.db.meta("migr:ep_title"):
            return
        rows = self.db.q("SELECT id, rel_path FROM media WHERE kind='episode' AND ep_title IS NULL")
        for r in rows:
            stem = posixpath.splitext(posixpath.basename(r["rel_path"]))[0]
            m = SXE.search(stem)
            if not m:
                continue
            rest = JUNK.sub("", stem[m.end():].replace(".", " ").replace("_", " ")).strip(" -([")
            if rest:
                self.db.conn.execute("UPDATE media SET ep_title=? WHERE id=?", (rest, r["id"]))
        self.db.commit()
        self.db.set_meta("migr:ep_title", "", {"done": True})

    # ---------- po ruční opravě: ostatní díly téže řady ----------
    @staticmethod
    def file_info(r):
        if r["kind"] == "movie" and r["title_guess"]:
            return rz.analyze(r["title_guess"])
        return rz.analyze(posixpath.splitext(posixpath.basename(r["rel_path"]))[0])

    def propagate(self, media_ids, kind, tid, title=""):
        """Opravím „Bigman 1“ → přiřadí se i Bigman 2–6 (další díly kolekce / díly seriálu).
        Vrací (počet, [(druh, tmdb_id)] pro stažení metadat)."""
        row = self.db.media(media_ids[0])
        if not row:
            return 0, []
        info = self.file_info(row)
        if not info["base"]:
            return 0, []
        cands = []
        for r in self.db.q("SELECT * FROM media WHERE match_state!='manual'"):
            if r["id"] in media_ids or SXE.search(posixpath.basename(r["rel_path"])):
                continue
            a = self.file_info(r)
            if a["num"] and rz.same_series(a, info):
                cands.append((r, a))
        if not cands:
            return 0, []
        if kind == "movie":
            cid = self.collection_id(tid)
            if not cid:
                return 0, []
            ps = self.parts(cid)
            ids = [p["id"] for p in ps]
            k = info["num"]
            if tid in ids:
                j = ids.index(tid)
                k = k or j + 1
                off = j - (k - 1)
            elif k:
                off = 0
            else:
                return 0, []
            jobs, n = set(), 0
            for r, a in cands:
                idx = a["num"] - 1 + off
                if 0 <= idx < len(ps):
                    self.db.assign_movie(r["id"], ps[idx]["id"])
                    jobs.add(("movie", ps[idx]["id"]))
                    n += 1
            return n, sorted(jobs)
        # seriál: Bigman 3 → díl 3 (1. řada)
        ids = [r["id"] for r, _a in cands]
        sid = self.db.assign_show(ids, tid, title)
        for r, a in cands:
            self.db.x("UPDATE media SET season=COALESCE(season,1), episode=? WHERE id=? AND show_id=?",
                      (a["num"], r["id"], sid))
        return len(ids), [("tv", tid)]

    def retry_failed(self):
        """Po vylepšení rozpoznávání zkusit znovu soubory, které se dřív nepodařilo rozpoznat."""
        m = self.db.meta("migr:recognize") or {}
        if m.get("v", 0) >= rz.VERSION:
            return
        self.db.x("UPDATE media SET match_state='new' WHERE match_state='failed'")
        self.db.set_meta("migr:recognize", "", {"v": rz.VERSION})

    def run(self, only=None, force_meta=False):
        self.backfill_ep_titles()
        self.retry_failed()
        self.tmdb.refresh = bool(force_meta)
        self.scan_sources(only)
        self._notify(force=True)
        self.match_new()
        self.fetch_meta(force=force_meta)
        return self.stats
