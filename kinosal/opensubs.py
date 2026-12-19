"""Titulky z OpenSubtitles.com (REST API v1). Potřebuje vlastní API klíč (zdarma po registraci)."""
import json
import logging
import urllib.parse
import urllib.request

from .config import VERSION, cache_dir

log = logging.getLogger("kinosal.opensubs")
API = "https://api.opensubtitles.com/api/v1"


class OpenSubs:
    def __init__(self, api_key, user="", password=""):
        self.key, self.user, self.password = api_key.strip(), user.strip(), password
        self.token = None

    def _req(self, path, params=None, body=None):
        url = API + path + ("?" + urllib.parse.urlencode(params) if params else "")
        h = {"Api-Key": self.key, "User-Agent": f"Kinosal v{VERSION}", "Accept": "application/json"}
        if self.token:
            h["Authorization"] = "Bearer " + self.token
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            h["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                msg = json.loads(e.read().decode()).get("message") or str(e)
            except Exception:
                msg = str(e)
            raise RuntimeError(f"OpenSubtitles: {msg} ({e.code})")

    def login(self):
        if self.user and self.password and not self.token:
            r = self._req("/login", body={"username": self.user, "password": self.password})
            self.token = r.get("token")

    def search(self, query="", tmdb_id=None, season=None, episode=None, kind="movie", langs="cs,sk"):
        p = {"languages": langs}
        if tmdb_id and kind == "movie":
            p["tmdb_id"] = tmdb_id
        elif tmdb_id:
            p["parent_tmdb_id"] = tmdb_id
        else:
            p["query"] = query
        if season is not None:
            p["season_number"] = season
        if episode is not None:
            p["episode_number"] = episode
        out = []
        for it in self._req("/subtitles", p).get("data", []):
            a = it.get("attributes", {})
            files = a.get("files") or []
            if not files:
                continue
            out.append({"file_id": files[0].get("file_id"), "name": a.get("release") or files[0].get("file_name") or "?",
                        "lang": a.get("language") or "", "downloads": a.get("download_count") or 0,
                        "hi": a.get("hearing_impaired"), "fps": a.get("fps")})
        out.sort(key=lambda x: (x["lang"] != "cs", -x["downloads"]))
        return out

    def download(self, file_id):
        """Stáhne titulky, vrátí cestu k souboru v cache."""
        self.login()
        r = self._req("/download", body={"file_id": file_id, "sub_format": "srt"})
        link = r.get("link")
        if not link:
            raise RuntimeError("OpenSubtitles: " + (r.get("message") or "bez odkazu ke stažení"))
        d = cache_dir() / "titulky"
        d.mkdir(parents=True, exist_ok=True)
        path = d / f"{file_id}.srt"
        with urllib.request.urlopen(link, timeout=30) as resp:
            path.write_bytes(resp.read())
        return str(path), r.get("remaining")
