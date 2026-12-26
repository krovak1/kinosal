"""Dialogy: nastavení, zdroj Samba/složka, oprava shody s TMDB."""
import shutil

from PyQt6.QtCore import QSize, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QIcon
from PyQt6.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QComboBox, QDialog,
                             QDialogButtonBox, QDoubleSpinBox, QFileDialog, QFormLayout,
                             QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMessageBox, QPushButton, QRadioButton, QSpinBox, QStackedWidget,
                             QTabWidget, QVBoxLayout, QWidget)

from ..config import cache_dir
from ..sources import make_source, reset_sessions
from ..tmdb import Tmdb, TmdbError
from .common import ACCENT, ImageCache, cover


_RUNNING = set()     # běžící vlákna – nesmí zaniknout dřív, než doběhnou (jinak Qt shodí aplikaci)


class _Call(QThread):
    """Spustí funkci na pozadí (aby okno nezamrzlo).
    Vlákno záměrně NEMÁ rodiče: když se dialog/stránka zavře nebo se spustí další hledání,
    běžící vlákno se nesmí zničit – doběhne samo a pak se uklidí."""
    result = pyqtSignal(object, str)

    def __init__(self, fn, parent=None):
        super().__init__(None)
        self.fn = fn
        _RUNNING.add(self)
        self.finished.connect(self._cleanup)

    def _cleanup(self):
        _RUNNING.discard(self)
        self.deleteLater()

    def run(self):
        try:
            self.result.emit(self.fn(), "")
        except Exception as e:
            self.result.emit(None, str(e) or e.__class__.__name__)


# ======================================================================= ZDROJ
class SourceDialog(QDialog):
    def __init__(self, src=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Zdroj videí")
        self.setMinimumWidth(520)
        self.src = dict(src or {"type": "smb"})
        v = QVBoxLayout(self)
        top = QFormLayout()
        self.name = QLineEdit(self.src.get("name", ""))
        self.name.setPlaceholderText("např. NAS – Filmy")
        self.type = QComboBox()
        self.type.addItem("Samba / Windows sdílení (SMB)", "smb")
        self.type.addItem("Místní nebo připojená složka", "local")
        self.type.setCurrentIndex(1 if self.src.get("type") == "local" else 0)
        top.addRow("Název:", self.name)
        top.addRow("Typ:", self.type)
        v.addLayout(top)

        self.stack = QStackedWidget()
        smb = QWidget()
        f = QFormLayout(smb)
        f.setContentsMargins(0, 0, 0, 0)
        self.host = QLineEdit(self.src.get("host", ""))
        self.host.setPlaceholderText("192.168.1.10 nebo nas.local")
        self.share = QLineEdit(self.src.get("share", ""))
        self.share.setPlaceholderText("video")
        self.path = QLineEdit(self.src.get("path", ""))
        self.path.setPlaceholderText("Filmy  (nepovinné – podsložka ve sdílení)")
        self.user = QLineEdit(self.src.get("username", ""))
        self.user.setPlaceholderText("prázdné = host/guest")
        self.pw = QLineEdit(self.src.get("password", ""))
        self.pw.setEchoMode(QLineEdit.EchoMode.Password)
        self.domain = QLineEdit(self.src.get("domain", ""))
        self.domain.setPlaceholderText("WORKGROUP (většinou nepovinné)")
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(int(self.src.get("port") or 445))
        self.unc = QLineEdit()
        self.unc.setPlaceholderText("nebo vložte cestu: \\\\server\\sdileni\\slozka  /  smb://server/sdileni/slozka")
        self.unc.textChanged.connect(self._parse_unc)
        f.addRow("Cesta:", self.unc)
        f.addRow("Server:", self.host)
        self.host.editingFinished.connect(self._prefill_login)
        f.addRow("Sdílení:", self.share)
        f.addRow("Složka:", self.path)
        f.addRow("Uživatel:", self.user)
        f.addRow("Heslo:", self.pw)
        f.addRow("Doména:", self.domain)
        f.addRow("Port:", self.port)
        self.stack.addWidget(smb)

        loc = QWidget()
        lf = QHBoxLayout(loc)
        lf.setContentsMargins(0, 0, 0, 0)
        self.folder = QLineEdit(self.src.get("folder", ""))
        b = QPushButton("Vybrat…")
        b.clicked.connect(self._browse)
        lf.addWidget(QLabel("Složka:"))
        lf.addWidget(self.folder, 1)
        lf.addWidget(b)
        self.stack.addWidget(loc)
        v.addWidget(self.stack)
        self.type.currentIndexChanged.connect(self.stack.setCurrentIndex)
        self.stack.setCurrentIndex(self.type.currentIndex())

        self.status = QLabel("")
        self.status.setWordWrap(True)
        self.status.setProperty("role", "muted")
        v.addWidget(self.status)
        h = QHBoxLayout()
        self.btn_test = QPushButton("Otestovat připojení")
        self.btn_test.clicked.connect(self._test)
        h.addWidget(self.btn_test)
        h.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Uložit")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Zrušit")
        bb.accepted.connect(self._accept)
        bb.rejected.connect(self.reject)
        h.addWidget(bb)
        v.addLayout(h)

    def _prefill_login(self):
        """Uložené přihlašovací údaje k serveru (z průvodce „Najít v síti“)."""
        if self.user.text().strip():
            return
        from .netwizard import saved_login
        w = self.parent()
        while w is not None and not hasattr(w, "settings"):
            w = w.parent()
        lg = saved_login(w.settings, self.host.text().strip()) if w is not None else None
        if lg:
            self.user.setText(lg.get("username", ""))
            self.pw.setText(lg.get("password", ""))
            self.domain.setText(lg.get("domain", ""))

    def _parse_unc(self, t):
        t = t.strip()
        if not t:
            return
        t = t.replace("smb://", "").replace("\\", "/").strip("/")
        parts = [p for p in t.split("/") if p]
        if parts and "@" in parts[0]:
            cred, parts[0] = parts[0].rsplit("@", 1)
            user, _, pw = cred.partition(":")
            self.user.setText(user)
            if pw:
                self.pw.setText(pw)
        if parts:
            self.host.setText(parts[0])
        if len(parts) > 1:
            self.share.setText(parts[1])
        self.path.setText("/".join(parts[2:]))

    def _browse(self):
        d = QFileDialog.getExistingDirectory(self, "Vyberte složku s videi", self.folder.text())
        if d:
            self.folder.setText(d)
            if not self.name.text():
                self.name.setText(d.rstrip("/").split("/")[-1])

    def value(self):
        s = dict(self.src)
        s["type"] = self.type.currentData()
        if s["type"] == "smb":
            s.update(host=self.host.text().strip(), share=self.share.text().strip(),
                     path=self.path.text().strip(), username=self.user.text().strip(),
                     password=self.pw.text(), domain=self.domain.text().strip(), port=self.port.value())
            s["name"] = self.name.text().strip() or f"{s['host']}/{s['share']}"
        else:
            s["folder"] = self.folder.text().strip()
            s["name"] = self.name.text().strip() or s["folder"]
        s.setdefault("id", "_test")
        return s

    def _test(self):
        cfg = self.value()
        reset_sessions()
        self.status.setText("Připojuji…")
        self.btn_test.setEnabled(False)
        self._call = _Call(lambda: make_source(cfg).test(), self)
        self._call.result.connect(self._tested)
        self._call.start()

    def _tested(self, res, err):
        self.btn_test.setEnabled(True)
        if err:
            self.status.setText(f"<span style='color:#e04848'>✗ Chyba: {err}</span>")
        else:
            names = ", ".join(res[:12]) + (" …" if len(res) > 12 else "")
            self.status.setText(f"<span style='color:#2fa866'>✓ Připojeno.</span> Obsah: {names or '(prázdné)'}")

    def _accept(self):
        s = self.value()
        if s["type"] == "smb" and not (s["host"] and s["share"]):
            QMessageBox.warning(self, "Zdroj", "Vyplňte server a název sdílení.")
            return
        if s["type"] == "local" and not s.get("folder"):
            QMessageBox.warning(self, "Zdroj", "Vyberte složku.")
            return
        if s.get("id") == "_test":
            s.pop("id")
        self.result_src = s
        reset_sessions()
        self.accept()


# ======================================================================= NASTAVENÍ
class SettingsDialog(QDialog):
    rescan = pyqtSignal(bool)      # True = vynutit stažení metadat
    checkUpdates = pyqtSignal()

    LANGS = [("Čeština", "cs-CZ"), ("Slovenština", "sk-SK"), ("Angličtina", "en-US"), ("Němčina", "de-DE")]
    HWDEC = [("Automaticky (bezpečné)", "auto-safe"), ("Automaticky (vše)", "auto"), ("VA-API (Intel/AMD)", "vaapi"),
             ("NVDEC (NVIDIA)", "nvdec"), ("D3D11 (Windows)", "d3d11va"), ("Vypnuto (CPU)", "no")]

    def __init__(self, settings, db, parent=None, tab=0):
        super().__init__(parent)
        self.settings, self.db = settings, db
        self.setWindowTitle("Nastavení")
        self.resize(640, 520)
        v = QVBoxLayout(self)
        tabs = QTabWidget()
        v.addWidget(tabs)

        # --- zdroje
        w = QWidget()
        l = QVBoxLayout(w)
        l.addWidget(QLabel("Složky a sdílení, ze kterých se skládá knihovna:"))
        self.list = QListWidget()
        self.list.setStyleSheet("QListWidget::item { padding: 8px; }")
        self.list.itemDoubleClicked.connect(lambda _i: self._edit())
        l.addWidget(self.list)
        h = QHBoxLayout()
        for text, fn in (("🔍  Najít v síti", self._add_net), ("＋ Přidat ručně", self._add),
                         ("Upravit", self._edit), ("Odebrat", self._remove)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        h.addStretch()
        l.addLayout(h)
        tabs.addTab(w, "Zdroje")

        # --- metadata
        w = QWidget()
        f = QFormLayout(w)
        self.key = QLineEdit(settings["tmdb_key"])
        self.key.setPlaceholderText("API klíč (v3) nebo Read Access Token (v4)")
        kb = QHBoxLayout()
        kb.addWidget(self.key, 1)
        bv = QPushButton("Ověřit")
        bv.clicked.connect(self._verify)
        kb.addWidget(bv)
        f.addRow("TMDB klíč:", kb)
        help_ = QLabel(f"Klíč je zdarma: zaregistrujte se na <a style='color:{ACCENT}' "
                       "href='https://www.themoviedb.org/signup'>themoviedb.org</a>, pak "
                       f"<a style='color:{ACCENT}' href='https://www.themoviedb.org/settings/api'>Nastavení → API</a> "
                       "→ vytvořit klíč (Developer, osobní použití).")
        help_.setOpenExternalLinks(True)
        help_.setWordWrap(True)
        help_.setProperty("role", "muted")
        f.addRow("", help_)
        self.key_status = QLabel("")
        f.addRow("", self.key_status)
        self.lang = QComboBox()
        for n, c in self.LANGS:
            self.lang.addItem(n, c)
        self.lang.setCurrentIndex(max(0, self.lang.findData(settings["language"])))
        f.addRow("Jazyk metadat:", self.lang)
        self.minsize = QSpinBox()
        self.minsize.setRange(0, 5000)
        self.minsize.setSuffix(" MB")
        self.minsize.setValue(int(settings["min_size_mb"]))
        f.addRow("Ignorovat menší soubory:", self.minsize)
        self.scan_start = QCheckBox("Aktualizovat knihovnu při každém spuštění")
        self.scan_start.setChecked(bool(settings["scan_on_start"]))
        f.addRow("", self.scan_start)
        self.sync_cb = QCheckBox("Sdílet rozkoukané, zhlédnuté, metadata a nastavení s Androidem a dalšími PC")
        self.sync_cb.setChecked(bool(settings["sync_progress"]))
        f.addRow("", self.sync_cb)
        from .. import sync as nas_sync
        self.sync_loc = QLabel(nas_sync.target_label(nas_sync.target_cfg(settings)))
        self.sync_loc.setWordWrap(True)
        self.sync_loc.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        hs = QHBoxLayout()
        hs.addWidget(self.sync_loc, 1)
        b_pick = QPushButton("Změnit…")
        b_pick.clicked.connect(self._pick_sync)
        hs.addWidget(b_pick)
        b_sync = QPushButton("Sladit teď")
        b_sync.clicked.connect(self._sync_now)
        hs.addWidget(b_sync)
        f.addRow("Data Kinosálu:", hs)
        self.sync_status = QLabel(self._sync_text())
        self.sync_status.setWordWrap(True)
        self.sync_status.setProperty("role", "muted")
        f.addRow("", self.sync_status)
        b1 = QPushButton("Znovu stáhnout všechna metadata")
        b1.clicked.connect(self._refetch)
        b2 = QPushButton("Vymazat cache obrázků")
        b2.clicked.connect(self._clear_cache)
        hb = QHBoxLayout()
        hb.addWidget(b1)
        hb.addWidget(b2)
        hb.addStretch()
        f.addRow("", hb)
        tabs.addTab(w, "Metadata")

        # --- vzhled
        w = QWidget()
        f = QFormLayout(w)
        self.theme = QComboBox()
        for n, c in (("Tmavý", "dark"), ("Světlý", "light"), ("Mušle", "mussel"), ("Podle systému", "system")):
            self.theme.addItem(n, c)
        self.theme.setCurrentIndex(max(0, self.theme.findData(settings["theme"])))
        self.theme.currentIndexChanged.connect(self._preview_theme)
        f.addRow("Motiv:", self.theme)
        from .common import ACCENTS
        self.accent = QComboBox()
        for n in ACCENTS:
            self.accent.addItem(n, n)
        self.accent.setCurrentIndex(max(0, self.accent.findData(settings.get("accent", "Podle motivu"))))
        self.accent.currentIndexChanged.connect(self._preview_theme)
        f.addRow("Barva zvýraznění:", self.accent)
        tl = QLabel("Stejný vzhled jako TV Watch, Stahovač, Strážce a Čistič. Změna se projeví ihned; "
                    "rychlé přepnutí motivu je i tlačítkem dole v levém panelu.")
        tl.setWordWrap(True)
        tl.setProperty("role", "muted")
        f.addRow("", tl)
        tabs.addTab(w, "Vzhled")
        self._orig_theme = settings["theme"]
        self._orig_accent = settings.get("accent", "Podle motivu")

        # --- přehrávání
        w = QWidget()
        f = QFormLayout(w)
        self.hw = QComboBox()
        for n, c in self.HWDEC:
            self.hw.addItem(n, c)
        self.hw.setCurrentIndex(max(0, self.hw.findData(settings["hwdec"])))
        f.addRow("HW dekódování:", self.hw)
        self.fs = QCheckBox("Spouštět přehrávání přes celou obrazovku")
        self.fs.setChecked(bool(settings["fullscreen"]))
        f.addRow("", self.fs)
        self.auto = QCheckBox("Automaticky přehrát další díl")
        self.auto.setChecked(bool(settings["autoplay_next"]))
        f.addRow("", self.auto)
        self.countdown = QComboBox()
        for n, val in (("Hned", 0), ("5 s", 5), ("10 s", 10), ("15 s", 15), ("30 s", 30)):
            self.countdown.addItem(n, val)
        self.countdown.setCurrentIndex(max(0, self.countdown.findData(int(settings["next_countdown"] or 0))))
        f.addRow("Odpočet dalšího dílu:", self.countdown)
        self.alang = QLineEdit(settings["alang"])
        f.addRow("Preferovaný zvuk:", self.alang)
        self.slang = QLineEdit(settings["slang"])
        f.addRow("Preferované titulky:", self.slang)
        self.thr = QDoubleSpinBox()
        self.thr.setRange(50, 100)
        self.thr.setSuffix(" %")
        self.thr.setValue(float(settings["watched_threshold"]) * 100)
        f.addRow("Zhlédnuto od:", self.thr)
        keys = QLabel("Ovládání přehrávače: mezerník / klik = pauza, ← −10 s, → +30 s (se Shiftem ±1 min), "
                      "↑/↓ nebo kolečko = hlasitost, F / dvojklik = celá obrazovka, A = zvuková stopa, "
                      "S = titulky, M = ztlumit, N = další díl, Esc = opustit celou obrazovku / zavřít "
                      "(pozice se uloží).")
        keys.setWordWrap(True)
        keys.setProperty("role", "muted")
        f.addRow("", keys)
        tabs.addTab(w, "Přehrávání")

        # --- titulky z internetu
        w = QWidget()
        f = QFormLayout(w)
        self.os_key = QLineEdit(settings["os_key"])
        self.os_key.setPlaceholderText("API klíč z opensubtitles.com")
        f.addRow("API klíč:", self.os_key)
        self.os_user = QLineEdit(settings["os_user"])
        f.addRow("Uživatel (nepovinné):", self.os_user)
        self.os_pass = QLineEdit(settings["os_pass"])
        self.os_pass.setEchoMode(QLineEdit.EchoMode.Password)
        f.addRow("Heslo (nepovinné):", self.os_pass)
        ol = QLabel("Titulky se hledají v přehrávači: 💬 Titulky → Hledat titulky na internetu. "
                    "Klíč je zdarma: registrace na <a href='https://www.opensubtitles.com/'>opensubtitles.com</a>, "
                    "v profilu „API consumers“ → nový klíč. S přihlášením je denní limit stažení vyšší.")
        ol.setWordWrap(True)
        ol.setOpenExternalLinks(True)
        ol.setProperty("role", "muted")
        f.addRow("", ol)
        tabs.addTab(w, "Titulky")

        # --- ostatní
        w = QWidget()
        f = QFormLayout(w)
        self.autoscan = QComboBox()
        for n, val in (("Vypnuto", 0), ("Každou hodinu", 1), ("Každé 3 hodiny", 3), ("Každých 6 hodin", 6),
                     ("Jednou denně", 24)):
            self.autoscan.addItem(n, val)
        self.autoscan.setCurrentIndex(max(0, self.autoscan.findData(int(settings["auto_scan_hours"] or 0))))
        f.addRow("Aktualizovat knihovnu na pozadí:", self.autoscan)
        self.tvmode = QCheckBox("Režim TV – velké písmo a plakáty, celá obrazovka, ovládání šipkami a Enterem")
        self.tvmode.setChecked(bool(settings["tv_mode"]))
        f.addRow("", self.tvmode)
        self.updates = QCheckBox("Při spuštění zkontrolovat novou verzi na GitHubu")
        self.updates.setChecked(bool(settings["check_updates"]))
        f.addRow("", self.updates)
        self.b_upd = QPushButton("Zkontrolovat teď")
        self.b_upd.clicked.connect(lambda: self.checkUpdates.emit())
        f.addRow("", self.b_upd)
        tabs.addTab(w, "Ostatní")

        from .remotetab import RemoteTab
        self.remote = RemoteTab(settings, self)
        tabs.addTab(self.remote, "Mimo domov")

        tabs.setCurrentIndex(tabs.indexOf(self.remote) if tab == "remote" else tab)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Zrušit")
        bb.accepted.connect(self._save)
        bb.rejected.connect(self._cancel)
        v.addWidget(bb)
        self.changed_sources = False
        self._fill()

    def _preview_theme(self):
        from .common import apply_theme
        apply_theme(QApplication.instance(), self.theme.currentData(), self.accent.currentData())

    def _cancel(self):
        if self.theme.currentData() != self._orig_theme or self.accent.currentData() != self._orig_accent:
            from .common import apply_theme
            apply_theme(QApplication.instance(), self._orig_theme, self._orig_accent)
        self.reject()

    def _fill(self):
        self.list.clear()
        for s in self.settings.sources():
            loc = s.get("folder") if s.get("type") == "local" else f"smb://{s.get('host')}/{s.get('share')}/{s.get('path', '')}"
            it = QListWidgetItem(f"{'🖧' if s.get('type') != 'local' else '📁'}  {s.get('name')}\n      {loc}")
            it.setData(Qt.ItemDataRole.UserRole, s["id"])
            self.list.addItem(it)

    def _add_net(self):
        from .netwizard import NetworkWizard
        d = NetworkWizard(self.settings, self)
        if d.exec() and d.result_sources:
            for src in d.result_sources:
                self.settings.upsert_source(src)
            self.changed_sources = True
            self._fill()

    def _add(self):
        d = SourceDialog(parent=self)
        if d.exec():
            self.settings.upsert_source(d.result_src)
            self.changed_sources = True
            self._fill()

    def _edit(self):
        it = self.list.currentItem()
        if not it:
            return
        src = self.settings.source(it.data(Qt.ItemDataRole.UserRole))
        d = SourceDialog(src, self)
        if d.exec():
            self.settings.upsert_source(d.result_src)
            self.changed_sources = True
            self._fill()

    def _remove(self):
        it = self.list.currentItem()
        if not it:
            return
        sid = it.data(Qt.ItemDataRole.UserRole)
        if QMessageBox.question(self, "Odebrat zdroj", "Odebrat zdroj a jeho položky z knihovny?\n"
                                "(Soubory na serveru zůstanou.)") == QMessageBox.StandardButton.Yes:
            self.settings.remove_source(sid)
            self.db.remove_source(sid)
            self.changed_sources = True
            self._fill()

    def _verify(self):
        key = self.key.text().strip()
        self.key_status.setText("Ověřuji…")
        self._call = _Call(lambda: Tmdb(key).verify(), self)
        self._call.result.connect(lambda ok, err: self.key_status.setText(
            "<span style='color:#2fa866'>✓ Klíč funguje</span>" if ok and not err else
            f"<span style='color:#e04848'>✗ {err or 'Klíč nefunguje'}</span>"))
        self._call.start()

    def _refetch(self):
        self._save(close=False)
        self.rescan.emit(True)
        self.accept()

    def _clear_cache(self):
        shutil.rmtree(cache_dir() / "img", ignore_errors=True)
        ImageCache.get().mem.clear()
        QMessageBox.information(self, "Cache", "Obrázky se znovu stáhnou při zobrazení.")

    def _sync_text(self):
        st = getattr(self.parent(), "sync_state", None)
        if not st:
            return "Synchronizuje se při spuštění, po přehrávání a každé 3 minuty."
        import time as _t
        t = _t.strftime("%H:%M", _t.localtime(st["time"]))
        if st.get("error"):
            return f"{t} – ⚠ {st['error']}"
        devs = ", ".join(f"{d['name']} ({_t.strftime('%d.%m. %H:%M', _t.localtime(d['t']))})" for d in st["devices"]) \
            or "zatím žádná další zařízení"
        return f"{t} – sladěno (převzato {st['taken']}). Další zařízení: {devs}"

    def _pick_sync(self):
        mw = self.parent()
        if hasattr(mw, "choose_sync_location") and mw.choose_sync_location(self):
            from .. import sync as nas_sync
            self.sync_loc.setText(nas_sync.target_label(nas_sync.target_cfg(self.settings)))
            self.sync_cb.setChecked(True)
            self.sync_status.setText("Synchronizuji…")
            self.remote.reload()

    def _sync_now(self):
        self.settings["sync_progress"] = True
        self.sync_cb.setChecked(True)
        mw = self.parent()
        if hasattr(mw, "sync_progress"):
            self.sync_status.setText("Synchronizuji…")
            mw.syncDone.connect(self._sync_finished)
            mw.sync_progress()

    def _sync_finished(self, *_a):
        try:
            self.parent().syncDone.disconnect(self._sync_finished)
        except Exception:
            pass
        self.sync_status.setText(self._sync_text())

    def _save(self, close=True):
        s = self.settings
        old_key, old_lang = s["tmdb_key"], s["language"]
        s["tmdb_key"] = self.key.text().strip()
        s["language"] = self.lang.currentData()
        s["min_size_mb"] = self.minsize.value()
        s["scan_on_start"] = self.scan_start.isChecked()
        s["sync_progress"] = self.sync_cb.isChecked()
        s["hwdec"] = self.hw.currentData()
        s["fullscreen"] = self.fs.isChecked()
        s["autoplay_next"] = self.auto.isChecked()
        s["next_countdown"] = self.countdown.currentData()
        s["os_key"] = self.os_key.text().strip()
        s["os_user"] = self.os_user.text().strip()
        s["os_pass"] = self.os_pass.text()
        s["auto_scan_hours"] = self.autoscan.currentData()
        s["tv_mode"] = self.tvmode.isChecked()
        s["check_updates"] = self.updates.isChecked()
        s["alang"] = self.alang.text().strip()
        s["slang"] = self.slang.text().strip()
        s["watched_threshold"] = self.thr.value() / 100
        s["theme"] = self.theme.currentData()
        s["accent"] = self.accent.currentData()
        self.remote.save()
        s.save()
        self.key_changed = old_key != s["tmdb_key"]
        self.lang_changed = old_lang != s["language"]
        if close:
            self.accept()


# ======================================================================= OPRAVA SHODY
class FixMatchDialog(QDialog):
    def __init__(self, settings, query, year=None, kind="movie", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Opravit shodu")
        self.resize(620, 560)
        self.tmdb = Tmdb(settings["tmdb_key"], settings["language"], settings["fallback_language"])
        v = QVBoxLayout(self)
        h = QHBoxLayout()
        self.q = QLineEdit(query)
        self.q.returnPressed.connect(self._search)
        self.year = QSpinBox()
        self.year.setRange(0, 2100)
        self.year.setSpecialValueText("rok")
        self.year.setValue(int(year or 0))
        b = QPushButton("Hledat")
        b.setObjectName("primary")
        b.clicked.connect(self._search)
        h.addWidget(self.q, 1)
        h.addWidget(self.year)
        h.addWidget(b)
        v.addLayout(h)
        h2 = QHBoxLayout()
        self.r_movie = QRadioButton("Film")
        self.r_tv = QRadioButton("Seriál")
        (self.r_tv if kind == "tv" else self.r_movie).setChecked(True)
        grp = QButtonGroup(self)
        grp.addButton(self.r_movie)
        grp.addButton(self.r_tv)
        h2.addWidget(self.r_movie)
        h2.addWidget(self.r_tv)
        h2.addStretch()
        v.addLayout(h2)
        self.list = QListWidget()
        self.list.setIconSize(QSize(62, 93))
        self.list.setStyleSheet("QListWidget::item { padding: 6px; }")
        self.list.itemDoubleClicked.connect(lambda _i: self._ok())
        v.addWidget(self.list, 1)
        self.status = QLabel("")
        self.status.setProperty("role", "muted")
        v.addWidget(self.status)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Použít")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Zrušit")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)
        ImageCache.get().ready.connect(self._img)
        self.choice = None
        if not self.tmdb.ok:
            self.status.setText("Nejdřív nastavte TMDB klíč (Nastavení → Metadata).")
        elif query:
            self._search()

    def _search(self):
        q = self.q.text().strip()
        if not q:
            return
        tv = self.r_tv.isChecked()
        y = self.year.value() or None
        self.status.setText("Hledám…")
        self.list.clear()
        kind = "tv" if tv else "movie"
        tmdb = self.tmdb

        def fn():
            """Přímé hledání + chytré (překlepy, slepená slova, SK/EN názvy) – nejpravděpodobnější nahoře."""
            from .. import recognize as rz
            search = tmdb.search_tv if tv else tmdb.search_movie
            direct = search(q, y) or []
            info = rz.analyze(q)
            if tv:
                info = dict(info, base=info["full"], num=None, sub="")
            cands = []
            try:
                rz.best(info, y, lambda qq, yy: search(qq, yy), lambda h: tmdb.other_titles(kind, h["id"]),
                        max_q=8, out=cands)
            except Exception:
                cands = []
            out, seen = [], set()
            for i, r in enumerate(cands[:3] + direct + cands[3:]):
                if r["id"] in seen:
                    continue
                seen.add(r["id"])
                r = dict(r)
                r["_star"] = i < min(3, len(cands)) and r in cands[:3]
                out.append(r)
            return out
        self._call = _Call(fn, self)
        self._call.result.connect(lambda res, err: self._results(res, err, "tv" if tv else "movie"))
        self._call.start()

    def _results(self, res, err, kind):
        if err:
            self.status.setText(f"Chyba: {err}")
            return
        stars = sum(1 for r in res if r.get("_star"))
        self.status.setText((f"Nalezeno: {len(res)}" + (" · ★ = nejpravděpodobnější" if stars else ""))
                            if res else "Nic nenalezeno – zkuste jiný název (i anglický nebo slovenský).")
        for r in res[:30]:
            title = r.get("title") or r.get("name")
            year = (r.get("release_date") or r.get("first_air_date") or "")[:4]
            orig = r.get("original_title") or r.get("original_name")
            text = f"{title} ({year})" if year else title
            if r.get("_star"):
                text = "★ " + text
            if orig and orig != title:
                text += f"\n{orig}"
            it = QListWidgetItem(text)
            it.setToolTip((r.get("overview") or "")[:500])
            it.setData(Qt.ItemDataRole.UserRole, (kind, r["id"], title, r.get("poster_path")))
            pm = ImageCache.get().pixmap(r.get("poster_path"), "w92")
            if pm:
                it.setIcon(QIcon(cover(pm, 62, 93)))
            self.list.addItem(it)
        if res:
            self.list.setCurrentRow(0)

    def _img(self, key):
        for i in range(self.list.count()):
            it = self.list.item(i)
            d = it.data(Qt.ItemDataRole.UserRole)
            if d and d[3] and key == "w92" + d[3]:
                pm = ImageCache.get().pixmap(d[3], "w92")
                if pm:
                    it.setIcon(QIcon(cover(pm, 62, 93)))

    def _ok(self):
        it = self.list.currentItem()
        if not it:
            return
        self.choice = it.data(Qt.ItemDataRole.UserRole)[:3]
        self.accept()


__all__ = ["SourceDialog", "SettingsDialog", "FixMatchDialog", "QApplication"]


# ======================================================================= RUČNÍ ÚPRAVA METADAT
def _store_artwork(src_file):
    """Zkopíruje zvolený obrázek do složky aplikace (aby fungoval i po přesunu originálu)."""
    import uuid
    from pathlib import Path
    from ..config import data_dir
    d = data_dir() / "artwork"
    d.mkdir(parents=True, exist_ok=True)
    dst = d / (uuid.uuid4().hex[:12] + (Path(src_file).suffix.lower() or ".jpg"))
    shutil.copyfile(src_file, dst)
    return "file:" + str(dst)


class _ArtPicker(QWidget):
    """Náhled + tlačítka Vybrat / Výchozí pro plakát nebo pozadí."""

    def __init__(self, base_path, cur_path, w, h, parent=None):
        super().__init__(parent)
        self.base, self.value, self.w, self.h = base_path, cur_path, w, h
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.prev = QLabel()
        self.prev.setFixedSize(w, h)
        lay.addWidget(self.prev)
        col = QVBoxLayout()
        b1 = QPushButton("Vybrat obrázek…")
        b1.clicked.connect(self._pick)
        b2 = QPushButton("Výchozí")
        b2.clicked.connect(self._reset)
        col.addWidget(b1)
        col.addWidget(b2)
        col.addStretch()
        lay.addLayout(col)
        lay.addStretch()
        ImageCache.get().ready.connect(self._on_ready)
        self._show()

    def _on_ready(self, _key):
        self._show()

    def _show(self):
        from .common import placeholder
        path = self.value or self.base
        pm = ImageCache.get().pixmap(path, "w342") if path else None
        self.prev.setPixmap(cover(pm, self.w, self.h) if pm else placeholder(self.w, self.h, "—", 6))

    def _pick(self):
        f, _ = QFileDialog.getOpenFileName(self, "Vyberte obrázek", "", "Obrázky (*.jpg *.jpeg *.png *.webp *.bmp)")
        if f:
            self.value = _store_artwork(f)
            self._show()

    def _reset(self):
        self.value = None
        self._show()


class MetadataDialog(QDialog):
    """Ruční úprava metadat filmu nebo celého seriálu. Ukládá jen to, co se liší od TMDB."""
    FIELDS = ("title", "original_title", "year", "genres", "vote", "tagline", "overview",
              "poster_path", "backdrop_path")

    def __init__(self, base, override, heading, parent=None, settings=None, kind="movie"):
        super().__init__(parent)
        from PyQt6.QtWidgets import QTextEdit
        self.base = base or {}
        self.override = dict(override or {})
        self.settings, self.kind = settings, kind
        self.rematch = None                  # (kind, tmdb_id, title, meta) po „Najít v databázi“
        self.setWindowTitle(heading)
        self.resize(660, 720)
        v = QVBoxLayout(self)

        top = QHBoxLayout()
        self.b_find = QPushButton("🔍  Najít v databázi…")
        self.b_find.setObjectName("primary")
        self.b_find.setToolTip("Vyhledat titul v TMDB a vyplnit podle něj všechny údaje")
        self.b_find.clicked.connect(self._find)
        top.addWidget(self.b_find)
        self.find_status = QLabel("")
        self.find_status.setWordWrap(True)
        self.find_status.setProperty("role", "muted")
        top.addWidget(self.find_status, 1)
        v.addLayout(top)

        f = QFormLayout()
        self.title = QLineEdit()
        self.orig = QLineEdit()
        self.year = QLineEdit()
        self.year.setMaxLength(4)
        self.year.setFixedWidth(90)
        self.genres = QLineEdit()
        self.genres.setPlaceholderText("Komedie, Drama, …")
        self.vote = QDoubleSpinBox()
        self.vote.setRange(0, 10)
        self.vote.setDecimals(1)
        self.vote.setSpecialValueText("—")
        self.vote.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.vote.setFixedWidth(90)
        self.tagline = QLineEdit()
        self.overview = QTextEdit()
        self.overview.setMinimumHeight(140)
        f.addRow("Název:", self.title)
        f.addRow("Původní název:", self.orig)
        f.addRow("Rok:", self.year)
        f.addRow("Žánry:", self.genres)
        f.addRow("Hodnocení:", self.vote)
        f.addRow("Slogan:", self.tagline)
        f.addRow("Popis:", self.overview)
        self.poster = _ArtPicker(self.base.get("poster_path"), self.override.get("poster_path"), 80, 120)
        self.backdrop = _ArtPicker(self.base.get("backdrop_path"), self.override.get("backdrop_path"), 192, 108)
        f.addRow("Plakát:", self.poster)
        f.addRow("Pozadí:", self.backdrop)
        v.addLayout(f)
        cur = dict(self.base)
        cur.update(self.override)
        self._fill(cur)
        hint = QLabel("Upravené hodnoty mají přednost před TMDB a zůstanou i po novém stažení metadat.")
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        v.addWidget(hint)
        h = QHBoxLayout()
        br = QPushButton("Vrátit vše na TMDB")
        br.clicked.connect(self._reset_all)
        h.addWidget(br)
        h.addStretch()
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Uložit")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Zrušit")
        bb.accepted.connect(self._ok)
        bb.rejected.connect(self.reject)
        h.addWidget(bb)
        v.addLayout(h)
        self.result_override = None

    def _fill(self, cur):
        self.title.setText(cur.get("title") or "")
        self.orig.setText(cur.get("original_title") or "")
        self.year.setText(str(cur.get("year") or ""))
        self.genres.setText(", ".join(cur.get("genres") or []))
        self.vote.setValue(float(cur.get("vote") or 0))
        self.tagline.setText(cur.get("tagline") or "")
        self.overview.setPlainText(cur.get("overview") or "")

    # --- vyhledání v TMDB
    def _find(self):
        if not self.settings or not self.settings["tmdb_key"]:
            QMessageBox.information(self, "TMDB", "Nejdřív nastavte TMDB klíč (Nastavení → Metadata).")
            return
        d = FixMatchDialog(self.settings, self.title.text().strip() or self.orig.text().strip(),
                           self.year.text().strip() or None, self.kind, self)
        d.setWindowTitle("Najít v databázi")
        if not d.exec() or not d.choice:
            return
        kind, tid, title = d.choice
        tm = Tmdb(self.settings["tmdb_key"], self.settings["language"], self.settings["fallback_language"])
        self.find_status.setText("Načítám údaje…")
        self.b_find.setEnabled(False)
        self._call = _Call(lambda: tm.movie(tid) if kind == "movie" else tm.tv(tid), self)
        self._call.result.connect(lambda meta, err: self._found(kind, tid, title, meta, err))
        self._call.start()

    def _found(self, kind, tid, title, meta, err):
        self.b_find.setEnabled(True)
        if err or not meta:
            self.find_status.setText(f"<span style='color:#e04848'>Chyba: {err or 'nic nenalezeno'}</span>")
            return
        self.rematch = (kind, tid, title, meta)
        self.kind = kind
        self.base = meta
        self.override = {}
        self._fill(meta)
        for picker, key in ((self.poster, "poster_path"), (self.backdrop, "backdrop_path")):
            picker.base, picker.value = meta.get(key), None
            picker._show()
        what = "film" if kind == "movie" else "seriál"
        self.find_status.setText(f"<span style='color:#2fa866'>✓ {meta.get('title')} ({meta.get('year')})</span> – "
                                 f"po uložení se {what} propojí s tímto titulem.")

    def _reset_all(self):
        if QMessageBox.question(self, "Vrátit", "Zahodit všechny ruční úpravy?") == QMessageBox.StandardButton.Yes:
            self.result_override = {}
            self.accept()

    def _ok(self):
        y = self.year.text().strip()
        if y and not (y.isdigit() and len(y) == 4):
            QMessageBox.warning(self, "Rok", "Rok zadejte jako čtyřmístné číslo.")
            return
        new = {
            "title": self.title.text().strip(),
            "original_title": self.orig.text().strip(),
            "year": y,
            "genres": [g.strip() for g in self.genres.text().split(",") if g.strip()],
            "vote": round(self.vote.value(), 1),
            "tagline": self.tagline.text().strip(),
            "overview": self.overview.toPlainText().strip(),
            "poster_path": self.poster.value,
            "backdrop_path": self.backdrop.value,
        }
        out = {}
        for k, val in new.items():
            if k in ("poster_path", "backdrop_path"):
                if val:
                    out[k] = val
                continue
            base = self.base.get(k)
            if k == "vote":
                base = round(float(base or 0), 1)
            elif k == "year":
                base = str(base or "")
            elif k == "genres":
                base = list(base or [])
            else:
                base = base or ""
            if val != base:
                out[k] = val
        self.result_override = out
        self.accept()


class EpisodeDialog(QDialog):
    """Úprava jednoho dílu: číslo řady/dílu, název a popis."""

    def __init__(self, row, base, override, show_title, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QTextEdit
        self.base = base or {}
        cur = dict(self.base)
        cur.update(override or {})
        self.setWindowTitle(f"Upravit díl – {show_title}")
        self.resize(560, 440)
        v = QVBoxLayout(self)
        pl = QLabel(row["rel_path"])
        pl.setProperty("role", "muted")
        pl.setWordWrap(True)
        v.addWidget(pl)
        f = QFormLayout()
        self.season = QSpinBox()
        self.season.setRange(0, 999)
        self.season.setValue(int(row["season"] or 0))
        self.season.setSpecialValueText("0 (speciály)")
        self.episode = QSpinBox()
        self.episode.setRange(0, 9999)
        self.episode.setValue(int(row["episode"] or 0))
        self.name = QLineEdit(cur.get("name") or "")
        self.overview = QTextEdit()
        self.overview.setPlainText(cur.get("overview") or "")
        f.addRow("Řada:", self.season)
        f.addRow("Díl:", self.episode)
        f.addRow("Název dílu:", self.name)
        f.addRow("Popis:", self.overview)
        v.addLayout(f)
        hint = QLabel("Číslo řady a dílu určuje, které informace z TMDB se k dílu načtou. "
                      "Název a popis vyplňte jen pokud chcete přepsat TMDB.")
        hint.setWordWrap(True)
        hint.setProperty("role", "muted")
        v.addWidget(hint)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.button(QDialogButtonBox.StandardButton.Ok).setText("Uložit")
        bb.button(QDialogButtonBox.StandardButton.Cancel).setText("Zrušit")
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def values(self):
        out = {}
        name = self.name.text().strip()
        ov = self.overview.toPlainText().strip()
        if name and name != (self.base.get("name") or ""):
            out["name"] = name
        if ov and ov != (self.base.get("overview") or ""):
            out["overview"] = ov
        return self.season.value(), self.episode.value(), out
