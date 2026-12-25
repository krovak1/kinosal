"""Konfigurace a cesty aplikace Kinosál."""
import json
import os
import sys
import uuid
from pathlib import Path

APP_NAME = "Kinosál"
APP_ID = "kinosal"
VERSION = "2.6.0"

IS_WINDOWS = sys.platform.startswith("win")


def _base(env, fallback):
    p = os.environ.get(env)
    return Path(p) if p else Path.home() / fallback


def config_dir() -> Path:
    if IS_WINDOWS:
        d = _base("APPDATA", "AppData/Roaming") / "Kinosal"
    else:
        d = _base("XDG_CONFIG_HOME", ".config") / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def data_dir() -> Path:
    if IS_WINDOWS:
        d = _base("LOCALAPPDATA", "AppData/Local") / "Kinosal"
    else:
        d = _base("XDG_DATA_HOME", ".local/share") / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def cache_dir() -> Path:
    if IS_WINDOWS:
        d = _base("LOCALAPPDATA", "AppData/Local") / "Kinosal" / "cache"
    else:
        d = _base("XDG_CACHE_HOME", ".cache") / APP_ID
    d.mkdir(parents=True, exist_ok=True)
    return d


def app_dir() -> Path:
    if getattr(sys, "frozen", False):          # PyInstaller
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent


DEFAULTS = {
    "tmdb_key": "",
    "theme": "dark",            # dark | light | mussel | system
    "accent": "Podle motivu",   # barva zvýraznění (jako TV Watch)
    "language": "cs-CZ",
    "fallback_language": "en-US",
    "sources": [],
    "smb_logins": {},          # {SERVER: {username, password, domain}} – uložená přihlášení
    "hwdec": "auto-safe",
    "alang": "cze,ces,cs,slo,slk,sk,eng,en",
    "slang": "cze,ces,cs,slo,slk,sk,eng,en",
    "autoplay_next": True,
    "fullscreen": False,
    "watched_threshold": 0.92,
    "window_geometry": "",
    "min_size_mb": 30,
    "scan_on_start": True,
    "sync_progress": True,      # společný průběh s Androidem (.kinosal-sync.json na serveru)
    "next_countdown": 10,       # odpočet před dalším dílem (s), 0 = hned
    "os_key": "", "os_user": "", "os_pass": "",   # OpenSubtitles
    "auto_scan_hours": 0,       # automatická aktualizace knihovny na pozadí (0 = vypnuto)
    "tv_mode": False,           # režim TV – velké prvky, ovládání šipkami
    "view_mode": "grid",        # grid | small | list | compact
    "home_layout": [],          # pořadí a viditelnost řad na Domů (prázdné = výchozí)
    "check_updates": True,
    "last_update_check": 0,
    "sub_style": 0,
}

VIDEO_EXT = {".mkv", ".mp4", ".m4v", ".avi", ".mov", ".wmv", ".ts", ".m2ts",
             ".mts", ".webm", ".mpg", ".mpeg", ".flv", ".vob", ".divx", ".ogm", ".iso"}
SUB_EXT = {".srt", ".ass", ".ssa", ".sub", ".vtt", ".idx", ".sup"}


class Settings:
    def __init__(self):
        self.path = config_dir() / "settings.json"
        self.data = dict(DEFAULTS)
        if self.path.exists():
            try:
                self.data.update(json.loads(self.path.read_text("utf-8")))
            except Exception:
                pass

    def __getitem__(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v

    def get(self, k, default=None):
        return self.data.get(k, default)

    def save(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), "utf-8")
        try:
            os.chmod(tmp, 0o600)  # obsahuje hesla k Sambě
        except OSError:
            pass
        tmp.replace(self.path)

    # --- zdroje ---
    def sources(self):
        return list(self.data.get("sources", []))

    def source(self, sid):
        for s in self.data.get("sources", []):
            if s.get("id") == sid:
                return s
        return None

    def upsert_source(self, src):
        if not src.get("id"):
            src["id"] = uuid.uuid4().hex[:10]
        lst = self.data.setdefault("sources", [])
        for i, s in enumerate(lst):
            if s["id"] == src["id"]:
                lst[i] = src
                break
        else:
            lst.append(src)
        self.save()
        return src

    def remove_source(self, sid):
        self.data["sources"] = [s for s in self.data.get("sources", []) if s.get("id") != sid]
        self.save()


def human_size(n):
    n = float(n or 0)
    for unit in ("B", "kB", "MB", "GB", "TB"):
        if n < 1024 or unit == "TB":
            return f"{n:.1f} {unit}" if unit != "B" else f"{int(n)} B"
        n /= 1024


def fmt_time(sec):
    sec = int(sec or 0)
    h, r = divmod(sec, 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def fmt_runtime(minutes):
    if not minutes:
        return ""
    h, m = divmod(int(minutes), 60)
    return f"{h} h {m} min" if h else f"{m} min"
