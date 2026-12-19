"""Kontrola nové verze na GitHubu (vydání krovak1/kinosal)."""
import json
import re
import sys
import urllib.request

from .config import IS_WINDOWS, VERSION

REPO = "krovak1/kinosal"


def _v(s):
    return tuple(int(x) for x in re.findall(r"\d+", s or "")[:3])


def check():
    """Vrátí (verze, odkaz na stránku vydání, odkaz na balíček pro tento systém, poznámky) nebo None."""
    req = urllib.request.Request(f"https://api.github.com/repos/{REPO}/releases/latest",
                                 headers={"Accept": "application/vnd.github+json", "User-Agent": "Kinosal"})
    with urllib.request.urlopen(req, timeout=10) as r:
        d = json.loads(r.read().decode())
    tag = d.get("tag_name", "")
    if _v(tag) <= _v(VERSION):
        return None
    want = ".exe" if IS_WINDOWS else (".deb" if _is_debian() else ".rpm")
    asset = next((a["browser_download_url"] for a in d.get("assets", []) if a["name"].endswith(want)), None)
    return tag.lstrip("v"), d.get("html_url"), asset, (d.get("body") or "")[:1500]


def _is_debian():
    if sys.platform != "linux":
        return False
    try:
        txt = open("/etc/os-release").read().lower()
    except Exception:
        return False
    return any(x in txt for x in ("debian", "ubuntu", "mint", "pop!_os", "elementary", "zorin"))
