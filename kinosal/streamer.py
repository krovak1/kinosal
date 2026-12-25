"""Lokální HTTP server, který streamuje soubory ze Samby přehrávači (s podporou Range = přetáčení)."""
import json
import logging
import mimetypes
import posixpath
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import quote, unquote

from .sources import make_source, reset_sessions

log = logging.getLogger("kinosal.stream")
CHUNK = 1024 * 1024
RANGE_RE = re.compile(r"bytes=(\d*)-(\d*)")


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "Kinosal/1.0"

    def log_message(self, fmt, *args):
        log.debug(fmt, *args)

    def do_HEAD(self):
        self._serve(head=True)

    def do_GET(self):
        self._serve(head=False)

    def _resolve(self):
        # Bez přístupu k databázi: každý požadavek běží ve vlastním vlákně a otevřené SQLite
        # připojení by se nikdy nezavřelo (stovky požadavků při přetáčení → „too many open files“).
        parts = unquote(self.path.split("?")[0]).strip("/").split("/")
        tok = getattr(self.server, "token", None)
        if tok:                                   # server pro síť (přehrávání v TV): jen s tajným klíčem v cestě
            if not parts or parts[0] != tok:
                return None
            parts = parts[1:]
        if len(parts) < 2 or parts[0] not in ("m", "s"):
            return None
        entry = self.server.registry.get(int(parts[1]))
        if not entry:
            return None
        cfg, rel, subs = entry
        if parts[0] == "s":
            idx = int(parts[2])
            if idx >= len(subs):
                return None
            rel = subs[idx]
        return make_source(cfg), rel

    def _serve(self, head):
        try:
            res = self._resolve()
        except Exception as e:
            log.exception("resolve")
            self.send_error(500, str(e))
            return
        if not res:
            self.send_error(404)
            return
        src, rel = res
        try:
            try:
                total = src.size(rel)
            except Exception:
                # spojení mohlo vypršet (server zavřel nečinné spojení, změna sítě) → zahodit a připojit znovu
                reset_sessions()
                total = src.size(rel)
        except Exception as e:
            log.exception("stat")
            self.send_error(502, str(e))
            return

        start, end = 0, total - 1
        status = 200
        rng = self.headers.get("Range")
        if rng:
            m = RANGE_RE.match(rng.strip())
            if m:
                a, b = m.groups()
                if a == "" and b:          # posledních N bajtů
                    start = max(0, total - int(b))
                else:
                    start = int(a or 0)
                    if b:
                        end = min(int(b), total - 1)
                if start >= total:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{total}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                status = 206
        length = end - start + 1
        ctype = mimetypes.guess_type(rel)[0] or "application/octet-stream"
        if rel.lower().endswith(".mkv"):
            ctype = "video/x-matroska"

        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(length))
        if status == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{total}")
        self.end_headers()
        if head:
            return

        f = None
        try:
            try:
                f = src.open(rel)
            except Exception:
                reset_sessions()
                f = src.open(rel)
            f.seek(start)
            remaining = length
            while remaining > 0:
                data = f.read(min(CHUNK, remaining))
                if not data:
                    break
                self.wfile.write(data)
                remaining -= len(data)
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, socket.timeout):
            pass  # přehrávač přetáčel / zavřel spojení
        except Exception:
            log.exception("stream %s", rel)
        finally:
            if f:
                try:
                    f.close()
                except Exception:
                    pass


class Streamer:
    def __init__(self, db, settings):
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.settings = settings
        self.httpd.registry = {}          # media_id → (konfigurace zdroje, cesta, titulky) – plní url()
        self.cloud = {}
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="streamer")
        self.thread.start()

    def set_cloud(self, media_id, entry):
        """entry = (konfigurace cloudu, soubor, titulky) – video se místo ze sítě čte z cloudu; None = normálně."""
        if entry:
            self.cloud[media_id] = entry
        else:
            self.cloud.pop(media_id, None)

    def _register(self, media):
        if media["id"] in self.cloud:
            self.httpd.registry[media["id"]] = self.cloud[media["id"]]
            return
        cfg = self.httpd.settings.source(media["source_id"])
        if cfg:
            self.httpd.registry[media["id"]] = (dict(cfg), media["rel_path"], json.loads(media["subs"] or "[]"))

    def url(self, media):
        self._register(media)
        name = quote(posixpath.basename(media["rel_path"]))
        return f"http://127.0.0.1:{self.port}/m/{media['id']}/{name}"

    def sub_url(self, media, idx, rel):
        if media["id"] not in self.httpd.registry:
            self._register(media)
        name = quote(posixpath.basename(rel))
        return f"http://127.0.0.1:{self.port}/s/{media['id']}/{idx}/{name}"

    # ---------------------------------------------------------------- server pro síť (Chromecast / DLNA)
    def lan_url(self, media, device_ip=None, sub_idx=None, sub_rel=None):
        """Adresa dostupná z jiných zařízení v síti (s náhodným klíčem v cestě)."""
        import secrets
        if getattr(self, "lan", None) is None:
            self.lan = ThreadingHTTPServer(("0.0.0.0", 0), _Handler)
            self.lan.daemon_threads = True
            self.lan.settings = self.httpd.settings
            self.lan.registry = self.httpd.registry
            self.lan.token = secrets.token_urlsafe(12)
            threading.Thread(target=self.lan.serve_forever, daemon=True, name="streamer-lan").start()
        self._register(media)
        ip = local_ip(device_ip)
        if sub_idx is not None:
            return f"http://{ip}:{self.lan.server_address[1]}/{self.lan.token}/s/{media['id']}/{sub_idx}/" + \
                quote(posixpath.basename(sub_rel or "sub.srt"))
        name = quote(posixpath.basename(media["rel_path"]))
        return f"http://{ip}:{self.lan.server_address[1]}/{self.lan.token}/m/{media['id']}/{name}"

    def stop(self):
        self.httpd.shutdown()
        if getattr(self, "lan", None):
            self.lan.shutdown()


def local_ip(target=None):
    """IP adresa tohoto počítače v síti, přes kterou se dostane k [target]."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((target or "192.168.1.1", 9))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()
