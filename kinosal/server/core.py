"""Kinosál Server – jádro (bez Qt): požadavky z mobilu přes pCloud / OneDrive.

Mobil nebo notebook mimo domov zapíše do cloudu  Kinosal/na-cestu/pozadavky/<id>.json  (sdílení + cesta k videu).
Server video najde na svém disku (sdílení Samby/Windows si zjistí sám), volitelně ho zmenší (GPU),
nahraje ho do  Kinosal/na-cestu/video/<id>/<soubor>  a průběžně zapisuje stav do  na-cestu/stav/<id>.json.
Mobil stav čte, ukáže průběh, upozorní a video přehraje jako stream. Po 14 dnech server vše uklidí.
"""
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from .. import cloud
from ..config import config_dir

log = logging.getLogger("kinosal.server")
BASE = "na-cestu"
VIDEO_EXT = {".mkv", ".mp4", ".avi", ".m4v", ".mov", ".wmv", ".ts", ".m2ts", ".mpg", ".mpeg", ".webm", ".flv", ".3gp"}
SUB_EXT = {".srt", ".ass", ".ssa", ".vtt", ".sub"}
IS_WIN = sys.platform.startswith("win")

DEFAULTS = {
    "enabled": False,          # True = tento počítač je server
    "claim": [],               # účty, kde má počítač roli serveru převzít
    "clouds": [],              # účty (cloud.login_*)
    "shares_manual": {},       # {"video": "D:\\Videa"} – přepíše zjištěná sdílení
    "default_cloud": "ask",    # klient: ask | pcloud | onedrive | space (kde je víc místa)
    "prefetch": True,          # klient: připravovat rovnou i další díl
    "keep_days": 14,
    "max_gb": 20,
    "transcode": False,
    "tr_height": 720,
    "tr_kbps": 1500,
    "ffmpeg": "",
    "poll_s": 15,
    "first_run_done": False,
}


class Config:
    def __init__(self, path=None):
        self.path = Path(path) if path else config_dir() / "kinosal-server.json"
        self.lock = threading.RLock()
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.data = {}
        for k, v in DEFAULTS.items():
            self.data.setdefault(k, json.loads(json.dumps(v)))

    def __getitem__(self, k):
        return self.data.get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        self.data[k] = v

    def get(self, k, d=None):
        return self.data.get(k, d)

    def save(self):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            if not IS_WIN:
                os.chmod(tmp, 0o600)          # jsou v něm přihlášení ke cloudu
            tmp.replace(self.path)


# ---------------------------------------------------------------- sdílené složky tohoto počítače
def detect_shares():
    """{název sdílení (malými): místní složka} – Windows (Get-SmbShare / net share) nebo Samba (testparm / smb.conf)."""
    out = {}
    try:
        if IS_WIN:
            flags = 0x08000000           # CREATE_NO_WINDOW
            # registr: funguje bez práv správce a s českými názvy
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                    r"SYSTEM\CurrentControlSet\Services\LanmanServer\Shares") as k:
                    for i in range(winreg.QueryInfoKey(k)[1]):
                        name, val, _t = winreg.EnumValue(k, i)
                        path = next((x[5:] for x in val if x.lower().startswith("path=")), "") if isinstance(val, list) else ""
                        if re.match(r"^[A-Za-z]:\\", path) and not name.endswith("$"):
                            out[name.lower()] = path
            except OSError:
                pass
            if out:
                return out
            try:
                r = subprocess.run(["powershell", "-NoProfile", "-Command",
                                    "Get-SmbShare | Where-Object { $_.Path } | Select-Object Name,Path | ConvertTo-Json"],
                                   capture_output=True, text=True, timeout=20, creationflags=flags)
                d = json.loads(r.stdout or "[]")
                for s in d if isinstance(d, list) else [d]:
                    if s.get("Path") and not s["Name"].endswith("$"):
                        out[s["Name"].lower()] = s["Path"]
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
            if not out:
                r = subprocess.run(["net", "share"], capture_output=True, text=True, timeout=20, creationflags=flags,
                                   errors="ignore")
                for ln in r.stdout.splitlines():
                    m = re.match(r"^(\S+)\s+([A-Za-z]:\\\S.*?)\s{2,}", ln + "  ")
                    if m and not m[1].endswith("$"):
                        out[m[1].lower()] = m[2].strip()
        else:
            txt = ""
            try:
                txt = subprocess.run(["testparm", "-s", "--suppress-prompt"], capture_output=True, text=True,
                                     timeout=20).stdout
            except (OSError, subprocess.SubprocessError):
                pass
            if not txt:
                for p in ("/etc/samba/smb.conf", "/usr/local/etc/smb.conf"):
                    try:
                        txt = Path(p).read_text(errors="ignore")
                        break
                    except OSError:
                        continue
            sect = None
            for ln in txt.splitlines():
                ln = ln.strip()
                m = re.match(r"^\[(.+)\]$", ln)
                if m:
                    sect = m[1].strip()
                    continue
                m = re.match(r"^path\s*=\s*(.+)$", ln, re.I)
                if m and sect and sect.lower() not in ("global", "printers", "print$", "homes"):
                    out[sect.lower()] = m[1].strip()
    except Exception as e:
        log.info("zjištění sdílení: %s", e)
    return out


class AppConfig:
    """Totéž rozhraní nad nastavením Kinosálu: účty jsou společné s databází v cloudu, zbytek je v klíči „remote“."""

    def __init__(self, settings):
        self.settings = settings
        if not isinstance(settings.get("remote"), dict):
            settings["remote"] = {}

    def __getitem__(self, k):
        if k == "clouds":
            return self.settings.get("clouds") or []
        return self.settings["remote"].get(k, DEFAULTS.get(k))

    def __setitem__(self, k, v):
        if k == "clouds":
            self.settings["clouds"] = v
        else:
            self.settings["remote"][k] = v

    def save(self):
        self.settings.save()

    def smb_sources(self):
        return [s for s in self.settings.sources() if s.get("type") == "smb"]


class SmbFile:
    """Video ve sdílené složce; nahrává se rovnou ze sítě, bez kopie na disk."""

    def __init__(self, src, rel, size):
        self.src, self.rel, self.size = src, rel, size
        self.name = rel.rsplit("/", 1)[-1]
        self.stem, self.suffix = os.path.splitext(self.name)

    def open(self):
        return self.src.open(self.rel)

    def siblings(self):
        d = self.rel.rpartition("/")[0]
        return [SmbFile(self.src, f"{d}/{n}" if d else n, sz) for n, is_dir, sz, _m in self.src.list_dir(d) if not is_dir]


class DiskFile:
    def __init__(self, path):
        self.path = Path(path)
        self.name, self.stem, self.suffix = self.path.name, self.path.stem, self.path.suffix
        self.size = self.path.stat().st_size

    def open(self):
        return open(self.path, "rb")

    def siblings(self):
        return [DiskFile(p) for p in sorted(self.path.parent.iterdir()) if p.is_file()]


def _ci_join(base, parts):
    """Spojí cestu; na systémech rozlišujících velikost písmen najde i jinak napsané složky/soubory."""
    p = Path(base)
    for part in parts:
        q = p / part
        if q.exists():
            p = q
            continue
        try:
            low = part.lower()
            hit = next((c for c in p.iterdir() if c.name.lower() == low), None)
        except OSError:
            hit = None
        if hit is None:
            return None
        p = hit
    return p


def resolve(cfg, share, path, host=""):
    """Najde video z požadavku → (soubor, chyba). Nejdřív na disku tohoto počítače, pak ve sdílených složkách
    knihovny Kinosálu. Požadavek smí sáhnout jen na video – nic jiného se do cloudu nepošle."""
    parts = [x for x in (path or "").replace("\\", "/").split("/") if x]
    if ".." in parts or not parts or os.path.splitext(parts[-1])[1].lower() not in VIDEO_EXT:
        return None, "Požadavek není na video."
    smb = [s for s in (cfg.smb_sources() if hasattr(cfg, "smb_sources") else [])
           if s.get("share", "").lower() == (share or "").lower()]
    smb.sort(key=lambda s: s.get("host", "").lower() != (host or "").lower())      # nejdřív stejný server
    f, err = _resolve_disk(cfg, share, "/".join(parts))
    if f:
        return DiskFile(f), None
    from ..sources import make_source
    last = None
    for s in smb:
        try:
            src = make_source(dict(s, path=""))
            rel = "/".join(parts)
            return SmbFile(src, rel, src.size(rel)), None
        except Exception as e:
            last = e
    return None, (f"Video „{parts[-1]}“ se nepodařilo otevřít ({last})" if last else err)


def _resolve_disk(cfg, share, path):
    shares = {**detect_shares_cached(), **{k.lower(): v for k, v in (cfg["shares_manual"] or {}).items()}}
    base = shares.get((share or "").lower())
    if not base:
        return None, f"Sdílení „{share}“ na tomto serveru neznám (doplňte ho v Nastavení → Sdílení)."
    parts = [x for x in (path or "").replace("\\", "/").split("/") if x and x not in (".", "..")]
    f = _ci_join(base, parts)
    if f is None or not f.is_file():
        return None, f"Soubor na serveru nenalezen: {share}/{'/'.join(parts)}"
    return f, None


_shares_cache = (0.0, {})


def detect_shares_cached():
    global _shares_cache
    if time.time() - _shares_cache[0] > 300:
        _shares_cache = (time.time(), detect_shares())
    return _shares_cache[1]


# ---------------------------------------------------------------- převod videa (volitelný)
def ffmpeg_path(cfg):
    if cfg["ffmpeg"] and Path(cfg["ffmpeg"]).exists():
        return cfg["ffmpeg"]
    here = Path(sys.executable).parent / ("ffmpeg.exe" if IS_WIN else "ffmpeg")
    if here.exists():
        return str(here)
    return shutil.which("ffmpeg")


_enc_cache = {}


def detect_encoder(ff):
    """Nejlepší dostupný kodér H.264: NVIDIA NVENC, Intel Quick Sync, AMD AMF, VAAPI (Linux), jinak procesor."""
    if not ff:
        return None
    if ff in _enc_cache:
        return _enc_cache[ff]
    flags = 0x08000000 if IS_WIN else 0
    try:
        encs = subprocess.run([ff, "-hide_banner", "-encoders"], capture_output=True, text=True, timeout=20,
                              creationflags=flags).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    cands = [("h264_nvenc", "NVIDIA (NVENC)"), ("h264_qsv", "Intel Quick Sync"), ("h264_amf", "AMD (AMF)")]
    if not IS_WIN:
        cands.append(("h264_vaapi", "VAAPI"))
    for enc, name in cands:
        if enc not in encs:
            continue
        args = [ff, "-hide_banner", "-v", "error"]
        if enc == "h264_vaapi":
            args += ["-vaapi_device", "/dev/dri/renderD128"]
        args += ["-f", "lavfi", "-i", "testsrc=s=320x240:d=0.3"]
        if enc == "h264_vaapi":
            args += ["-vf", "format=nv12,hwupload"]
        args += ["-c:v", enc, "-f", "null", "-"]
        try:
            if subprocess.run(args, capture_output=True, timeout=30, creationflags=flags).returncode == 0:
                _enc_cache[ff] = (enc, name)
                return _enc_cache[ff]
        except (OSError, subprocess.SubprocessError):
            continue
    _enc_cache[ff] = ("libx264", "procesor (pomalé)") if "libx264" in encs else None
    return _enc_cache[ff]


def probe(ff, src):
    """(délka v s, datový tok kb/s) z výpisu ffmpeg -i."""
    flags = 0x08000000 if IS_WIN else 0
    try:
        err = subprocess.run([ff, "-hide_banner", "-i", str(src)], capture_output=True, text=True, timeout=30,
                             creationflags=flags, errors="ignore").stderr
    except (OSError, subprocess.SubprocessError):
        return 0, 0
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", err)
    dur = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3]) if m else 0
    b = re.search(r"bitrate:\s*(\d+)\s*kb/s", err)
    return dur, int(b[1]) if b else 0


def transcode(cfg, src, dst, progress, stop):
    ff = ffmpeg_path(cfg)
    enc = detect_encoder(ff)
    if not enc:
        raise RuntimeError("Převod není možný – chybí ffmpeg (nastavte cestu v Kompresi).")
    dur, kbps = probe(ff, src)
    h, rate = int(cfg["tr_height"]), int(cfg["tr_kbps"])
    if kbps and kbps <= rate * 1.25:
        return False                                  # už je dost malé → poslat originál
    args = [ff, "-hide_banner", "-y", "-nostats", "-progress", "pipe:1"]
    if enc[0] == "h264_vaapi":
        args += ["-vaapi_device", "/dev/dri/renderD128"]
    args += ["-i", str(src), "-map", "0:v:0", "-map", "0:a?", "-map", "0:s?"]
    vf = f"scale=-2:'min({h},ih)'"
    if enc[0] == "h264_vaapi":
        vf += ",format=nv12,hwupload"
    args += ["-vf", vf, "-c:v", enc[0], "-b:v", f"{rate}k", "-maxrate", f"{int(rate * 1.5)}k",
             "-bufsize", f"{rate * 2}k", "-c:a", "aac", "-b:a", "160k", "-ac", "2", "-c:s", "copy", str(dst)]
    flags = 0x08000000 if IS_WIN else 0
    p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, creationflags=flags)
    try:
        for ln in p.stdout:
            if stop.is_set():
                p.kill()
                raise RuntimeError("zrušeno")
            if ln.startswith("out_time_ms=") and dur:
                try:
                    progress(min(1.0, int(ln.split("=")[1]) / 1e6 / dur))
                except ValueError:
                    pass
    finally:
        p.wait()
    if p.returncode != 0:
        raise RuntimeError(f"Převod videa selhal ({enc[1]})")
    return True


# ---------------------------------------------------------------- zpracování požadavků
class Cancelled(Exception):
    """Zařízení požadavek mezitím smazalo."""


class Server:
    """Pracovní vlákno: pro každý přihlášený cloud čte požadavky, nahrává videa, zapisuje stav, uklízí."""

    def __init__(self, cfg, on_event=None):
        self.cfg = cfg
        self.on_event = on_event or (lambda kind, data: None)
        self.stop = threading.Event()
        self.paused = False
        self.thread = None
        self.name = platform.node() or "počítač"
        self.worker = self._my_id()
        self.replaced_by = None          # jméno počítače, který roli serveru převzal
        self.current = None              # {"id","title","state","progress","account"}
        self.last_error = None
        self.last_poll = 0.0
        self._last_clean = 0.0
        self._clouds = {}
        self.queued = set()
        self.more = False                # ve frontě ještě něco čeká → další kolo hned
        self._watched = 0.0

    def _my_id(self):
        if hasattr(self.cfg, "settings"):
            from ..sync import device_id
            return device_id(self.cfg.settings)
        return self.name

    # --- server je vždy jen jeden počítač; kdo to je, je zapsané v cloudu
    def registered(self, acc):
        """{"id","name","t"} počítače, který je teď serverem, nebo None."""
        try:
            return json.loads(self.cloud_for(acc).read(f"{BASE}/server.json"))
        except (cloud.Missing, ValueError):
            return None

    def _claim(self, acc):
        me = {"id": self.worker, "name": self.name, "t": time.time()}
        self.cloud_for(acc).write(f"{BASE}/server.json", json.dumps(me, ensure_ascii=False).encode())

    def _is_mine(self, acc):
        """Jsem pořád server? Převzít roli smí jen počítač, který tak uživatel právě označil (klíč „claim“)."""
        claim = list(self.cfg["claim"] or [])
        if acc["id"] in claim:
            self._claim(acc)
            self.cfg["claim"] = [x for x in claim if x != acc["id"]]
            self.cfg.save()
            return True
        r = self.registered(acc)
        if r is None:
            self._claim(acc)
            return True
        if r.get("id") == self.worker:
            return True
        self.replaced_by = r.get("name") or "jiný počítač"
        return False

    def cloud_for(self, acc):
        c = self._clouds.get(acc["id"])
        if c is None or c.acc is not acc:
            c = cloud.make(acc, self.cfg.save)
            self._clouds[acc["id"]] = c
        return c

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self._run, daemon=True, name="kinosal-server")
        self.thread.start()

    def shutdown(self):
        self.stop.set()

    def _emit(self, kind, data=None):
        try:
            self.on_event(kind, data)
        except Exception:
            pass

    def _run(self):
        log.info("Kinosál Server běží (%s)", platform.node())
        from .awake import KeepAwake
        awake = KeepAwake()
        awake.start()
        try:
            self._loop()
        finally:
            awake.stop()

    def _loop(self):
        while not self.stop.is_set():
            if not self.paused:
                try:
                    self.poll_once()
                    self.last_error = None
                except Exception as e:
                    self.last_error = str(e)
                    log.warning("server: %s", e)
                    self._emit("error", str(e))
            self.stop.wait(0.2 if self.more and not self.last_error else max(5, int(self.cfg["poll_s"])))

    # --- jedno kolo
    def poll_once(self):
        self.last_poll = time.time()
        self.more = False
        errs = []
        for acc in list(self.cfg["clouds"] or []):
            if self.stop.is_set():
                return
            try:
                self._poll_account(acc)
            except Exception as e:              # výpadek jednoho cloudu nesmí zastavit druhý
                errs.append(f"{cloud.label(acc)}: {e}")
        if time.time() - self._last_clean > 3600:
            self._last_clean = time.time()
        self._emit("poll")
        if errs:
            raise cloud.CloudError("; ".join(errs))

    def _poll_account(self, acc):
        c = self.cloud_for(acc)
        if not self._is_mine(acc):
            log.info("server teď běží na počítači %s – tady končím", self.replaced_by)
            self.stop.set()
            self._emit("replaced", self.replaced_by)
            return
        try:
            reqs = {n[:-5]: n for n, d, *_ in c.list_dir(f"{BASE}/pozadavky") if not d and n.endswith(".json")}
        except cloud.Missing:
            c.makedirs(f"{BASE}/pozadavky")
            reqs = {}
        try:
            stats = {n[:-5] for n, d, *_ in c.list_dir(f"{BASE}/stav") if not d and n.endswith(".json")}
        except cloud.Missing:
            c.makedirs(f"{BASE}/stav")
            stats = set()
        todo, fresh = [], []
        for rid in sorted(reqs):              # „z…“ = předpříprava dalších dílů, řadí se na konec
            st = None
            if rid in stats:
                try:
                    st = json.loads(c.read(f"{BASE}/stav/{rid}.json"))
                except (cloud.CloudError, ValueError):
                    st = None
            if st and st.get("state") in ("ready", "error"):
                continue
            if st and st.get("worker") not in (None, self.worker) and time.time() - float(st.get("updated") or 0) < 600:
                continue                  # právě ho vyřizuje jiný počítač
            todo.append(rid)
            if st is None:
                fresh.append(rid)
        for rid in fresh:
            if rid not in todo[:1]:
                self._queue(acc, c, rid)
        if todo and not self.stop.is_set() and not self.paused:
            self.process(acc, c, todo[0])
            self.more = len(todo) > 1         # po každém videu znovu načíst frontu – pořadí se mohlo změnit
        if time.time() - self._last_clean > 3600:
            self.cleanup(acc, c)

    def _queue(self, acc, c, rid):
        """Ohlásí zařízení, že o požadavku server ví a že čeká ve frontě."""
        if (acc["id"], rid) in self.queued:
            return
        try:
            req = json.loads(c.read(f"{BASE}/pozadavky/{rid}.json"))
            c.write(f"{BASE}/stav/{rid}.json", json.dumps({
                "id": rid, "state": "waiting", "progress": 0, "title": req.get("title") or "", "account": acc["id"],
                "created": req.get("t") or time.time(), "updated": time.time(), "device": req.get("device", ""),
                "worker": self.worker, "share": req.get("share"), "path": req.get("path")}, ensure_ascii=False).encode())
            self.queued.add((acc["id"], rid))
        except (cloud.CloudError, ValueError) as e:
            log.info("fronta %s: %s", rid, e)

    def _watch(self, acc, c, rid):
        """Během dlouhého nahrávání: nezrušil ho někdo? Nečekají další? (nejvýš jednou za 20 s)"""
        if self.stop.is_set():
            raise Cancelled()
        if time.time() - self._watched < 20:
            return
        self._watched = time.time()
        for a in list(self.cfg["clouds"] or []):
            try:
                cc = c if a["id"] == acc["id"] else self.cloud_for(a)
                reqs = {n[:-5] for n, d, *_ in cc.list_dir(f"{BASE}/pozadavky") if not d and n.endswith(".json")}
                have = {n[:-5] for n, d, *_ in cc.list_dir(f"{BASE}/stav") if not d}
            except cloud.CloudError:
                continue
            if a["id"] == acc["id"] and rid not in reqs:
                raise Cancelled()
            for r in sorted(reqs - have - {rid}):
                self._queue(a, cc, r)

    def _status(self, c, rid, **kw):
        st = dict(self.current or {}, id=rid, updated=time.time(), **kw)
        self.current = st
        c.write(f"{BASE}/stav/{rid}.json", json.dumps(st, ensure_ascii=False).encode())
        self._emit("status", st)

    def process(self, acc, c, rid):
        try:
            req = json.loads(c.read(f"{BASE}/pozadavky/{rid}.json"))
        except (cloud.CloudError, ValueError) as e:
            log.info("požadavek %s nejde přečíst: %s", rid, e)
            return
        title = req.get("title") or Path(req.get("path", "")).name
        self.current = {"id": rid, "title": title, "account": acc["id"], "created": req.get("t") or time.time(),
                        "device": req.get("device", ""), "worker": self.worker, "share": req.get("share"),
                        "path": req.get("path")}
        self._watched = time.time()
        log.info("požadavek %s: %s (%s)", rid, title, cloud.label(acc))
        src, err = resolve(self.cfg, req.get("share"), req.get("path"), req.get("host"))
        if err:
            self._status(c, rid, state="error", error=err, progress=0)
            self.current = None
            return
        tmp = None
        try:
            upload_from = src
            if self.cfg["transcode"]:
                tmp = Path(config_dir()) / "prevod" / f"{rid}.mkv"
                tmp.parent.mkdir(parents=True, exist_ok=True)
                self._status(c, rid, state="transcoding", progress=0)
                last = [0.0]

                def tp(f):
                    self._watch(acc, c, rid)
                    if f - last[0] >= 0.02:
                        last[0] = f
                        self._status(c, rid, state="transcoding", progress=round(f, 3))
                local = getattr(src, "path", None)
                copy = None
                try:
                    if local is None:                 # ffmpeg potřebuje místní soubor → stáhnout ze sdílení
                        local = copy = tmp.with_name(f"{rid}-zdroj{src.suffix}")
                        with src.open() as fi, open(copy, "wb") as fo:
                            while True:
                                b = fi.read(1 << 20)
                                if not b:
                                    break
                                if self.stop.is_set():
                                    raise RuntimeError("zrušeno")
                                fo.write(b)
                    if transcode(self.cfg, local, tmp, tp, self.stop):
                        upload_from = DiskFile(tmp)
                finally:
                    if copy is not None:
                        copy.unlink(missing_ok=True)
            size = upload_from.size
            name = re.sub(r'[\\/:*?"<>|]', "_", src.stem + upload_from.suffix)
            rel = f"{BASE}/video/{rid}/{name}"
            t0, last = time.time(), [0.0, 0]

            def up(done, total):
                now = time.time()
                self._watch(acc, c, rid)
                if now - last[0] >= 4 or done >= total:
                    last[0] = now
                    spd = done / max(0.5, now - t0)
                    self._status(c, rid, state="uploading", progress=round(done / max(1, total), 4), bytes=done,
                                 total=total, speed=int(spd), eta=int((total - done) / spd) if spd > 0 else None)
            self._status(c, rid, state="uploading", progress=0, bytes=0, total=size, file=rel)
            c.upload(rel, upload_from, up)
            self._watched = 0.0
            self._watch(acc, c, rid)                # zrušeno těsně před koncem → nenechávat video v cloudu
            subs = []
            try:
                near = src.siblings()
            except Exception as e:
                log.info("titulky: %s", e)
                near = []
            for s in near:                          # titulky vedle videa (Film.cs.srt, Film.srt…)
                if s.suffix.lower() in SUB_EXT and s.name.lower().startswith(src.stem.lower()) and s.size < 5_000_000:
                    safe_sub = re.sub(r'[\\/:*?"<>|]', "_", s.name)
                    srel = f"{BASE}/video/{rid}/{safe_sub}"
                    try:
                        c.upload(srel, s)
                        subs.append(srel)
                    except cloud.CloudError as e:
                        log.info("titulky %s: %s", s.name, e)
            self._status(c, rid, state="ready", progress=1, bytes=size, total=size, file=rel, subs=subs,
                         size=size, ready=time.time(), eta=0)
            self._emit("ready", self.current)
            log.info("připraveno: %s", title)
        except Cancelled:
            if not self.stop.is_set():
                log.info("požadavek %s zrušen", rid)
                try:
                    self.delete(acc, rid)
                except cloud.CloudError as e:
                    log.info("zrušení: %s", e)
        except Exception as e:
            log.warning("požadavek %s selhal: %s", rid, e)
            try:
                self._status(c, rid, state="error", error=str(e))
            except Exception:
                pass
        finally:
            self.current = None
            if tmp and tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass

    # --- přehled a úklid
    def items(self, acc):
        """Stav všech požadavků v cloudu (pro přehled V cloudu)."""
        c = self.cloud_for(acc)
        out = []
        try:
            names = [n for n, d, *_ in c.list_dir(f"{BASE}/stav") if not d and n.endswith(".json")]
        except cloud.Missing:
            return out
        for n in names:
            try:
                out.append(json.loads(c.read(f"{BASE}/stav/{n}")))
            except (cloud.CloudError, ValueError):
                continue
        return sorted(out, key=lambda s: -float(s.get("created") or 0))

    def delete(self, acc, rid):
        c = self.cloud_for(acc)
        c.delete_dir(f"{BASE}/video/{rid}")
        for rel in (f"{BASE}/stav/{rid}.json", f"{BASE}/pozadavky/{rid}.json"):
            c.delete(rel)
        self._emit("deleted", rid)

    def cleanup(self, acc, c=None):
        """Smaže videa starší než N dní (výchozí 14) a hlídá nejvyšší obsazené místo (výchozí 20 GB)."""
        c = c or self.cloud_for(acc)
        now = time.time()
        keep = float(self.cfg["keep_days"]) * 86400
        items = self.items(acc)
        try:
            reqs = {n[:-5] for n, d, *_ in c.list_dir(f"{BASE}/pozadavky") if not d}
        except cloud.Missing:
            reqs = set()
        try:
            vids = {n for n, d, *_ in c.list_dir(f"{BASE}/video") if d}
        except cloud.Missing:
            vids = set()
        known = {s.get("id") for s in items}
        for s in items:
            age = now - float(s.get("created") or s.get("updated") or now)
            if age > keep or (s.get("id") not in reqs and s.get("state") in ("ready", "error")):
                log.info("úklid: %s (%.0f dní)", s.get("title"), age / 86400)
                self.delete(acc, s["id"])
        for v in vids - known - reqs:                   # osiřelá videa
            self.delete(acc, v)
        limit = float(self.cfg["max_gb"] or 0) * 1024 ** 3
        if limit > 0:
            ready = sorted((s for s in self.items(acc) if s.get("state") == "ready"), key=lambda s: float(s.get("created") or 0))
            total = sum(int(s.get("size") or 0) for s in ready)
            while ready and total > limit:
                s = ready.pop(0)
                total -= int(s.get("size") or 0)
                log.info("úklid (místo): %s", s.get("title"))
                self.delete(acc, s["id"])
