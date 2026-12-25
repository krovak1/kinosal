"""Přístup ke zdrojům videí: Samba (SMB2/3 přes smbprotocol) a místní/připojené složky."""
import os
import posixpath
import threading

_smb_lock = threading.Lock()
_registered = set()


def _smbclient():
    import smbclient  # noqa: WPS433 (líný import)
    return smbclient


class Source:
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.id = cfg["id"]
        self.name = cfg.get("name") or self.id
        self.type = cfg.get("type", "smb")

    # --- společné rozhraní ---
    def walk(self, on_dir=None):
        """Generuje (rel_path, size, mtime) pro všechny soubory rekurzivně."""
        raise NotImplementedError

    def open(self, rel_path):
        raise NotImplementedError

    def size(self, rel_path):
        raise NotImplementedError

    def local_path(self, rel_path):
        return None

    def test(self):
        """Vrátí seznam položek v kořeni – pro tlačítko 'Otestovat'."""
        raise NotImplementedError

    def display(self, rel_path=""):
        raise NotImplementedError


class SmbSource(Source):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.host = cfg.get("host", "").strip().strip("\\/")
        self.share = cfg.get("share", "").strip().strip("\\/")
        self.base = cfg.get("path", "").strip().replace("\\", "/").strip("/")
        self.user = cfg.get("username") or None
        self.password = cfg.get("password") or None
        self.domain = cfg.get("domain") or ""
        self.port = int(cfg.get("port") or 445)

    def _connect(self):
        smb = _smbclient()
        key = (self.host, self.port, self.user, self.password)
        with _smb_lock:
            if key not in _registered:
                user = self.user
                if user and self.domain and "\\" not in user and "@" not in user:
                    user = f"{self.domain}\\{user}"
                smb.register_session(self.host, username=user, password=self.password,
                                     port=self.port, connection_timeout=15,
                                     auth_protocol="ntlm" if user else "negotiate")
                _registered.add(key)
        return smb

    def unc(self, rel_path=""):
        parts = [p for p in (self.base + "/" + rel_path).split("/") if p]
        return "\\\\" + self.host + "\\" + self.share + ("\\" + "\\".join(parts) if parts else "")

    def walk(self, on_dir=None):
        smb = self._connect()
        stack = [""]
        while stack:
            rel = stack.pop()
            if on_dir:
                on_dir(rel)
            try:
                entries = list(smb.scandir(self.unc(rel), port=self.port))
            except Exception:
                if rel == "":
                    raise
                continue
            for e in entries:
                if e.name in (".", "..") or e.name.startswith("."):
                    continue
                child = posixpath.join(rel, e.name) if rel else e.name
                try:
                    if e.is_dir():
                        if e.name.lower() not in ("$recycle.bin", "@eadir", "#recycle", "system volume information"):
                            stack.append(child)
                    else:
                        st = e.stat()
                        yield child, st.st_size, st.st_mtime
                except Exception:
                    continue

    def open(self, rel_path):
        smb = self._connect()
        return smb.open_file(self.unc(rel_path), mode="rb", port=self.port,
                             buffering=0, share_access="rw")

    def size(self, rel_path):
        smb = self._connect()
        return smb.stat(self.unc(rel_path), port=self.port).st_size

    def write_bytes(self, rel_path, data):
        smb = self._connect()
        with smb.open_file(self.unc(rel_path), mode="wb", port=self.port, share_access="rw") as f:
            f.write(data)

    def list_dir(self, rel=""):
        """Obsah jedné složky: [(název, je_složka, velikost, mtime)]."""
        smb = self._connect()
        out = []
        for e in smb.scandir(self.unc(rel), port=self.port):
            if e.name in (".", ".."):
                continue
            try:
                d = e.is_dir()
                st = None if d else e.stat()
                out.append((e.name, d, 0 if d else st.st_size, 0 if d else st.st_mtime))
            except Exception:
                continue
        return out

    def test(self):
        smb = self._connect()
        return sorted(smb.listdir(self.unc(""), port=self.port))[:50]

    def display(self, rel_path=""):
        return "smb://" + "/".join(p for p in (self.host, self.share, self.base, rel_path) if p)


class LocalSource(Source):
    def __init__(self, cfg):
        super().__init__(cfg)
        self.root = os.path.expanduser(cfg.get("folder", ""))

    def walk(self, on_dir=None):
        if not os.path.isdir(self.root):
            raise FileNotFoundError(self.root)
        for dirpath, dirnames, filenames in os.walk(self.root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d.lower() not in ("@eadir", "$recycle.bin")]
            rel_dir = os.path.relpath(dirpath, self.root)
            rel_dir = "" if rel_dir == "." else rel_dir.replace(os.sep, "/")
            if on_dir:
                on_dir(rel_dir)
            for f in filenames:
                full = os.path.join(dirpath, f)
                try:
                    st = os.stat(full)
                except OSError:
                    continue
                yield (posixpath.join(rel_dir, f) if rel_dir else f), st.st_size, st.st_mtime

    def local_path(self, rel_path):
        return os.path.join(self.root, *rel_path.split("/"))

    def list_dir(self, rel=""):
        base = self.local_path(rel) if rel else self.root
        out = []
        for name in os.listdir(base):
            full = os.path.join(base, name)
            try:
                d = os.path.isdir(full)
                st = None if d else os.stat(full)
                out.append((name, d, 0 if d else st.st_size, 0 if d else st.st_mtime))
            except OSError:
                continue
        return out

    def open(self, rel_path):
        return open(self.local_path(rel_path), "rb")

    def size(self, rel_path):
        return os.path.getsize(self.local_path(rel_path))

    def write_bytes(self, rel_path, data):
        with open(self.local_path(rel_path), "wb") as f:
            f.write(data)

    def test(self):
        return sorted(os.listdir(self.root))[:50]

    def display(self, rel_path=""):
        return self.local_path(rel_path) if rel_path else self.root


def make_source(cfg):
    if cfg.get("type") == "cloudvideo":
        from .away import CloudVideo
        return CloudVideo(cfg)
    if cfg.get("type") == "cloud":
        from .cloud import CloudSource
        return CloudSource(cfg)
    return LocalSource(cfg) if cfg.get("type") == "local" else SmbSource(cfg)


def reset_sessions():
    """Po změně přihlašovacích údajů zahodí uložené SMB spojení."""
    with _smb_lock:
        try:
            smb = _smbclient()
            smb.reset_connection_cache()
        except Exception:
            pass
        _registered.clear()
