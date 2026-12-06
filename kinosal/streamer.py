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

from .sources import make_source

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
        parts = unquote(self.path.split("?")[0]).strip("/").split("/")
        if len(parts) < 2 or parts[0] not in ("m", "s"):
            return None
        media = self.server.db.media(int(parts[1]))
        if not media:
            return None
        rel = media["rel_path"]
        if parts[0] == "s":
            subs = json.loads(media["subs"] or "[]")
            idx = int(parts[2])
            if idx >= len(subs):
                return None
            rel = subs[idx]
        cfg = self.server.settings.source(media["source_id"])
        if not cfg:
            return None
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
        self.httpd.db = db
        self.httpd.settings = settings
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True, name="streamer")
        self.thread.start()

    def url(self, media):
        name = quote(posixpath.basename(media["rel_path"]))
        return f"http://127.0.0.1:{self.port}/m/{media['id']}/{name}"

    def sub_url(self, media, idx, rel):
        name = quote(posixpath.basename(rel))
        return f"http://127.0.0.1:{self.port}/s/{media['id']}/{idx}/{name}"

    def stop(self):
        self.httpd.shutdown()
