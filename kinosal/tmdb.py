"""Klient pro The Movie Database (TMDB) – metadata, plakáty, herci, epizody."""
import hashlib
import logging
import threading
import time
from pathlib import Path

import requests

from . import nas
from .config import cache_dir

log = logging.getLogger("kinosal.tmdb")
API = "https://api.themoviedb.org/3"
IMG = "https://image.tmdb.org/t/p/"


class TmdbError(Exception):
    pass


class Tmdb:
    def __init__(self, key, language="cs-CZ", fallback="en-US"):
        self.key = (key or "").strip()
        self.language = language
        self.fallback = fallback
        self.s = requests.Session()
        self.s.headers["Accept"] = "application/json"
        if len(self.key) > 40:          # v4 "Read Access Token"
            self.s.headers["Authorization"] = f"Bearer {self.key}"
        self._lock = threading.Lock()
        self._last = 0.0
        self.refresh = False             # True = nebrat uložené odpovědi z NASu („Znovu stáhnout metadata“)

    @property
    def ok(self):
        return bool(self.key)

    def _get(self, path, **params):
        shared = nas.tmdb_cacheable(path)
        if shared and not self.refresh:
            hit = nas.tmdb_get(path, params)          # společná databáze na NASu – bez dotazu na TMDB
            if hit is not None:
                return hit
        data = self._get_net(path, dict(params))
        if shared and data is not None:
            nas.tmdb_put(path, params, data)
        return data

    def _get_net(self, path, params):
        if not self.key:
            raise TmdbError("Chybí TMDB klíč (Nastavení → Metadata).")
        if len(self.key) <= 40:
            params["api_key"] = self.key
        with self._lock:                 # šetrně: max ~30 dotazů/s
            wait = 0.033 - (time.time() - self._last)
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()
        for attempt in range(4):
            r = self.s.get(API + path, params=params, timeout=20)
            if r.status_code == 429:
                time.sleep(float(r.headers.get("Retry-After", 2)))
                continue
            if r.status_code == 401:
                raise TmdbError("Neplatný TMDB klíč.")
            if r.status_code == 404:
                return None
            r.raise_for_status()
            return r.json()
        raise TmdbError("TMDB nestíhá (429).")

    def verify(self):
        return self._get("/configuration") is not None

    # ---------- hledání ----------
    def search_movie(self, title, year=None):
        p = {"query": title, "language": self.language, "include_adult": "false"}
        if year:
            p["year"] = year
        res = (self._get("/search/movie", **p) or {}).get("results", [])
        if not res and year:
            p.pop("year")
            p["primary_release_year"] = year
            res = (self._get("/search/movie", **p) or {}).get("results", [])
        return res

    def search_tv(self, title, year=None):
        p = {"query": title, "language": self.language}
        if year:
            p["first_air_date_year"] = year
        res = (self._get("/search/tv", **p) or {}).get("results", [])
        if not res and year:
            p.pop("first_air_date_year")
            res = (self._get("/search/tv", **p) or {}).get("results", [])
        return res

    def other_titles(self, kind, tmdb_id):
        """Názvy ve všech jazycích (slovenský, anglický…) + alternativní názvy – pro rozpoznání."""
        path = f"/{'movie' if kind == 'movie' else 'tv'}/{tmdb_id}"
        d = self._get(path, append_to_response="translations,alternative_titles") or {}
        out = []
        for t in (d.get("translations") or {}).get("translations", []):
            n = (t.get("data") or {}).get("title") or (t.get("data") or {}).get("name")
            if n:
                out.append(n)
        alt = d.get("alternative_titles") or {}
        for t in alt.get("titles", []) + alt.get("results", []):
            if t.get("title"):
                out.append(t["title"])
        return list(dict.fromkeys(out))

    def collection_parts(self, collection_id):
        """Díly kolekce seřazené podle data premiéry (Big Man 1–7, Ace Ventura 1–2…)."""
        d = self._get(f"/collection/{collection_id}", language=self.language) or {}
        parts = [p for p in d.get("parts", []) if p.get("release_date")]
        parts.sort(key=lambda p: p["release_date"])
        return [{"id": p["id"], "title": p.get("title"), "original_title": p.get("original_title"),
                 "release_date": p.get("release_date"), "popularity": p.get("popularity", 0)} for p in parts]

    def search_multi(self, title):
        res = (self._get("/search/multi", query=title, language=self.language) or {}).get("results", [])
        return [r for r in res if r.get("media_type") in ("movie", "tv")]

    # ---------- detaily ----------
    def _fill_fallback(self, data, path, keys=("overview", "tagline")):
        if not data or self.language == self.fallback:
            return data
        if all(data.get(k) for k in keys if k in data):
            return data
        fb = self._get(path, language=self.fallback) or {}
        for k in keys:
            if not data.get(k) and fb.get(k):
                data[k] = fb[k]
        return data

    def movie(self, tmdb_id):
        d = self._get(f"/movie/{tmdb_id}", language=self.language,
                      append_to_response="credits,release_dates,videos")
        return self._slim(self._fill_fallback(d, f"/movie/{tmdb_id}"), "movie")

    def tv(self, tmdb_id):
        d = self._get(f"/tv/{tmdb_id}", language=self.language, append_to_response="aggregate_credits,content_ratings")
        return self._slim(self._fill_fallback(d, f"/tv/{tmdb_id}"), "tv")

    def season(self, tmdb_id, season):
        d = self._get(f"/tv/{tmdb_id}/season/{season}", language=self.language)
        if not d:
            return None
        eps = d.get("episodes", [])
        if self.language != self.fallback and any(not e.get("overview") or not e.get("name") for e in eps):
            fb = self._get(f"/tv/{tmdb_id}/season/{season}", language=self.fallback) or {}
            fbe = {e.get("episode_number"): e for e in fb.get("episodes", [])}
            for e in eps:
                f = fbe.get(e.get("episode_number"), {})
                if not e.get("overview"):
                    e["overview"] = f.get("overview", "")
                if not e.get("name"):
                    e["name"] = f.get("name", "")
        return {
            "season_number": d.get("season_number"), "name": d.get("name"),
            "overview": d.get("overview"), "poster_path": d.get("poster_path"),
            "episodes": [{k: e.get(k) for k in ("episode_number", "name", "overview", "still_path",
                                                 "air_date", "runtime", "vote_average")} for e in eps],
        }

    @staticmethod
    def _slim(d, kind):
        if not d:
            return None
        credits = d.get("credits") or d.get("aggregate_credits") or {}
        cast = []
        for c in (credits.get("cast") or [])[:20]:
            role = c.get("character") or ", ".join(r.get("character", "") for r in c.get("roles", [])[:1])
            cast.append({"id": c.get("id"), "name": c.get("name"), "character": role,
                         "profile_path": c.get("profile_path")})
        crew = credits.get("crew") or []
        people = [{"id": c.get("id"), "name": c.get("name")} for c in crew
                  if c.get("job") == "Director" or "Director" in [j.get("job") for j in c.get("jobs", [])]]
        if kind == "tv":
            people = [{"id": c.get("id"), "name": c.get("name")} for c in d.get("created_by", [])]
        seen = set()
        people = [p for p in people if not (p["id"] in seen or seen.add(p["id"]))]
        directors = [p["name"] for p in people]
        cert = ""
        if kind == "movie":
            for rd in (d.get("release_dates") or {}).get("results", []):
                if rd.get("iso_3166_1") in ("CZ", "US"):
                    for x in rd.get("release_dates", []):
                        if x.get("certification"):
                            cert = x["certification"]
                            break
                if cert:
                    break
        trailer = ""
        for v in (d.get("videos") or {}).get("results", []):
            if v.get("site") == "YouTube" and v.get("type") == "Trailer":
                trailer = f"https://www.youtube.com/watch?v={v.get('key')}"
                break
        return {
            "kind": kind,
            "id": d.get("id"),
            "title": d.get("title") or d.get("name"),
            "original_title": d.get("original_title") or d.get("original_name"),
            "year": ((d.get("release_date") or d.get("first_air_date") or "")[:4]),
            "overview": d.get("overview") or "",
            "tagline": d.get("tagline") or "",
            "genres": [g["name"] for g in d.get("genres", [])],
            "runtime": d.get("runtime") or (d.get("episode_run_time") or [None])[0],
            "vote": d.get("vote_average") or 0,
            "votes": d.get("vote_count") or 0,
            "poster_path": d.get("poster_path"),
            "backdrop_path": d.get("backdrop_path"),
            "cast": cast,
            "directors": directors,
            "directors_people": people,
            "certification": cert,
            "trailer": trailer,
            "seasons": [{"season_number": s.get("season_number"), "name": s.get("name"),
                         "episode_count": s.get("episode_count"), "poster_path": s.get("poster_path")}
                        for s in d.get("seasons", [])],
            "status": d.get("status"),
            "collection": ({"id": d["belongs_to_collection"].get("id"), "name": d["belongs_to_collection"].get("name"),
                            "poster_path": d["belongs_to_collection"].get("poster_path"),
                            "backdrop_path": d["belongs_to_collection"].get("backdrop_path")}
                           if d.get("belongs_to_collection") else None),
            "networks": [n.get("name") for n in d.get("networks", [])],
            "countries": [c.get("iso_3166_1") for c in d.get("production_countries", [])] or d.get("origin_country", []),
        }


def person(self, pid):
    """Osoba + celá filmografie (combined_credits)."""
    d = self._get(f"/person/{pid}", language=self.language, append_to_response="combined_credits")
    if not d:
        return None
    if not d.get("biography") and self.language != self.fallback:
        fb = self._get(f"/person/{pid}", language=self.fallback) or {}
        d["biography"] = fb.get("biography", "")
    credits = []
    cc = d.get("combined_credits") or {}
    for c in (cc.get("cast") or []) + (cc.get("crew") or []):
        mt = c.get("media_type")
        if mt not in ("movie", "tv"):
            continue
        if c.get("job") and c.get("job") not in ("Director", "Creator", "Executive Producer"):
            continue
        credits.append({
            "media_type": mt, "id": c.get("id"),
            "title": c.get("title") or c.get("name"),
            "year": (c.get("release_date") or c.get("first_air_date") or "")[:4],
            "role": c.get("character") or ({"Director": "Režie", "Creator": "Tvůrce"}.get(c.get("job")) or c.get("job") or ""),
            "poster_path": c.get("poster_path"), "vote": c.get("vote_average") or 0,
            "votes": c.get("vote_count") or 0, "episodes": c.get("episode_count"),
            "popularity": c.get("popularity") or 0,
        })
    return {
        "id": d.get("id"), "name": d.get("name"), "biography": d.get("biography") or "",
        "birthday": d.get("birthday"), "deathday": d.get("deathday"),
        "place_of_birth": d.get("place_of_birth"), "profile_path": d.get("profile_path"),
        "known_for": d.get("known_for_department"), "credits": credits,
    }


def search_person(self, name):
    res = (self._get("/search/person", query=name, language=self.language) or {}).get("results", [])
    return res[0] if res else None


Tmdb.person = person
Tmdb.search_person = search_person


# ---------- obrázky (bez klíče, cache na disku) ----------
_img_session = requests.Session()


def image_path(tmdb_path, size="w342"):
    if not tmdb_path:
        return None
    name = hashlib.md5(f"{size}{tmdb_path}".encode()).hexdigest() + Path(tmdb_path).suffix
    d = cache_dir() / "img" / size
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def fetch_image(tmdb_path, size="w342"):
    """Stáhne obrázek (pokud už není v cache) a vrátí cestu k souboru, nebo None."""
    p = image_path(tmdb_path, size)
    if p is None:
        return None
    if p.exists() and p.stat().st_size > 0:
        return p
    b = nas.get_image(size, tmdb_path)            # společná databáze na NASu
    if b:
        tmp = p.with_suffix(p.suffix + ".part")
        tmp.write_bytes(b)
        tmp.replace(p)
        return p
    try:
        r = _img_session.get(IMG + size + tmdb_path, timeout=20)
        if r.ok:
            tmp = p.with_suffix(p.suffix + ".part")
            tmp.write_bytes(r.content)
            tmp.replace(p)
            nas.put_image(size, tmdb_path, r.content)
            return p
        log.warning("obrázek %s: HTTP %s", tmdb_path, r.status_code)
    except Exception as e:
        log.warning("obrázek %s: %s", tmdb_path, e)
    return None
