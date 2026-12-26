"""Hlavní okno Kinosálu."""
import logging

from PyQt6.QtCore import QByteArray, QSize, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QKeySequence, QPixmap, QShortcut
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMainWindow, QMenu, QMessageBox, QProgressBar, QPushButton,
                             QStackedWidget, QVBoxLayout, QWidget)

from ..config import APP_NAME, VERSION, IS_WINDOWS
from ..player import PlayerPage, mpv_available
from ..scanner import Scanner
from ..streamer import Streamer
from .common import apply_theme
from .dialogs import EpisodeDialog, FixMatchDialog, MetadataDialog, SettingsDialog, SourceDialog
from .library import episode_base, media_title, movie_base, movie_key, show_base
from .folders import FolderPage
from .pages import HomePage, LibraryPage, MovieDetailPage, PersonPage, ShowDetailPage

log = logging.getLogger("kinosal.ui")


class MetaJob(QThread):
    """Stáhne metadata jednoho titulu hned (nečeká na sken knihovny)."""
    done = pyqtSignal(str)

    def __init__(self, db, settings, jobs, parent=None):
        super().__init__(parent)
        self.db, self.settings, self.jobs = db, settings, jobs     # [(kind, tmdb_id), …]

    def run(self):
        err = ""
        sc = Scanner(self.db, self.settings)
        for kind, tid in self.jobs:
            try:
                sc.fetch_title(kind, tid, force=True)
            except Exception as e:
                log.exception("meta %s %s", kind, tid)
                err = str(e)
        self.db.close_thread()
        self.done.emit(err)


class ScanWorker(QThread):
    progress = pyqtSignal(str, int, int)
    changed = pyqtSignal()
    done = pyqtSignal(dict, list)

    def __init__(self, db, settings, mode="full", force=False, parent=None):
        super().__init__(parent)
        self.db, self.settings, self.mode, self.force = db, settings, mode, force
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        sc = Scanner(self.db, self.settings, progress=lambda m, c=0, t=0: self.progress.emit(m, c, t),
                     cancelled=lambda: self._cancel, changed=self.changed.emit)
        stats = {}
        try:
            if self.mode == "full":
                stats = sc.run(force_meta=self.force)
            else:
                sc.fetch_meta(force=self.force)
                stats = sc.stats
        except Exception as e:
            log.exception("scan")
            sc.errors.append(str(e))
        self.db.close_thread()
        self.done.emit(stats, sc.errors)


class MainWindow(QMainWindow):
    syncDone = pyqtSignal(int, object, object)
    libDone = pyqtSignal(object)
    remoteEvent = pyqtSignal(str, object)
    NAV = [("Domů", "home", "home"), ("Filmy", "movies", "film"), ("Seriály", "shows", "series"),
           ("Složky", "folders", "folder"), ("Nerozpoznané", "unmatched", "help")]

    def __init__(self, db, settings):
        super().__init__()
        self.db, self.settings = db, settings
        self.setWindowTitle(APP_NAME)
        self.resize(1360, 860)
        self.streamer = Streamer(db, settings)
        self.worker = None
        self.pending_scan = None
        self.history = []

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        root = QHBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        # --- levá navigace (jako TV Watch 4.0)
        from .nav import NavBar, NavButton
        from .icons import icon
        from ..config import VERSION
        side = QWidget()
        side.setFixedWidth(218)
        side.setObjectName("side")
        sv = QVBoxLayout(side)
        sv.setContentsMargins(14, 20, 14, 14)
        sv.setSpacing(2)
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo = QLabel()
        logo.setPixmap(self.windowIcon().pixmap(40, 40) if not self.windowIcon().isNull() else QPixmap())
        self._logo = logo
        bt = QVBoxLayout()
        bt.setSpacing(0)
        brand = QLabel(APP_NAME)
        brand.setObjectName("Brand")
        bsub = QLabel("filmy a seriály ze sítě")
        bsub.setObjectName("BrandSub")
        bt.addWidget(brand)
        bt.addWidget(bsub)
        brand_row.addWidget(logo)
        brand_row.addLayout(bt, 1)
        sv.addLayout(brand_row)
        sv.addSpacing(18)
        self.nav = NavBar([(t, ic) for t, _k, ic in self.NAV])
        self.nav.currentRowChanged.connect(self._nav)
        self.nav.rowClicked.connect(self._nav_clicked)
        sv.addWidget(self.nav)
        sv.addSpacing(14)
        sec = QLabel("NÁSTROJE")
        sec.setObjectName("Section")
        sec.setContentsMargins(16, 0, 0, 4)
        sv.addWidget(sec)
        self.tool_btns = []
        for txt, ic, fn in (("Zdroje", "globe", lambda: self.open_settings(0)),
                            ("Nastavení", "settings", lambda: self.open_settings())):
            b = NavButton(txt, ic, checkable=False)
            b.clicked.connect(lambda _=False, f=fn: f())
            self.tool_btns.append(b)
            sv.addWidget(b)
        sv.addStretch()
        self.lb_counts = QLabel("")
        self.lb_counts.setStyleSheet("padding: 0 8px; font-size: 9pt;")
        self.lb_counts.setProperty("role", "muted")
        self.lb_counts.setWordWrap(True)
        sv.addWidget(self.lb_counts)
        sv.addSpacing(8)
        bot = QHBoxLayout()
        bot.setSpacing(2)
        self.btn_theme = QPushButton()
        self.btn_theme.setObjectName("Icon")
        self.btn_theme.setIconSize(QSize(18, 18))
        self.btn_theme.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_theme.clicked.connect(self.toggle_theme)
        ver = QLabel("v" + VERSION)
        ver.setObjectName("BrandSub")
        bot.addWidget(self.btn_theme)
        bot.addStretch()
        bot.addWidget(ver)
        sv.addLayout(bot)
        self._theme_label()
        root.addWidget(side)
        self.side = side

        # --- obsah
        right = QWidget()
        self.right = right
        rv = QVBoxLayout(right)
        rv.setContentsMargins(0, 0, 0, 0)
        rv.setSpacing(0)
        top = QWidget()
        top.setObjectName("topbar")
        th = QHBoxLayout(top)
        th.setContentsMargins(16, 10, 16, 10)
        self.btn_back = QPushButton("‹  Zpět")
        self.btn_back.setObjectName("flat")
        self.btn_back.clicked.connect(self.back)
        th.addWidget(self.btn_back)
        th.addStretch()
        self.search = QLineEdit()
        self.search.setObjectName("Search")
        self.search.setPlaceholderText("Hledat ve filmech a seriálech…")
        self._search_act = self.search.addAction(icon("search", "#8a94a3", 18), QLineEdit.ActionPosition.LeadingPosition)
        self.search.setFixedWidth(340)
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._search)
        th.addWidget(self.search)
        self.prog = QProgressBar()
        self.prog.setFixedWidth(140)
        self.prog.setTextVisible(False)
        self.prog.setFixedHeight(6)
        self.prog.hide()
        self.lb_status = QLabel("")
        self.lb_status.setProperty("role", "muted")
        self.lb_status.setMaximumWidth(360)
        th.addWidget(self.lb_status)
        th.addWidget(self.prog)
        self.btn_scan = QPushButton("  Aktualizovat")
        self.btn_scan.setObjectName("primary")
        self.btn_scan.setIcon(icon("refresh", "#ffffff", 16))
        self.btn_scan.clicked.connect(lambda: self.scan())
        th.addWidget(self.btn_scan)
        rv.addWidget(top)
        self.top = top

        self.stack = QStackedWidget()
        rv.addWidget(self.stack, 1)
        root.addWidget(right, 1)

        from .common import view_bus
        view_bus().mode = settings.get("view_mode", "grid") or "grid"
        view_bus().changed.connect(lambda m: (self.settings.__setitem__("view_mode", m), self.settings.save()))
        self.pages = {
            "home": HomePage(db, settings),
            "movies": LibraryPage(db, "movies", "Filmy", settings=settings),
            "shows": LibraryPage(db, "shows", "Seriály", settings=settings),
            "unmatched": LibraryPage(db, "unmatched", "Nerozpoznané"),
            "search": LibraryPage(db, "search", "Hledání"),
            "movie": MovieDetailPage(db),
            "show": ShowDetailPage(db),
            "person": PersonPage(db, settings),
            "folders": FolderPage(db, settings),
        }
        # přehrávač je vrstva nad obsahem: velký přes celou plochu, nebo malý v rohu
        self.player = PlayerPage(db, settings, self.streamer, right)
        self.player.hide()
        self.player.closed.connect(self._after_play)
        self.syncDone.connect(self._sync_done)
        self.libDone.connect(self._lib_done)
        self.remoteEvent.connect(self._remote_event)
        QTimer.singleShot(3000, self.apply_remote)
        from .. import nas as _nas, cloud as _cloud
        _cloud.SAVE = self.settings.save
        _nas.configure(self.settings)
        self.player.fullscreenRequested.connect(self._fullscreen)
        self.player.nowPlaying.connect(lambda _m: self.refresh_counts())
        self.player.modeChanged.connect(self._player_mode)
        self.player.nextAway.connect(lambda mid: self.play_item({"media_id": mid, "position": 0}))
        right.installEventFilter(self)
        for key, p in self.pages.items():
            self.stack.addWidget(p)
            p.openItem.connect(self.open_item)
            p.playItem.connect(self.play_item)
            p.contextItem.connect(self.context_menu)
        for key in ("movie", "show"):
            self.pages[key].fixMatch.connect(self.fix_match)
            self.pages[key].editMeta.connect(self.edit_meta)
            self.pages[key].refreshMeta.connect(self.refresh_meta)
            self.pages[key].changed.connect(self._refresh_lists_quiet)
        self.pages["home"].addSource.connect(self.add_source)
        self.pages["home"].restoreRequested.connect(lambda: self.choose_sync_location(self))
        self.pages["unmatched"].suggestRequested.connect(self.open_suggestions)
        self.pages["folders"].playPath.connect(self.play_path)
        self.pages["home"].openSettings.connect(lambda: self.open_settings())

        QShortcut(QKeySequence("F5"), self, activated=lambda: self.scan())
        QShortcut(QKeySequence("Ctrl+F"), self, activated=lambda: self.search.setFocus())
        QShortcut(QKeySequence("Alt+Left"), self, activated=self._backspace)
        QShortcut(QKeySequence("Backspace"), self, activated=self._backspace)
        QShortcut(QKeySequence("Esc"), self, activated=self._esc)
        QShortcut(QKeySequence("Ctrl+Q"), self, activated=self.close)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.open_settings())

        geo = settings["window_geometry"]
        if geo:
            self.restoreGeometry(QByteArray.fromBase64(geo.encode()))
        self.nav.setCurrentRow(0)
        self.refresh_all()
        if settings.sources() and settings["scan_on_start"]:
            QTimer.singleShot(800, lambda: self.scan(quiet=True))
        elif settings.sources():
            QTimer.singleShot(1500, self.sync_progress)
        QTimer.singleShot(2500, self.ask_sync_location)
        # databáze sledování na NASu – pravidelně převzít změny z ostatních zařízení
        self._sync_timer = QTimer(self)
        self._sync_timer.timeout.connect(self.sync_progress)
        self._sync_timer.start(3 * 60 * 1000)
        # automatická aktualizace knihovny na pozadí
        self._autoscan = QTimer(self)
        self._autoscan.timeout.connect(self._auto_scan)
        self._apply_autoscan()
        # kontrola nové verze (nejvýš jednou za den)
        import time as _t
        if settings["check_updates"] and _t.time() - float(settings["last_update_check"] or 0) > 20 * 3600:
            QTimer.singleShot(6000, lambda: self.check_updates(quiet=True))
        QShortcut(QKeySequence("F11"), self, activated=self._toggle_window_fullscreen)
        ok, err = mpv_available()
        if not ok:
            QTimer.singleShot(1200, lambda: QMessageBox.warning(
                self, "Přehrávač se nenačetl",
                "Přehrávací jádro (libmpv) se nepodařilo načíst. Zkuste Kinosál přeinstalovat, "
                "případně aktualizovat ovladač grafické karty.\n\n" + err if IS_WINDOWS else
                "Pro přehrávání je potřeba knihovna libmpv.\n\n"
                "Fedora: sudo dnf install mpv-libs\nUbuntu/Debian: sudo apt install libmpv2\n"
                "Arch: sudo pacman -S mpv\n\n" + err))

    # ---------------------------------------------------------- navigace
    def show_page(self, key, push=True):
        cur = self.stack.currentWidget()
        if push and cur is not None:
            for k, p in self.pages.items():
                if p is cur and (not self.history or self.history[-1] != (k, getattr(p, "item", None))):
                    self.history.append((k, getattr(p, "item", None)))
        self.stack.setCurrentWidget(self.pages[key])
        self.btn_back.setVisible(bool(self.history) and key in ("movie", "show", "search", "person")
                                 or (bool(self.history) and key in ("movies", "shows")
                                     and self.history[-1][0] in ("movie", "show", "person")))

    def _nav(self, row):
        if row < 0:
            return
        if self.player.mode == "full":
            self.player.minimize()      # video hraje dál v rohu
        key = self.NAV[row][1]
        self.history.clear()
        if self.search.text():
            self.search.blockSignals(True)
            self.search.clear()
            self.search.blockSignals(False)
        page = self.pages[key]
        if hasattr(page, "genre") and page.genre.currentIndex() > 0:
            page.genre.setCurrentIndex(0)      # z menu vždy bez filtru žánru
        if getattr(page, "collection", None):
            page.set_collection(None)
        if self.settings["tv_mode"]:
            QTimer.singleShot(50, lambda p=page: self._focus_content(p))
        page.refresh()
        self.show_page(key, push=False)

    def _nav_clicked(self, row):
        """Klik na už vybranou položku menu (např. z detailu zpět na Filmy) – také přepnout."""
        key = self.NAV[row][1]
        page = self.pages[key]
        filtered = hasattr(page, "genre") and page.genre.currentIndex() > 0
        if self.current_key() != key or filtered or getattr(page, "collection", None):
            self._nav(row)

    def back(self):
        if not self.history:
            return
        key, item = self.history.pop()
        page = self.pages[key]
        if key == "movie" and item:
            page.show_item(item)
        elif key == "show" and item:
            page.show_item(item, keep_tab=True)
        elif key == "person" and item:
            page.show_item(item)
        else:
            page.refresh()
        self.show_page(key, push=False)

    def _backspace(self):
        if self.player.mode == "full":
            self.player.minimize()
        elif self.current_key() == "folders" and not self.search.hasFocus():
            self.pages["folders"].up()
        elif not self.search.hasFocus():
            self.back()

    def _esc(self):
        if self.player.mode == "full":
            self.player.escape()
        elif self.search.text():
            self.search.clear()
        else:
            self.back()

    def _search(self, text):
        if text.strip():
            p = self.pages["search"]
            if self.stack.currentWidget() is not p:
                p.refresh()
                self.show_page("search")
            p.set_query(text)
        elif self.stack.currentWidget() is self.pages["search"]:
            self.back()

    def open_item(self, item):
        t = item.get("type")
        if t == "movie":
            self.pages["movie"].show_item(item)
            self.show_page("movie")
        elif t == "show":
            self.pages["show"].show_item(item)
            self.show_page("show")
        elif t == "person":
            self.pages["person"].show_item(item)
            self.show_page("person")
        elif t == "genre":
            key = item.get("kind") or "movies"
            page = self.pages[key]
            page.refresh()
            page.set_genre(item["genre"])
            self.show_page(key)
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(1 if key == "movies" else 2)
            self.nav.blockSignals(False)
        elif t == "collection":
            page = self.pages["movies"]
            page.refresh()
            page.set_collection(item["collection_id"], item.get("title"))
            self.show_page("movies")
            self.nav.blockSignals(True)
            self.nav.setCurrentRow(1)
            self.nav.blockSignals(False)
        elif t in ("resume", "episode"):
            self.play_item(item)

    def current_key(self):
        cur = self.stack.currentWidget()
        for k, p in self.pages.items():
            if p is cur:
                return k
        return "home"

    def refresh_counts(self):
        c = self.db.counts()
        self.lb_counts.setText(f"{c['movies']} filmů · {c['shows']} seriálů\n{c['unmatched']} nerozpoznaných · {c['files']} souborů")

    def refresh_all(self):
        self.pages[self.current_key()].refresh()
        c = self.db.counts()
        self.lb_counts.setText(f"{c['movies']} filmů · {c['shows']} seriálů\n{c['unmatched']} nerozpoznaných · {c['files']} souborů")

    def _refresh_lists_quiet(self):
        c = self.db.counts()
        self.lb_counts.setText(f"{c['movies']} filmů · {c['shows']} seriálů\n{c['unmatched']} nerozpoznaných · {c['files']} souborů")

    # ---------------------------------------------------------- přehrávání
    def play_item(self, item):
        ok, err = mpv_available()
        if not ok:
            QMessageBox.critical(self, "Chybí libmpv", err)
            return
        mid = item.get("media_id")
        if not mid:
            return
        pos = item.get("position")
        if pos is None:
            pr = self.db.progress(mid)
            pos = pr["position"] if pr and not pr["watched"] else 0
        self._play_token = token = object()
        m = self.db.media(mid)
        cfg = self.settings.source(m["source_id"]) if m else None
        if item.get("cloud"):
            self._play_away(mid, pos or 0, prepare=True)
            return
        if not cfg or cfg.get("type", "smb") != "smb":
            self._play_direct(mid, pos or 0)
            return
        # doma se hraje přímo ze serveru; mimo domov (server není vidět) přes pCloud / OneDrive
        from .. import away
        from ..player_extras import run_bg

        def done(ok, _err):
            if self._play_token is not token:         # mezitím se pustilo něco jiného
                return
            if ok:
                self._play_direct(mid, pos or 0)
            else:
                self._play_away(mid, pos or 0)
        run_bg(lambda: away.reachable(cfg), done)

    def away_watcher(self):
        if getattr(self, "_away", None) is None:
            from .awaydlg import Watcher
            self._away = Watcher(self.settings, self)
            self._away.ready.connect(self._away_ready)
        return self._away

    def _play_away(self, mid, pos, prepare=False):
        from .. import away
        from .awaydlg import AwayDialog
        m = self.db.media(mid)
        ref = away.ref(self.settings.source(m["source_id"]), m["rel_path"])
        accs = self.settings.get("clouds") or []
        if not accs:
            box = QMessageBox(self)
            box.setWindowTitle("Server není vidět")
            box.setText("Úložiště s videi odsud není dostupné.")
            box.setInformativeText("Mimo domov umí Kinosál přehrávat přes pCloud nebo OneDrive. Stačí se jednou přihlásit "
                                   "ke stejnému účtu, jaký má počítač doma v roli serveru.")
            b = box.addButton("Přihlásit…", QMessageBox.ButtonRole.AcceptRole)
            d = box.addButton("Zkusit přímo ze sítě", QMessageBox.ButtonRole.ActionRole)
            box.addButton("Zrušit", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b:
                self.open_settings("remote")
            elif box.clickedButton() is d:
                self._play_direct(mid, pos)
            return
        if ref is None:
            QMessageBox.information(self, "Přes cloud", "Tohle video je v místní složce tohoto počítače, server doma ho nezná.")
            return
        title = media_title(self.db, m)
        d = AwayDialog(self.away_watcher(), accs, mid, title, ref, pos, self, prepare)
        d.play.connect(lambda acc, st: self._play_cloud(mid, pos, acc, st))
        d.direct.connect(lambda: self._play_direct(mid, pos))
        self._away_dlg = d
        d.show()

    def _play_cloud(self, mid, pos, acc, st):
        self._play_direct(mid, pos, (acc, st))
        # další díl si server začne chystat hned, ať na něj po titulcích není potřeba čekat
        nxt = self.db.next_episode(mid)
        if not nxt or not (self.settings.get("remote") or {}).get("prefetch", True):
            return
        from .. import away, cloud
        from ..player_extras import run_bg
        ref = away.ref(self.settings.source(nxt["source_id"]), nxt["rel_path"])
        if ref:
            title, c = media_title(self.db, nxt), cloud.make(acc, self.settings.save)
            run_bg(lambda: away.ensure(c, ref, title, auto=True), lambda _r, e: e and log.info("další díl: %s", e))

    def _away_ready(self, job):
        from PyQt6 import sip
        d = getattr(self, "_away_dlg", None)
        if job["quiet"] or (d is not None and not sip.isdeleted(d) and d.isVisible() and d.media_id == job["media_id"]):
            return
        self.notify("Připraveno k přehrání", f"{job['title']} je v cloudu. Pusťte ho v Kinosálu tlačítkem Přehrát.")

    def _play_direct(self, mid, pos, cloud=None):
        try:
            self.player.play(mid, pos, title_fn=lambda row: media_title(self.db, row), cloud=cloud)
        except Exception as e:
            log.exception("play")
            QMessageBox.critical(self, "Přehrávání", f"Nepodařilo se spustit přehrávání:\n{e}")

    def play_path(self, src, rel, size, mtime, subs):
        """Video ze záložky Složky – když ještě není v knihovně, přidá se (rozpozná se při příštím skenu)."""
        mid, _new = self.db.upsert_file(src["id"], rel, size, mtime, subs)
        self.db.commit()
        self.play_item({"media_id": mid, "position": None})

    def _after_play(self):
        self.refresh_all()
        self.sync_progress()

    # ---------------------------------------------------------- společný průběh s Androidem
    def sync_progress(self):
        """Databáze sledování na NASu (.kinosal/sync) – sladí pokračování a zhlédnuté s Androidem a dalšími PC."""
        if not self.settings["sync_progress"] or getattr(self, "_syncing", False) or \
                not (self.settings.sources() or self.settings.get("sync_location")):
            return
        self._syncing = True
        import threading
        from .. import sync as nas_sync

        def run():
            taken, devices, err, extra = 0, [], None, {}
            try:
                taken, devices, err = nas_sync.sync(self.db, self.settings)
                if not err:
                    from .. import libsync
                    extra = libsync.sync_all(self.db, self.settings)   # shody, metadata, nastavení
            except Exception as e:
                err = str(e)
            finally:
                try:
                    self.db.close_thread()
                except Exception:
                    pass
            self.syncDone.emit(taken, devices, err)
            if extra:
                self.libDone.emit(extra)
        threading.Thread(target=run, daemon=True, name="kinosal-sync").start()

    def ask_sync_location(self):
        """Při prvním spuštění (a po přidání prvního zdroje) se zeptat, kde na NASu má být databáze sledování."""
        if self.settings.get("sync_location") or self.settings.get("sync_asked") or not self.settings.sources():
            return
        self.settings["sync_asked"] = True
        self.settings.save()
        box = QMessageBox(self)
        box.setWindowTitle("Data Kinosálu")
        box.setText("<b>Kam ukládat data Kinosálu?</b>")
        box.setInformativeText("Kde jste skončili, co máte zhlédnuté, metadata a nastavení. Může to být složka v pCloudu, na "
                               "OneDrivu nebo na NASu. Na všech zařízeních (PC, Android) pak vyberte <b>totéž</b> a můžete "
                               "pokračovat tam, kde jste jinde přestali.\n\nLze změnit kdykoli v Nastavení → Metadata.")
        b_pick = box.addButton("Vybrat…", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Teď ne", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        if box.clickedButton() is b_pick:
            self.choose_sync_location(self)

    def choose_sync_location(self, parent=None):
        from .clouddlg import ChooseDbDialog
        from .netwizard import NetworkWizard
        ch = ChooseDbDialog(self.settings, parent or self)
        if not ch.exec() or not ch.choice:
            return False
        if ch.choice == "nas":
            loc = self.settings.get("sync_location") or {}
            d = NetworkWizard(self.settings, parent or self, host=loc.get("host"), pick_folder=True)
            if not d.exec() or not d.result_sources:
                return False
            self.settings["sync_location"] = d.result_sources[0]
        else:
            self.use_cloud(next(a for a in self.settings["clouds"] if a["id"] == ch.choice["account"]))
            return True
        self._location_changed()
        return True

    def use_cloud(self, acc):
        """Databáze, metadata i videa na cestu v tomhle cloudu."""
        self.settings["sync_location"] = {"kind": "cloud", "account": acc["id"], "path": ""}
        self.settings["remote"] = dict(self.settings.get("remote") or {}, default_cloud=acc["type"])
        self._location_changed()

    def _location_changed(self):
        self.settings["sync_progress"] = True
        self.settings["sync_hash"] = None
        self.settings["common_hash"] = None        # nová složka → sloučit nastavení (u čisté instalace = obnovit)
        self.settings["matches_hash"] = None
        self.settings.save()
        self.sync_progress()

    def _lib_done(self, extra):
        """Výsledek synchronizace knihovny přes NAS (nastavení, zdroje, shody z jiných zařízení)."""
        if extra.get("settings"):
            self.notify("Nastavení převzato", "Ze společné databáze na NASu (jiné zařízení).")
            try:
                from .common import apply_theme
                from PyQt6.QtWidgets import QApplication
                apply_theme(QApplication.instance(), self.settings["theme"], self.settings.get("accent", ""))
            except Exception:
                pass
        if extra.get("sources"):
            self.scan()
        elif extra.get("jobs"):
            self.refresh_all()
            self.fetch_now(extra["jobs"])
        elif extra.get("settings"):
            self.refresh_all()

    def _sync_done(self, taken, devices, err):
        self._syncing = False
        import time as _t
        self.sync_state = {"time": _t.time(), "taken": taken, "devices": devices or [], "error": err}
        if err:
            self.statusBar().showMessage("⚠ Synchronizace: " + err, 10000)
        if taken:
            self.statusBar().showMessage(f"Převzato z jiných zařízení: {taken}", 6000)
            self.refresh_all()

    def _player_mode(self, mode):
        self._place_player()
        if mode == "mini":
            self.refresh_all()          # aktualizovat průběh sledování na stránce pod přehrávačem
            self.stack.currentWidget().setFocus()

    def _place_player(self):
        r = self.right.rect()
        if self.player.mode == "full":
            self.player.setGeometry(r)
        elif self.player.mode == "mini":
            w = max(300, min(480, r.width() // 3))
            h = w * 9 // 16
            self.player.setGeometry(r.width() - w - 24, r.height() - h - 24, w, h)
        self.player.raise_()

    def eventFilter(self, obj, e):
        if obj is getattr(self, "right", None) and e.type() == e.Type.Resize:
            self._place_player()
        return super().eventFilter(obj, e)

    def _fullscreen(self, on):
        self.side.setVisible(not on)
        if on:
            self._was_maximized = self.isMaximized()
            self.showFullScreen()
        else:
            self.showMaximized() if getattr(self, "_was_maximized", False) else self.showNormal()

    # ---------------------------------------------------------- kontextové menu
    def context_menu(self, item, pos):
        m = QMenu(self)
        t = item.get("type")
        ids = self._media_ids(item)
        if t in ("movie", "show"):
            m.addAction("Zobrazit detail", lambda: self.open_item(item))
        if item.get("media_id") and t != "show":
            pr = self.db.progress(item["media_id"])
            if pr and pr["position"] and not pr["watched"] and pr["position"] > 30:
                m.addAction("▶  Pokračovat", lambda: self.play_item({"media_id": item["media_id"]}))
                m.addAction("↺  Přehrát od začátku", lambda: self.play_item({"media_id": item["media_id"], "position": 0}))
            else:
                m.addAction("▶  Přehrát", lambda: self.play_item({"media_id": item["media_id"], "position": 0}))
            if self.settings.get("clouds"):
                m.addAction("☁  Připravit v cloudu (na cestu)…",
                            lambda: self.play_item({"media_id": item["media_id"], "cloud": True}))
        m.addSeparator()
        m.addAction("✓  Označit jako zhlédnuté", lambda: self._mark(ids, True))
        m.addAction("○  Označit jako nezhlédnuté", lambda: self._mark(ids, False))
        if t in ("movie", "show"):
            m.addSeparator()
            m.addAction("✎  Upravit metadata…", lambda: self.edit_meta(item))
            m.addAction("Opravit shodu…", lambda: self.fix_match(item))
        if t == "episode":
            series = {"type": "show", "show_id": item["show_id"]}
            m.addSeparator()
            m.addAction("✎  Upravit díl…", lambda: self.edit_episode(item))
            m.addSeparator()
            sub = m.addMenu("Celý seriál")
            sub.addAction("✎  Upravit metadata seriálu…", lambda: self.edit_meta(series))
            sub.addAction("Opravit shodu seriálu…", lambda: self.fix_match(series))
            sub.addAction("✓  Označit celý seriál jako zhlédnutý", lambda: self._mark(self._media_ids(series), True))
            m.addAction("Přesunout jen tento díl do jiného seriálu…", lambda: self.move_episode(item))
        if t == "resume":
            m.addAction("Odebrat z „Pokračovat“", lambda: self._mark([item["media_id"]], False))
        m.exec(pos)

    def _media_ids(self, item):
        if item.get("type") == "show":
            return [e["id"] for e in self.db.episodes(item["show_id"])]
        if item.get("type") == "movie" and item.get("tmdb_id"):
            return [f["id"] for f in self.db.movie_files(item["tmdb_id"])]
        return [item["media_id"]] if item.get("media_id") else []

    def _mark(self, ids, watched):
        self.db.set_watched(ids, watched)
        self.refresh_all()

    # ---------------------------------------------------------- shody a metadata
    def fix_match(self, item):
        if item.get("type") in ("episode", "resume") and item.get("show_id"):
            item = {"type": "show", "show_id": item["show_id"]}   # shoda platí pro celý seriál
        if item.get("type") == "show":
            show = self.db.show(item["show_id"])
            q, year, kind = (item.get("title") or (show["title"] if show else "")), None, "tv"
        else:
            row = self.db.media(item["media_id"])
            q = row["title_guess"] or item.get("title")
            year, kind = row["year_guess"], ("tv" if row["kind"] == "episode" else "movie")
        d = FixMatchDialog(self.settings, q, year, kind, self)
        if not d.exec() or not d.choice:
            return
        new_kind, tmdb_id, title = d.choice
        ids = self._media_ids(item)
        first = self.db.media(ids[0]) if ids else None
        was_movie = bool(first) and first["kind"] == "movie"
        if new_kind == "movie":
            for mid in ids:
                self.db.assign_movie(mid, tmdb_id)
            target = {"type": "movie", "media_id": ids[0], "tmdb_id": tmdb_id}
        else:
            sid = self.db.assign_show(ids, tmdb_id, title)
            target = {"type": "show", "show_id": sid}
        self._reopen(target)                       # změna je uložená hned
        self.fetch_now([("movie" if new_kind == "movie" else "tv", tmdb_id)], after=lambda: self._reopen(target))
        if new_kind == "movie" or was_movie:
            self.propagate_match(ids, new_kind, tmdb_id, title)

    def open_suggestions(self):
        from .suggest import SuggestDialog
        d = SuggestDialog(self.db, self)
        if not d.exec() or not d.result:
            return
        jobs = set()
        for r, kind, tid, title in d.result:
            if kind == "movie":
                self.db.assign_movie(r["id"], tid)
            else:
                ids = [e["id"] for e in self.db.episodes(r["show_id"])] if r["kind"] == "episode" and r["show_id"] \
                    else [r["id"]]
                self.db.assign_show(ids, tid, title)
            jobs.add(("movie" if kind == "movie" else "tv", tid))
        self.notify("Návrhy shod", f"Přiřazeno: {len(d.result)}")
        self.refresh_all()
        self.fetch_now(sorted(jobs))

    def propagate_match(self, ids, kind, tmdb_id, title):
        """Opravená shoda „Bigman 1“ → stejně i Bigman 2–6 (další díly kolekce), na pozadí."""
        if not self.settings["tmdb_key"] or not ids:
            return
        from ..player_extras import run_bg

        def job():
            sc = Scanner(self.db, self.settings)
            return sc.propagate(ids, kind, tmdb_id, title)

        def done(res, err):
            if err or not res or not res[0]:
                return
            n, jobs = res
            self.notify("Opraveno i pro další díly", f"Podle opravené shody se přiřadilo dalších {n} souborů téže řady.")
            self.refresh_all()
            self.fetch_now(jobs)
        run_bg(job, done)

    def move_episode(self, item):
        row = self.db.media(item["media_id"])
        d = FixMatchDialog(self.settings, row["title_guess"] or "", None, "tv", self)
        d.setWindowTitle("Přesunout díl do seriálu")
        if not d.exec() or not d.choice:
            return
        kind, tmdb_id, title = d.choice
        if kind == "movie":
            self.db.assign_movie(row["id"], tmdb_id)
        else:
            self.db.assign_show([row["id"]], tmdb_id, title)
        cur = self.pages["show"].item if self.current_key() == "show" else None
        job = [("movie" if kind == "movie" else "tv", tmdb_id)]
        if cur and not self.db.show(cur["show_id"]):
            self.fetch_now(job, after=self.back)
        else:
            self.refresh_all()
            self.fetch_now(job)

    # ---------------------------------------------------------- ruční úpravy
    def edit_meta(self, item):
        if item.get("type") in ("episode", "resume") and item.get("show_id"):
            item = {"type": "show", "show_id": item["show_id"]}
        if item.get("type") == "show":
            show = self.db.show(item["show_id"])
            if not show:
                return
            key = f"show:{show['id']}"
            base = dict(show_base(self.db, show))
            base.setdefault("title", show["title"])
            heading = f"Upravit seriál – {base.get('title')}"
        else:
            row = self.db.media(item["media_id"])
            if not row:
                return
            key = movie_key(row)
            base = dict(movie_base(self.db, row))
            if not base:
                base = {"title": row["title_guess"] or "", "year": str(row["year_guess"] or "")}
            heading = f"Upravit film – {base.get('title')}"
        kind = "tv" if item.get("type") == "show" else "movie"
        d = MetadataDialog(base, self.db.override(key), heading, self, settings=self.settings, kind=kind)
        if not d.exec() or d.result_override is None:
            return
        if d.rematch:     # „Najít v databázi“ – přepojit na nový titul
            new_kind, tid, title, meta = d.rematch
            self.db.set_meta(f"{'movie' if new_kind == 'movie' else 'tv'}:{tid}", self.settings["language"], meta)
            ids = self._media_ids(item)
            self.db.set_override(key, None)
            if new_kind == "movie":
                for mid in ids:
                    self.db.assign_movie(mid, tid)
                key = f"movie:{tid}"
                target = {"type": "movie", "media_id": ids[0], "tmdb_id": tid}
            else:
                sid = self.db.assign_show(ids, tid, title)
                key = f"show:{sid}"
                target = {"type": "show", "show_id": sid}
            self.db.set_override(key, d.result_override)
            self._reopen(target)
            if new_kind != "movie":
                self.fetch_now([("tv", tid)], after=lambda: self._reopen(target))
        else:
            self.db.set_override(key, d.result_override)
            self.refresh_all()

    def edit_episode(self, item):
        row = self.db.media(item["media_id"])
        show = self.db.show(row["show_id"]) if row and row["show_id"] else None
        if not row or not show:
            return
        okey = f"ep:{row['id']}"
        d = EpisodeDialog(row, episode_base(self.db, show, row), self.db.override(okey), show["title"], self)
        if not d.exec():
            return
        season, episode, ovr = d.values()
        changed_num = (season, episode) != (row["season"] or 0, row["episode"] or 0)
        self.db.x("UPDATE media SET season=?, episode=?, match_state=CASE WHEN match_state='new' THEN 'manual' "
                  "ELSE match_state END WHERE id=?", (season, episode, row["id"]))
        self.db.set_override(okey, ovr)
        self.refresh_all()
        if changed_num and show["tmdb_id"]:
            self.fetch_now([("tv", show["tmdb_id"])])   # dotáhne případně novou řadu z TMDB

    def _reopen(self, target):
        key = self.current_key()
        if key in ("movie", "show"):
            self.open_item_replace(target)
        else:
            self.refresh_all()

    def open_item_replace(self, target):
        page = self.pages["movie" if target["type"] == "movie" else "show"]
        page.show_item(target)
        self.stack.setCurrentWidget(page)
        self.refresh_all()

    def refresh_meta(self, item):
        if item.get("type") == "show":
            show = self.db.show(item["show_id"])
            if show and show["tmdb_id"]:
                self.db.x("DELETE FROM meta WHERE key=? OR key LIKE ?", (f"tv:{show['tmdb_id']}", f"season:{show['tmdb_id']}:%"))
        else:
            row = self.db.media(item["media_id"])
            if row and row["tmdb_id"]:
                self.db.x("DELETE FROM meta WHERE key=?", (f"movie:{row['tmdb_id']}",))
        job = []
        if item.get("type") == "show":
            if show and show["tmdb_id"]:
                job = [("tv", show["tmdb_id"])]
        elif row and row["tmdb_id"]:
            job = [("movie", row["tmdb_id"])]
        self.fetch_now(job, after=lambda: self.open_item_replace(item))

    # ---------------------------------------------------------- skenování
    def scan(self, quiet=False, force=False):
        if not self.settings.sources():
            self.add_source()
            return
        self._run_worker("full", force)

    def _run_worker(self, mode, force, after=None):
        if self.worker and self.worker.isRunning():
            self.pending_scan = (mode, force, after)
            return
        import time as _t
        self._scan_t0 = _t.time()
        self.worker = ScanWorker(self.db, self.settings, mode, force, self)
        self.worker.progress.connect(self._progress)
        self.worker.changed.connect(self._live_refresh)
        self.worker.done.connect(lambda st, err: self._scan_done(st, err, after))
        self.btn_scan.setEnabled(False)
        self.prog.show()
        self.prog.setRange(0, 0)
        self.worker.start()

    def _live_refresh(self):
        """Během skenování průběžně překreslí seznamy (plakáty naskakují postupně)."""
        from PyQt6.QtWidgets import QApplication
        if QApplication.activeModalWidget() is not None or QApplication.activePopupWidget() is not None:
            return
        key = self.current_key()
        if key in ("home", "movies", "shows", "unmatched"):
            self.pages[key].refresh()
        self.refresh_counts()

    def fetch_now(self, jobs, after=None):
        """Metadata konkrétních titulů hned, v samostatném vlákně."""
        if not self.settings["tmdb_key"]:
            if after:
                after()
            return
        job = MetaJob(self.db, self.settings, jobs, self)
        self._meta_jobs = getattr(self, "_meta_jobs", [])
        self._meta_jobs.append(job)
        self.lb_status.setText("Stahuji údaje z TMDB…")

        def finished(err):
            self._meta_jobs.remove(job)
            self.lb_status.setText(f"⚠ {err}" if err else "✓ Uloženo")
            QTimer.singleShot(4000, lambda: self.lb_status.setText(""))
            if after:
                after()
            else:
                self.refresh_all()
        job.done.connect(finished)
        job.start()

    def _progress(self, msg, cur, tot):
        fm = self.lb_status.fontMetrics()
        self.lb_status.setText(fm.elidedText(msg, Qt.TextElideMode.ElideMiddle, 340))
        if tot:
            self.prog.setRange(0, tot)
            self.prog.setValue(cur)
        else:
            self.prog.setRange(0, 0)

    # ---------------------------------------------------------- aktualizace na pozadí, oznámení, nová verze
    def _apply_autoscan(self):
        h = int(self.settings["auto_scan_hours"] or 0)
        if h > 0:
            self._autoscan.start(h * 3600 * 1000)
        else:
            self._autoscan.stop()

    def _auto_scan(self):
        if self.settings.sources() and not (self.worker and self.worker.isRunning()):
            self._autoscan_running = True
            self.scan(quiet=True)

    # ---------- požadavky z mobilu (pCloud / OneDrive)
    def remote_on(self):
        return bool((self.settings.get("remote") or {}).get("enabled"))

    def apply_remote(self):
        """Zapne/vypne vyřizování požadavků podle nastavení; běží i se zavřeným oknem (v oznamovací oblasti)."""
        from PyQt6.QtWidgets import QApplication
        QApplication.setQuitOnLastWindowClosed(not self.remote_on())
        srv = getattr(self, "_remote", None)
        if self.remote_on():
            if srv is None:
                from ..server.core import AppConfig, Server
                self._remote = srv = Server(AppConfig(self.settings), self.remoteEvent.emit)
            srv.start()
            self._make_tray()
        elif srv is not None:
            srv.shutdown()
            self._remote = None
            if getattr(self, "_tray", None) is not None:
                self._tray.setToolTip("Kinosál")
                if self.isHidden():          # bez role serveru nemá proč zůstat schovaný
                    self.showMinimized()

    def _remote_event(self, kind, data):
        t = getattr(self, "_tray", None)
        if kind == "status" and t is not None and isinstance(data, dict):
            from .remotetab import describe
            t.setToolTip(("Kinosál – " + describe(data))[:120])
        elif kind == "poll" and t is not None:
            t.setToolTip("Kinosál – čeká na požadavky z mobilu")
        elif kind == "replaced":
            # jiný počítač byl označen jako server → tady zpět na klienta
            self.settings["remote"]["enabled"] = False
            self.settings.save()
            self.apply_remote()
            self.notify("Tento počítač už není server", f"Požadavky z mobilu teď vyřizuje {data}.")

    def _make_tray(self):
        from PyQt6.QtWidgets import QMenu, QSystemTrayIcon
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return None
        if getattr(self, "_tray", None) is None:
            self._tray = QSystemTrayIcon(self.windowIcon(), self)
            self._tray.setToolTip("Kinosál")

            def show(*_a):
                self.showNormal()
                self.raise_()
                self.activateWindow()
            menu = QMenu(self)
            menu.addAction("Otevřít Kinosál", show)
            menu.addAction("Ukončit", self.quit_app)
            self._tray.setContextMenu(menu)
            self._tray.activated.connect(
                lambda r: show() if r != QSystemTrayIcon.ActivationReason.Context else None)
            self._tray.messageClicked.connect(show)
        self._tray.show()
        return self._tray

    def quit_app(self):
        self._quitting = True
        self.close()
        from PyQt6.QtWidgets import QApplication
        QApplication.quit()

    def notify(self, title, text):
        """Oznámení na ploše (přes ikonu v oznamovací oblasti), jinak ve stavovém řádku."""
        if self._make_tray():
            self._tray.showMessage(title, text, self.windowIcon(), 8000)
        else:
            self.statusBar().showMessage(f"{title}: {text}", 15000)

    def _new_titles(self, since):
        """Názvy nově přidaných filmů a seriálů (pro oznámení)."""
        from .library import file_title, movie_info, show_info
        rows = self.db.q("SELECT * FROM media WHERE added >= ?", (since,))
        shows, movies = {}, []
        for r in rows:
            if r["kind"] == "episode" and r["show_id"]:
                shows[r["show_id"]] = shows.get(r["show_id"], 0) + 1
            elif r["kind"] == "movie":
                movies.append(movie_info(self.db, r).get("title") or file_title(r))
        out = []
        for sid, n in shows.items():
            sh = self.db.show(sid)
            t = (show_info(self.db, sh).get("title") if sh else None) or (sh["title"] if sh else "?")
            out.append(f"{t} ({n} {'díl' if n == 1 else 'díly' if n < 5 else 'dílů'})")
        return out + movies

    def check_updates(self, quiet=False):
        import time as _t
        from ..updater import check
        from ..player_extras import run_bg
        self.settings["last_update_check"] = _t.time()
        self.settings.save()

        def done(res, err):
            if err:
                if not quiet:
                    QMessageBox.warning(self, "Aktualizace", f"Kontrola se nepodařila:\n{err}")
                return
            if not res:
                if not quiet:
                    QMessageBox.information(self, "Aktualizace", "Máte nejnovější verzi Kinosálu.")
                return
            ver, page, asset, notes = res
            box = QMessageBox(self)
            box.setWindowTitle("Nová verze Kinosálu")
            box.setText(f"<b>K dispozici je Kinosál {ver}</b> (máte {self._version()}).")
            box.setInformativeText(notes[:800])
            b_dl = box.addButton("Stáhnout", QMessageBox.ButtonRole.AcceptRole)
            box.addButton("Později", QMessageBox.ButtonRole.RejectRole)
            box.exec()
            if box.clickedButton() is b_dl:
                from PyQt6.QtCore import QUrl
                from PyQt6.QtGui import QDesktopServices
                QDesktopServices.openUrl(QUrl(asset or page))
        run_bg(check, done)

    @staticmethod
    def _version():
        from ..config import VERSION
        return VERSION

    def _focus_content(self, page):
        """Režim TV: po výběru v menu přejde ovládání šipkami rovnou na plakáty."""
        from PyQt6.QtWidgets import QAbstractItemView
        for v in page.findChildren(QAbstractItemView):
            if v.isVisible() and v.model() is not None and v.model().rowCount() > 0:
                v.setFocus()
                if not v.currentIndex().isValid():
                    v.setCurrentIndex(v.model().index(0, 0))
                return

    def _toggle_window_fullscreen(self):
        if self.player.mode == "full":
            self.player.toggle_fullscreen()
        elif self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _scan_done(self, stats, errors, after):
        self.btn_scan.setEnabled(True)
        if stats.get("new") and getattr(self, "_scan_t0", 0):
            names = self._new_titles(self._scan_t0 - 5)
            if names and (getattr(self, "_autoscan_running", False) or not self.isActiveWindow()):
                self.notify(f"Kinosál – nové v knihovně ({stats['new']})", "\n".join(names[:5]) +
                            (f"\n… a další ({len(names) - 5})" if len(names) > 5 else ""))
        self._autoscan_running = False
        self.prog.hide()
        parts = []
        if stats.get("new"):
            parts.append(f"nové: {stats['new']}")
        if stats.get("removed"):
            parts.append(f"odebráno: {stats['removed']}")
        if stats.get("failed"):
            parts.append(f"nerozpoznáno: {stats['failed']}")
        self.lb_status.setText(("Hotovo – " + ", ".join(parts)) if parts else "Knihovna je aktuální")
        QTimer.singleShot(8000, lambda: self.lb_status.setText(""))
        if errors:
            uniq = list(dict.fromkeys(errors))[:6]
            self.statusBar().showMessage("⚠ " + " | ".join(uniq), 20000)
        if after:
            after()
        else:
            self.refresh_all()
        self.sync_progress()
        if self.pending_scan:
            mode, force, aft = self.pending_scan
            self.pending_scan = None
            self._run_worker(mode, force, aft)

    # ---------------------------------------------------------- vzhled
    def _theme_label(self):
        from .common import T, THEMES, THEME_ORDER
        from .icons import icon
        nxt = THEME_ORDER[(THEME_ORDER.index(T.name) + 1) % len(THEME_ORDER)] if T.name in THEME_ORDER else "dark"
        self.btn_theme.setIcon(icon({"dark": "sun", "light": "palette", "mussel": "moon"}.get(T.name, "sun"), T.MUTED, 18))
        self.btn_theme.setToolTip(f"Motiv: {THEMES[T.name]['LABEL']} – přepnout na {THEMES[nxt]['LABEL']}")
        for b in getattr(self, "tool_btns", []):
            b.restyle()
        if getattr(self, "nav", None):
            self.nav.restyle()
        if getattr(self, "_search_act", None):
            self._search_act.setIcon(icon("search", T.MUTED, 18))
        if getattr(self, "btn_scan", None):
            self.btn_scan.setIcon(icon("refresh", T.ON_ACCENT, 16))
        from .common import ViewSwitcher
        for w in self.findChildren(ViewSwitcher):
            w.sync()

    def toggle_theme(self):
        from PyQt6.QtWidgets import QApplication
        from .common import T, THEME_ORDER
        mode = THEME_ORDER[(THEME_ORDER.index(T.name) + 1) % len(THEME_ORDER)] if T.name in THEME_ORDER else "dark"
        self.settings["theme"] = mode
        self.settings.save()
        apply_theme(QApplication.instance(), mode, self.settings.get("accent", ""))
        self._theme_label()

    # ---------------------------------------------------------- nastavení
    def add_source(self):
        from .netwizard import NetworkWizard
        d = NetworkWizard(self.settings, self)
        if d.exec() and d.result_sources:
            for src in d.result_sources:
                self.settings.upsert_source(src)
            self.scan()
            QTimer.singleShot(500, self.ask_sync_location)

    def add_source_manual(self):
        d = SourceDialog(parent=self)
        if d.exec():
            self.settings.upsert_source(d.result_src)
            self.scan()

    def open_settings(self, tab=0):
        d = SettingsDialog(self.settings, self.db, self, tab)
        d.rescan.connect(lambda force: self._run_worker("full", force))
        d.checkUpdates.connect(lambda: self.check_updates(quiet=False))
        if d.exec():
            if getattr(d, "lang_changed", False):
                self.db.x("DELETE FROM meta")
                self._run_worker("full", True)
            elif d.changed_sources or getattr(d, "key_changed", False):
                if getattr(d, "key_changed", False):
                    self.db.x("UPDATE media SET match_state='new' WHERE match_state='failed'")
                self._run_worker("full", False)
        self._theme_label()
        self._apply_autoscan()
        self.apply_remote()
        self.refresh_all()

    def closeEvent(self, e):
        if self.remote_on() and not getattr(self, "_quitting", False) and self._make_tray():
            # vyřizuje požadavky z mobilu → zavření okna aplikaci jen schová
            try:
                self.player.close_player() if hasattr(self.player, "close_player") else self.player.stop()
            except Exception:
                pass
            self.hide()
            e.ignore()
            if not self.settings.get("tray_hint"):
                self.settings["tray_hint"] = True
                self.notify("Kinosál běží dál", "Vyřizuje požadavky z mobilu. Ukončíte ho pravým tlačítkem na ikoně.")
            self.settings.save()
            return
        if getattr(self, "_remote", None) is not None:
            self._remote.shutdown()
        self.settings["window_geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        self.settings.save()
        self.player.shutdown()
        if self.worker and self.worker.isRunning():
            self.worker.cancel()
            self.worker.wait(3000)
        self.streamer.stop()
        from .common import ImageCache
        ImageCache.get().shutdown()
        super().closeEvent(e)
        from PyQt6.QtWidgets import QApplication
        QApplication.quit()


__all__ = ["MainWindow", "QAction"]
