"""Stránky aplikace: Domů, knihovna (filmy/seriály), detail filmu, detail seriálu."""
import posixpath

from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import (QComboBox, QFrame, QHBoxLayout, QLabel, QListView, QPushButton,
                             QScrollArea, QSizePolicy, QStyle, QStyledItemDelegate, QTabBar,
                             QVBoxLayout, QWidget)

from ..config import fmt_runtime, fmt_time, human_size
from .common import (ACCENT, T, ImageCache, PosterGrid, PosterModel, ViewSwitcher, cover, view_bus,
                     placeholder, rounded)
from .library import (continue_item, episode_code, episode_meta, ep_file_title, file_title, movie_info,
                      movie_item, next_up, show_info, show_item)


def label(text="", size=None, bold=False, color=None, wrap=False):
    lb = QLabel(text)
    f = lb.font()
    if size:
        f.setPointSizeF(size)
    f.setBold(bold)
    lb.setFont(f)
    if color:
        lb.setProperty("role", color)      # "muted" / "soft" – barvu určuje téma
    lb.setWordWrap(wrap)
    lb.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse) if wrap else None
    return lb


class Page(QWidget):
    openItem = pyqtSignal(dict)       # otevřít detail
    playItem = pyqtSignal(dict)       # přehrát rovnou
    contextItem = pyqtSignal(dict, object)

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.setObjectName("page")
        self.db = db

    def refresh(self):
        pass


# ======================================================================= DOMŮ
class Shelf(QWidget):
    def __init__(self, title, width=150, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 8)
        v.setSpacing(4)
        h = QHBoxLayout()
        h.setContentsMargins(24, 0, 24, 0)
        self.title = label(title, 15, True)
        h.addWidget(self.title)
        h.addStretch()
        self.btn_l = QPushButton("‹")
        self.btn_r = QPushButton("›")
        for b in (self.btn_l, self.btn_r):
            b.setObjectName("flat")
            b.setFixedWidth(36)
            f = b.font()
            f.setPointSize(16)
            b.setFont(f)
            h.addWidget(b)
        v.addLayout(h)
        self.grid = PosterGrid(width, horizontal=True)
        self.grid.setContentsMargins(14, 0, 14, 0)
        v.addWidget(self.grid)
        # v režimu seznamu: prvních pár položek pod sebou, zbytek po „Zobrazit vše“
        self.btn_all = QPushButton("")
        self.btn_all.setObjectName("flat")
        self.btn_all.clicked.connect(self._toggle_all)
        ah = QHBoxLayout()
        ah.setContentsMargins(18, 0, 0, 0)
        ah.addWidget(self.btn_all)
        ah.addStretch()
        v.addLayout(ah)
        self.btn_all.hide()
        self._all = False
        self._items = []
        sb = self.grid.horizontalScrollBar()
        self.btn_l.clicked.connect(lambda: sb.setValue(sb.value() - self.grid.width() + 100))
        self.btn_r.clicked.connect(lambda: sb.setValue(sb.value() + self.grid.width() - 100))
        view_bus().changed.connect(lambda _m: self._apply_view())

    def _toggle_all(self):
        self._all = not self._all
        self._apply_view()

    def _apply_view(self):
        mode = view_bus().mode
        rows = mode in ("list", "compact")
        limit = 5 if mode == "list" else 8
        items = self._items if (not rows or self._all) else self._items[:limit]
        self.grid.set_items(items)
        self.grid.set_view(mode, shelf_rows=len(items) if rows else None)
        for b in (self.btn_l, self.btn_r):
            b.setVisible(not rows)
        more = rows and len(self._items) > limit
        self.btn_all.setVisible(more)
        self.btn_all.setText("Méně" if self._all else f"Zobrazit vše ({len(self._items)})")

    def set_items(self, items):
        self._items = list(items)
        self._apply_view()
        self.setVisible(bool(items))


class HomePage(Page):
    addSource = pyqtSignal()
    restoreRequested = pyqtSignal()
    openSettings = pyqtSignal()

    def __init__(self, db, settings, parent=None):
        super().__init__(db, parent)
        self.settings = settings
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(sc)
        body = QWidget()
        body.setObjectName("page")
        sc.setWidget(body)
        self.v = QVBoxLayout(body)
        self.v.setContentsMargins(0, 20, 0, 20)
        self.v.setSpacing(18)

        # uvítání (prázdná knihovna)
        self.welcome = QWidget()
        wl = QVBoxLayout(self.welcome)
        wl.setContentsMargins(60, 60, 60, 60)
        wl.addWidget(label("Vítejte v Kinosálu", 26, True))
        self.welcome_text = label("", 11.5, color="muted", wrap=True)
        self.welcome_text.setTextFormat(Qt.TextFormat.RichText)
        self.welcome_text.setOpenExternalLinks(True)
        wl.addWidget(self.welcome_text)
        hb = QHBoxLayout()
        b1 = QPushButton("🔍  Najít server v síti")
        b1.setObjectName("primary")
        b1.clicked.connect(self.addSource.emit)
        b2 = QPushButton("Nastavení")
        b2.clicked.connect(self.openSettings.emit)
        b3 = QPushButton("⟲  Obnovit z databáze na NASu")
        b3.setToolTip("Máte Kinosál na jiném zařízení? Vyberte stejnou složku s databází a převezme se\n"
                      "nastavení, zdroje, rozpoznané filmy, metadata, obrázky i rozkoukané.")
        b3.clicked.connect(self.restoreRequested.emit)
        hb.addWidget(b1)
        hb.addWidget(b3)
        hb.addWidget(b2)
        hb.addStretch()
        wl.addLayout(hb)
        wl.addStretch()
        self.v.addWidget(self.welcome)

        # záhlaví s tlačítkem úprav (řady se skládají podle nastavení – Upravit Domů)
        head = QHBoxLayout()
        head.setContentsMargins(24, 0, 24, 0)
        head.addStretch()
        self.b_edit = QPushButton("✎  Upravit Domů")
        self.b_edit.setObjectName("flat")
        self.b_edit.setToolTip("Pořadí řad, skrytí, vlastní řady podle žánru")
        self.b_edit.clicked.connect(self.edit_layout)
        head.addWidget(self.b_edit)
        head.addSpacing(6)
        head.addWidget(ViewSwitcher())
        self.head = QWidget()
        self.head.setLayout(head)
        self.v.addWidget(self.head)
        self.shelves = {}          # id řady → Shelf
        self.shelf_box = QVBoxLayout()
        self.shelf_box.setSpacing(18)
        self.v.addLayout(self.shelf_box)
        self.v.addStretch()

    def _shelf(self, sid, title, play=False):
        sh = self.shelves.get(sid)
        if sh is None:
            sh = Shelf(title)
            sh.grid.contextItem.connect(self.contextItem)
            sh.grid.activatedItem.connect(self.playItem if play else self.openItem)
            sh.title.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
            sh.title.customContextMenuRequested.connect(lambda _p, k=sid: self._shelf_menu(k))
            sh.title.setToolTip("Pravým tlačítkem: skrýt nebo posunout řadu")
            self.shelves[sid] = sh
        sh.title.setText(title)
        return sh

    def _shelf_menu(self, sid):
        from PyQt6.QtGui import QCursor
        from PyQt6.QtWidgets import QMenu
        from .homelayout import layout
        lay = layout(self.settings)
        ids = [x["id"] for x in lay]
        sid = sid.split("#")[0]           # řady „nejčastější žánry“ patří k jedné položce
        if sid not in ids:
            return
        m = QMenu(self)
        a_up = m.addAction("▲  Posunout nahoru")
        a_dn = m.addAction("▼  Posunout dolů")
        a_hide = m.addAction("✕  Skrýt řadu")
        m.addSeparator()
        a_edit = m.addAction("✎  Upravit Domů…")
        a = m.exec(QCursor.pos())
        i = ids.index(sid)
        if a is a_hide:
            lay[i]["on"] = False
        elif a in (a_up, a_dn):
            # posunout mezi viditelnými řadami
            vis = [k for k, x in enumerate(lay) if x["on"]]
            pos = vis.index(i) if i in vis else -1
            tgt = pos + (-1 if a is a_up else 1)
            if pos < 0 or not (0 <= tgt < len(vis)):
                return
            j = vis[tgt]
            lay[i], lay[j] = lay[j], lay[i]
        elif a is a_edit:
            self.edit_layout()
            return
        else:
            return
        self.settings["home_layout"] = lay
        self.settings.save()
        self.refresh()

    def edit_layout(self):
        from .homelayout import HomeLayoutDialog
        genres = sorted({g for it in self._all_items() for g in it.get("genres", [])})
        if HomeLayoutDialog(self.settings, genres, self).exec():
            self.refresh()

    def _all_items(self):
        from .library import movie_recognized, show_recognized
        db = self.db
        return ([movie_item(db, r) for r in db.movies() if movie_recognized(db, r)] +
                [show_item(db, s) for s in db.shows() if show_recognized(db, s)])

    def refresh(self):
        import random
        from .homelayout import layout
        from .library import movie_recognized, show_recognized
        db = self.db
        mrows = [r for r in db.movies() if movie_recognized(db, r)]
        srows = [s for s in db.shows() if show_recognized(db, s)]
        movies, shows = mrows, srows
        mitems = [movie_item(db, r) for r in mrows]
        sitems = [show_item(db, s) for s in srows]
        sections = []          # (id, název, položky, přehrát hned)

        def genre_pick(its):
            return sorted(its, key=lambda x: (bool(x.get("watched")), -(x.get("vote") or 0)))[:30]

        for x in layout(self.settings):
            if not x.get("on"):
                continue
            sid = x["id"]
            if sid == "continue":
                cont = [continue_item(db, r) for r in db.continue_watching()]
                sections.append((sid, "Pokračovat ve sledování", cont, True))
            elif sid == "next":
                busy = {r["show_id"] for r in db.continue_watching() if r["show_id"]}
                sections.append((sid, "Další díly", [n for n in next_up(db) if n.get("show_id") not in busy], True))
            elif sid == "new_movies":
                sections.append((sid, "Nově přidané filmy",
                                 sorted(mitems, key=lambda it: it.get("added") or 0, reverse=True)[:30], False))
            elif sid == "new_shows":
                sections.append((sid, "Nově přidané seriály",
                                 [show_item(db, s) for s in sorted(srows, key=lambda r: r["last_added"] or 0, reverse=True)[:30]], False))
            elif sid == "collections":
                colls = {}
                for it in mitems:
                    if it.get("collection_id"):
                        colls.setdefault(it["collection_id"], []).append(it)
                citems = []
                for cid, its in colls.items():
                    if len(its) < 2:
                        continue
                    first = its[0]
                    left = sum(1 for z in its if not z.get("watched"))
                    citems.append({"type": "collection", "collection_id": cid, "title": first["collection_name"] or "Kolekce",
                                   "subtitle": f"{len(its)} filmů", "image": first.get("collection_poster") or first.get("image"),
                                   "badge": str(left) if 0 < left < len(its) else "", "watched": left == 0,
                                   "added": max(z.get("added") or 0 for z in its)})
                citems.sort(key=lambda z: z["added"], reverse=True)
                sections.append((sid, "Kolekce", citems, False))
            elif sid == "top_genres":
                counts = {}
                for it in mitems + sitems:
                    for g in it.get("genres", []):
                        counts.setdefault(g, []).append(it)
                for k, (g, its) in enumerate(sorted(counts.items(), key=lambda kv: -len(kv[1]))[:4]):
                    if len(its) >= 3:
                        sections.append((f"top_genres#{k}", g, genre_pick(its), False))
            elif sid.startswith("genre:"):
                g = sid[6:]
                sections.append((sid, g, genre_pick([it for it in mitems + sitems if g in it.get("genres", [])]), False))
            elif sid == "recent_watched":
                its = [it for it in mitems + sitems if it.get("last_watched")]
                sections.append((sid, "Naposledy sledované",
                                 sorted(its, key=lambda it: it["last_watched"], reverse=True)[:30], False))
            elif sid == "top_rated":
                sections.append((sid, "Nejlépe hodnocené filmy",
                                 sorted(mitems, key=lambda it: -(it.get("vote") or 0))[:30], False))
            elif sid == "top_rated_shows":
                sections.append((sid, "Nejlépe hodnocené seriály",
                                 sorted(sitems, key=lambda it: -(it.get("vote") or 0))[:30], False))
            elif sid == "unwatched":
                its = [it for it in mitems if not it.get("watched") and not it.get("progress")]
                sections.append((sid, "Nezhlédnuté filmy",
                                 sorted(its, key=lambda it: it.get("added") or 0, reverse=True)[:30], False))
            elif sid == "random":
                pool = [it for it in mitems + sitems if not it.get("watched")] or mitems + sitems
                sections.append((sid, "Náhodný výběr", random.sample(pool, min(20, len(pool))), False))
            elif sid == "unmatched":
                its = []
                for r in db.others():
                    it = movie_item(db, r)
                    it["subtitle"] = posixpath.basename(r["rel_path"])
                    its.append(it)
                sections.append((sid, "Nerozpoznané", its[:30], False))

        # přeskládat řady podle pořadí (skryté a prázdné pryč)
        while self.shelf_box.count():
            w = self.shelf_box.takeAt(0).widget()
            if w:
                w.hide()
        for sid, title, items, play in sections:
            if not items:
                continue
            sh = self._shelf(sid, title, play)
            sh.set_items(items)
            self.shelf_box.addWidget(sh)
            sh.show()
        self.head.setVisible(bool(movies or shows))
        empty = not (movies or shows)
        self.welcome.setVisible(empty)
        if empty:
            steps = []
            if not self.settings.sources():
                steps.append("Přidejte sdílenou složku na Samba serveru (NAS, Windows sdílení…).")
            if not self.settings["tmdb_key"]:
                steps.append("Pro plakáty, popisy a herce vložte bezplatný klíč z "
                             f"<a style='color:{T.ACCENT}' href='https://www.themoviedb.org/settings/api'>"
                             "themoviedb.org</a> (Nastavení → Metadata).")
            if not steps:
                steps.append("Knihovna je zatím prázdná – spusťte <b>Aktualizovat knihovnu</b> (F5).")
            self.welcome_text.setText("<br><br>".join(f"{i}. {s}" for i, s in enumerate(steps, 1)))


# ======================================================================= ŘAZENÍ
SORTS = [
    ("Naposledy přidané", "added", True),
    ("Název A–Z", "title", False),
    ("Název Z–A", "title", True),
    ("Rok – nejnovější", "year", True),
    ("Rok – nejstarší", "year", False),
    ("Hodnocení", "vote", True),
    ("Délka", "runtime", True),
    ("Naposledy sledované", "last_watched", True),
]
_collator = None


def sort_items(items, key, reverse):
    global _collator
    if key == "title":
        if _collator is None:
            from PyQt6.QtCore import QCollator, QLocale
            _collator = QCollator(QLocale(QLocale.Language.Czech, QLocale.Country.CzechRepublic))
            _collator.setNumericMode(True)
            _collator.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        return sorted(items, key=lambda it: _collator.sortKey(it.get("title") or ""), reverse=reverse)
    if key == "year":   # bez roku vždy na konec
        has = [it for it in items if it.get("year")]
        return sorted(has, key=lambda it: it["year"], reverse=reverse) + [it for it in items if not it.get("year")]
    return sorted(items, key=lambda it: it.get(key) or 0, reverse=reverse)


# ======================================================================= KNIHOVNA
class LibraryPage(Page):
    SORTS = SORTS
    suggestRequested = pyqtSignal()

    def __init__(self, db, kind, title, parent=None, settings=None):
        super().__init__(db, parent)
        self.settings = settings
        self.kind = kind            # movies | shows | search | unmatched
        self.query = ""
        v = QVBoxLayout(self)
        v.setContentsMargins(14, 16, 14, 0)
        top = QHBoxLayout()
        top.setContentsMargins(10, 0, 10, 0)
        self.title = label(title, 20, True)
        top.addWidget(self.title)
        self.count = label("", 10, color="muted")
        top.addWidget(self.count)
        top.addStretch()
        self.genre = QComboBox()
        self.genre.setMinimumWidth(150)
        self.filter = QComboBox()
        self.filter.addItems(["Vše", "Nezhlédnuté", "Rozkoukané", "Zhlédnuté"])
        self.sort = QComboBox()
        self.sort.addItems([s[0] for s in self.SORTS])
        if settings is not None:
            self.sort.setCurrentIndex(min(len(self.SORTS) - 1, int(settings.get(f"sort_{kind}", 0) or 0)))
            self.filter.setCurrentIndex(int(settings.get(f"filter_{kind}", 0) or 0))
        for w in (self.genre, self.filter, self.sort):
            top.addWidget(w)
            w.currentIndexChanged.connect(self.apply)
        top.addSpacing(8)
        top.addWidget(ViewSwitcher())
        v.addLayout(top)
        self.grid = PosterGrid(165)
        self.grid.set_view(view_bus().mode)
        view_bus().changed.connect(self.grid.set_view)
        self.grid.activatedItem.connect(self.openItem)
        self.grid.contextItem.connect(self.contextItem)
        v.addWidget(self.grid)
        self.empty = label("", 12, color="muted")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.empty)
        self.all = []
        self.collection = None
        self.base_title = title
        self.b_clear = QPushButton("✕  Zrušit kolekci")
        self.b_clear.clicked.connect(lambda: self.set_collection(None))
        self.b_clear.hide()
        top.insertWidget(2, self.b_clear)
        if kind in ("search", "unmatched"):
            self.genre.hide()
        if kind == "unmatched":
            self.filter.hide()
            self.sort.hide()
            self.b_sugg = QPushButton("✨  Návrhy shod")
            self.b_sugg.setObjectName("primary")
            self.b_sugg.setToolTip("Nejpravděpodobnější tituly pro nerozpoznané soubory – potvrdíte jedním klikem")
            self.b_sugg.clicked.connect(self.suggestRequested.emit)
            top.insertWidget(3, self.b_sugg)

    def set_genre(self, genre):
        i = self.genre.findText(genre)
        if i >= 0:
            self.genre.setCurrentIndex(i)

    def set_collection(self, cid, name=None):
        """Jen filmy jedné kolekce (Matrix 1–3, Rocky…), seřazené podle roku."""
        self.collection = cid
        self.title.setText(f"Kolekce: {name}" if cid else self.base_title)
        self.b_clear.setVisible(bool(cid))
        self.apply()

    def set_query(self, q):
        self.query = q.strip().lower()
        if self.kind == "search":
            self.title.setText(f"Hledání: {q}")
        self.apply()

    def refresh(self):
        db = self.db
        from .library import movie_recognized, show_recognized
        if self.kind == "movies":       # nerozpoznané soubory jen v sekci Nerozpoznané
            self.all = [movie_item(db, r) for r in db.movies() if movie_recognized(db, r)]
        elif self.kind == "shows":
            self.all = [show_item(db, s) for s in db.shows() if show_recognized(db, s)]
        elif self.kind == "search":
            self.all = [movie_item(db, r) for r in db.movies()] + [show_item(db, s) for s in db.shows()]
        else:   # nerozpoznané
            items = []
            from .suggest import suggestions_for
            for r in db.others():
                it = movie_item(db, r)
                it["subtitle"] = posixpath.basename(r["rel_path"])
                sg = suggestions_for(db, r["id"])
                if sg:
                    it["subtitle"] = f"Možná: {sg[0]['title']}" + (f" ({sg[0]['year']})" if sg[0].get("year") else "") + f" · {it['subtitle']}"
                items.append(it)
            for s in db.unmatched_shows():
                cnt = db.one("SELECT COUNT(*) c FROM media WHERE show_id=?", (s["id"],))["c"]
                items.append({"type": "show", "show_id": s["id"], "tmdb_id": None, "title": s["title"],
                              "subtitle": f"seriál · {cnt} souborů", "image": None})
            self.all = items
        genres = sorted({g for it in self.all for g in it.get("genres", [])})
        cur = self.genre.currentText()
        self.genre.blockSignals(True)
        self.genre.clear()
        self.genre.addItem("Všechny žánry")
        self.genre.addItems(genres)
        i = self.genre.findText(cur)
        self.genre.setCurrentIndex(max(0, i))
        self.genre.blockSignals(False)
        self.apply()

    def apply(self):
        items = self.all
        if self.query:
            q = self.query
            items = [it for it in items if q in (it.get("title") or "").lower() or q in it.get("original", "").lower()]
        if self.collection:
            items = sorted([it for it in items if it.get("collection_id") == self.collection],
                           key=lambda x: x.get("year") or 0)
        g = self.genre.currentText()
        if self.genre.currentIndex() > 0:
            items = [it for it in items if g in it.get("genres", [])]
        f = self.filter.currentIndex()
        if f == 1:
            items = [it for it in items if not it.get("watched")]
        elif f == 2:
            items = [it for it in items if it.get("in_progress")]
        elif f == 3:
            items = [it for it in items if it.get("watched")]
        _, key, rev = self.SORTS[self.sort.currentIndex()]
        if not self.collection:
            items = sort_items(items, key, rev)
        if self.settings is not None and self.kind in ("movies", "shows"):
            if (self.settings.get(f"sort_{self.kind}"), self.settings.get(f"filter_{self.kind}")) != \
                    (self.sort.currentIndex(), f):
                self.settings[f"sort_{self.kind}"] = self.sort.currentIndex()
                self.settings[f"filter_{self.kind}"] = f
                self.settings.save()
        self.grid.set_items(items)
        self.count.setText(f"  {len(items)}")
        self.empty.setVisible(not items)
        self.grid.setVisible(bool(items))
        self.empty.setText("Nic nenalezeno." if self.all else "Zatím tu nic není.")


# ======================================================================= DETAIL – hlavička
class Backdrop(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.path = None
        self._pm = None
        self._scaled = None
        ImageCache.get().ready.connect(self._ready)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)

    def set_image(self, path):
        self.path = path
        self._pm = ImageCache.get().pixmap(path, "w1280") if path else None
        self._scaled = None
        self.update()

    def _ready(self, key):
        if self.path and key == "w1280" + self.path:
            self._pm = ImageCache.get().pixmap(self.path, "w1280")
            self._scaled = None
            self.update()

    def resizeEvent(self, e):
        self._scaled = None
        super().resizeEvent(e)

    def paintEvent(self, e):
        p = QPainter(self)
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(T.BG))
        if self._pm is not None:
            if self._scaled is None or self._scaled.size() != QSize(w, h):
                self._scaled = cover(self._pm, w, h)
            p.setOpacity(T.BACKDROP_OPACITY)
            p.drawPixmap(0, 0, self._scaled)
            p.setOpacity(1)
        def bg(a):
            c = QColor(T.BG)
            c.setAlpha(a)
            return c
        g = QLinearGradient(0, 0, w, 0)
        g.setColorAt(0, bg(250))
        g.setColorAt(0.55, bg(170))
        g.setColorAt(1, bg(40))
        p.fillRect(self.rect(), g)
        g2 = QLinearGradient(0, h - 140, 0, h)
        g2.setColorAt(0, bg(0))
        g2.setColorAt(1, bg(255))
        p.fillRect(0, h - 140, w, 140, g2)


class PosterLabel(QLabel):
    def __init__(self, w=230, parent=None):
        super().__init__(parent)
        self.w, self.h = w, int(w * 1.5)
        self.setFixedSize(self.w, self.h)
        self.path = None
        self.title = ""
        ImageCache.get().ready.connect(self._ready)

    def set_image(self, path, title):
        self.path, self.title = path, title
        self._apply()

    def _apply(self):
        pm = ImageCache.get().pixmap(self.path, "w500") if self.path else None
        self.setPixmap(rounded(cover(pm, self.w, self.h), 12) if pm else placeholder(self.w, self.h, self.title, 12))

    def _ready(self, key):
        if self.path and key == "w500" + self.path:
            self._apply()


class CastDelegate(QStyledItemDelegate):
    W = 110

    def sizeHint(self, o, i):
        return QSize(self.W + 16, self.W + 60)

    def paint(self, p, option, index):
        it = index.data(PosterModel.ItemRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        x, y = r.x() + 8, r.y() + 4
        pm = ImageCache.get().pixmap(it.get("image"), "w185") if it.get("image") else None
        from PyQt6.QtGui import QPainterPath
        path = QPainterPath()
        path.addEllipse(QRectF(x, y, self.W, self.W))
        p.setClipPath(path)
        if pm:
            p.drawPixmap(x, y, cover(pm, self.W, self.W))
        else:
            p.fillPath(path, QColor(T.CARD))
            p.setPen(QColor(T.MUTED))
            f = QFont(p.font())
            f.setPointSize(28)
            p.setFont(f)
            initials = "".join(w[:1] for w in (it.get("title") or "?").split()[:2])
            p.drawText(QRectF(x, y, self.W, self.W), Qt.AlignmentFlag.AlignCenter, initials)
        p.setClipping(False)
        f = QFont(p.font())
        f.setPointSizeF(9)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(T.TEXT))
        fm = p.fontMetrics()
        p.drawText(QRectF(r.x(), y + self.W + 6, r.width(), 18), Qt.AlignmentFlag.AlignHCenter,
                   fm.elidedText(it.get("title", ""), Qt.TextElideMode.ElideRight, r.width() - 4))
        f.setBold(False)
        p.setFont(f)
        p.setPen(QColor(T.MUTED))
        p.drawText(QRectF(r.x(), y + self.W + 24, r.width(), 18), Qt.AlignmentFlag.AlignHCenter,
                   fm.elidedText(it.get("subtitle", ""), Qt.TextElideMode.ElideRight, r.width() - 4))
        p.restore()


class FlowGrid(PosterGrid):
    """Mřížka plakátů uvnitř posuvné stránky – výška podle počtu řádků, bez vlastního posuvníku."""

    def __init__(self, width=150, parent=None):
        super().__init__(width, parent=parent)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

    def _fit(self):
        sh = self.delegate.sizeHint(None, None)
        per_row = max(1, self.viewport().width() // sh.width())
        rows = -(-len(self.model_.items) // per_row) if self.model_.items else 0
        self.setFixedHeight(rows * sh.height() + 8)

    def set_items(self, items):
        self.model_.set_items(items)
        self._fit()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._fit()

    def wheelEvent(self, e):
        e.ignore()


class CastRow(PosterGrid):
    def __init__(self, parent=None):
        super().__init__(110, horizontal=True, parent=parent)
        self.delegate = CastDelegate(self)
        self.setItemDelegate(self.delegate)
        self.setFixedHeight(190)
        ImageCache.get().ready.connect(lambda _k: self.viewport().update())


class DetailBase(Page):
    """Společná kostra detailu: pozadí, plakát, texty, tlačítka, herci."""
    fixMatch = pyqtSignal(dict)
    editMeta = pyqtSignal(dict)
    refreshMeta = pyqtSignal(dict)
    changed = pyqtSignal()

    def __init__(self, db, parent=None):
        super().__init__(db, parent)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("page")
        self.scroll.setWidget(body)
        self.body = QVBoxLayout(body)
        self.body.setContentsMargins(0, 0, 0, 30)
        self.body.setSpacing(10)

        self.hero = Backdrop()
        hl = QHBoxLayout(self.hero)
        hl.setContentsMargins(40, 40, 40, 40)
        hl.setSpacing(36)
        self.poster = PosterLabel(240)
        hl.addWidget(self.poster, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        info.setSpacing(8)
        self.lb_title = label("", 28, True, wrap=True)
        self.lb_original = label("", 11, color="muted")
        self.lb_meta = label("", 11, color="soft", wrap=True)
        self.lb_tagline = label("", 11.5, color="muted", wrap=True)
        f = self.lb_tagline.font()
        f.setItalic(True)
        self.lb_tagline.setFont(f)
        self.lb_overview = label("", 11.5, wrap=True)
        self.lb_overview.setMaximumWidth(820)
        self.lb_people = label("", 10.5, color="muted", wrap=True)
        for lb in (self.lb_meta, self.lb_people):
            lb.setTextFormat(Qt.TextFormat.RichText)
            lb.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
            lb.setOpenExternalLinks(False)
            lb.linkActivated.connect(self._on_link)
        self.buttons = QHBoxLayout()
        self.buttons.setSpacing(10)
        for w in (self.lb_title, self.lb_original, self.lb_meta, self.lb_tagline):
            info.addWidget(w)
        info.addSpacing(6)
        info.addLayout(self.buttons)
        info.addSpacing(6)
        info.addWidget(self.lb_overview)
        info.addWidget(self.lb_people)
        info.addStretch()
        hl.addLayout(info, 1)
        self.body.addWidget(self.hero)

        self.extra = QVBoxLayout()
        self.extra.setContentsMargins(40, 0, 40, 0)
        self.body.addLayout(self.extra)

        self.cast_title = label("Herci", 15, True)
        self.cast_title.setContentsMargins(40, 10, 0, 0)
        self.body.addWidget(self.cast_title)
        self.cast = CastRow()
        self.cast.setContentsMargins(30, 0, 30, 0)
        self.cast.setCursor(Qt.CursorShape.PointingHandCursor)
        self.cast.setToolTip("Klikněte na herce – zobrazí všechny jeho filmy a seriály")
        self.cast.activatedItem.connect(self.openItem)
        self.body.addWidget(self.cast)
        self.lb_files = label("", 9.5, color="muted", wrap=True)
        self.lb_files.setContentsMargins(40, 10, 40, 0)
        self.body.addWidget(self.lb_files)
        self.body.addStretch()

    @staticmethod
    def _link(href, text):
        from html import escape
        from urllib.parse import quote
        return f"<a href='{quote(href, safe=':')}' style='color:{T.SOFT}; text-decoration:none'>{escape(text)}</a>"

    def people_links(self, meta):
        people = meta.get("directors_people") or [{"id": None, "name": n} for n in meta.get("directors", [])]
        return ", ".join(self._link(f"person:{p.get('id') or ''}:{p.get('name')}", p.get("name") or "") for p in people)

    def _on_link(self, href):
        from urllib.parse import unquote
        href = unquote(href)
        if href.startswith("genre:"):
            self.openItem.emit({"type": "genre", "genre": href[6:], "kind": self.GENRE_KIND})
        elif href.startswith("person:"):
            _, pid, name = href.split(":", 2)
            self.openItem.emit({"type": "person", "person_id": int(pid) if pid.isdigit() else None, "name": name})

    GENRE_KIND = "movies"

    def btn(self, text, primary=False):
        b = QPushButton(text)
        if primary:
            b.setObjectName("primary")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        self.buttons.addWidget(b)
        return b

    def cloud_btn(self, media_id):
        """☁ Do cloudu – jen když je přihlášený pCloud nebo OneDrive."""
        st = getattr(self.window(), "settings", None)
        if st is not None and st.get("clouds"):
            b = self.btn("☁  Do cloudu")
            b.setToolTip("Připravit video v pCloudu / na OneDrivu, aby šlo přehrát i mimo domov")
            b.clicked.connect(lambda: self.playItem.emit({"media_id": media_id, "position": None, "cloud": True}))

    def clear_buttons(self):
        while self.buttons.count():
            it = self.buttons.takeAt(0)
            w = it.widget()
            if w is not None and w is getattr(self, "version", None):
                w.hide()                 # výběr verze souboru se znovu použije, nemazat
            elif w is not None:
                w.deleteLater()

    def fill_meta(self, meta, fallback_title, extra_meta=()):
        self.lb_title.setText(meta.get("title") or fallback_title)
        orig = meta.get("original_title")
        self.lb_original.setText(orig if orig and orig != meta.get("title") else "")
        self.lb_original.setVisible(bool(self.lb_original.text()))
        parts = [meta.get("year", "")]
        parts += list(extra_meta)
        if meta.get("certification"):
            parts.append(meta["certification"])
        if meta.get("vote"):
            parts.append(f"<span style='color:{T.ACCENT}'>★</span> {meta['vote']:.1f}")
        if meta.get("genres"):
            parts.append(", ".join(self._link(f"genre:{g}", g) for g in meta["genres"]))
        self.lb_meta.setText("  ·  ".join(p for p in parts if p))
        self.lb_tagline.setText(meta.get("tagline", ""))
        self.lb_tagline.setVisible(bool(meta.get("tagline")))
        self.lb_overview.setText(meta.get("overview") or ("Popis není k dispozici." if meta else
                                 "Bez metadat – použijte „Opravit shodu“ nebo nastavte TMDB klíč."))
        self.poster.set_image(meta.get("poster_path"), meta.get("title") or fallback_title)
        self.hero.set_image(meta.get("backdrop_path"))
        cast = [{"type": "person", "person_id": c.get("id"), "name": c.get("name"),
                 "title": c.get("name"), "subtitle": c.get("character") or "", "image": c.get("profile_path")}
                for c in meta.get("cast", [])]
        self.cast.set_items(cast)
        self.cast.setVisible(bool(cast))
        self.cast_title.setVisible(bool(cast))
        self.scroll.verticalScrollBar().setValue(0)


# ======================================================================= DETAIL FILMU
class MovieDetailPage(DetailBase):
    def __init__(self, db, parent=None):
        super().__init__(db, parent)
        self.item = None
        self.files = []
        self.version = QComboBox()
        self.version.setVisible(False)
        self.version.currentIndexChanged.connect(lambda _i: self._update_buttons())

    def show_item(self, item):
        self.item = item
        row = self.db.media(item["media_id"])
        if not row:
            return
        self.files = list(self.db.movie_files(row["tmdb_id"])) if row["tmdb_id"] else [row]
        meta = movie_info(self.db, row)
        extra = [fmt_runtime(meta.get("runtime"))]
        self.fill_meta(meta, file_title(row), extra)
        people = []
        if meta.get("directors"):
            people.append("Režie: " + self.people_links(meta))
        self.lb_people.setText("   ".join(people))
        self.version.blockSignals(True)
        self.version.clear()
        for f in self.files:
            self.version.addItem(f"{posixpath.basename(f['rel_path'])}  ({human_size(f['size'])})", f["id"])
        self.version.blockSignals(False)
        self.lb_files.setText("<br>".join(f"📁 {f['rel_path']} · {human_size(f['size'])}" for f in self.files))
        self._update_buttons()

    def current_media(self):
        mid = self.version.currentData() if self.files and len(self.files) > 1 else (self.files[0]["id"] if self.files else None)
        return self.db.media(mid) if mid else None

    def _update_buttons(self):
        self.clear_buttons()
        self.version = QComboBox() if self.version is None else self.version
        m = self.current_media()
        if not m:
            return
        prog = self.db.progress(m["id"])
        pos = prog["position"] if prog and not prog["watched"] else 0
        if pos and pos > 30:
            b = self.btn(f"▶  Pokračovat od {fmt_time(pos)}", True)
            b.clicked.connect(lambda: self.playItem.emit({"media_id": m["id"], "position": pos}))
            b2 = self.btn("↺  Od začátku")
            b2.clicked.connect(lambda: self.playItem.emit({"media_id": m["id"], "position": 0}))
        else:
            b = self.btn("▶  Přehrát", True)
            b.clicked.connect(lambda: self.playItem.emit({"media_id": m["id"], "position": 0}))
        self.cloud_btn(m["id"])
        watched = bool(prog and prog["watched"])
        bw = self.btn("✓  Zhlédnuto" if watched else "○  Označit jako zhlédnuté")
        bw.clicked.connect(lambda: self._toggle_watched(not watched))
        be = self.btn("✎  Upravit")
        be.setToolTip("Ručně upravit název, popis, žánry, plakát…")
        be.clicked.connect(lambda: self.editMeta.emit(self.item))
        bf = self.btn("Opravit shodu")
        bf.setToolTip("Vybrat jiný titul z TMDB")
        bf.clicked.connect(lambda: self.fixMatch.emit(self.item))
        br = self.btn("⟳")
        br.setToolTip("Znovu stáhnout metadata")
        br.clicked.connect(lambda: self.refreshMeta.emit(self.item))
        if len(self.files) > 1:
            self.buttons.addWidget(self.version)
            self.version.setVisible(True)
        self.buttons.addStretch()

    def _toggle_watched(self, w):
        self.db.set_watched([f["id"] for f in self.files], w)
        self._update_buttons()
        self.changed.emit()

    def refresh(self):
        if self.item:
            self.show_item(self.item)


# ======================================================================= DETAIL SERIÁLU
class EpisodeDelegate(QStyledItemDelegate):
    TW, TH = 240, 135

    def __init__(self, parent=None):
        super().__init__(parent)
        from .common import _LRU
        self._cache = _LRU(200)

    def sizeHint(self, o, i):
        return QSize(600, self.TH + 20)

    def paint(self, p, option, index):
        it = index.data(PosterModel.ItemRole)
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        if option.state & (QStyle.StateFlag.State_MouseOver | QStyle.StateFlag.State_Selected):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(*T.HOVER))
            p.drawRoundedRect(QRectF(r.adjusted(0, 2, 0, -2)), 10, 10)
        x, y = r.x() + 10, r.y() + 10
        ck = (it.get("image"), it.get("code"))
        thumb = self._cache.get(ck)
        if thumb is None:
            pm = ImageCache.get().pixmap(it.get("image"), "w300") if it.get("image") else None
            if pm:
                thumb = rounded(cover(pm, self.TW, self.TH), 8)
                self._cache[ck] = thumb
            else:
                thumb = placeholder(self.TW, self.TH, it.get("code") or "", 8)
        p.drawPixmap(x, y, thumb)
        prog = it.get("progress") or 0
        if 0 < prog < 1:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 160))
            p.drawRoundedRect(QRectF(x + 8, y + self.TH - 12, self.TW - 16, 5), 2.5, 2.5)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(x + 8, y + self.TH - 12, (self.TW - 16) * prog, 5), 2.5, 2.5)
        if it.get("watched"):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT))
            p.drawEllipse(QRectF(x + self.TW - 30, y + 8, 22, 22))
            p.setPen(QPen(QColor(T.ON_ACCENT), 2.4))
            from PyQt6.QtCore import QPointF
            cx, cy = x + self.TW - 19, y + 19
            p.drawPolyline([QPointF(cx - 5, cy), QPointF(cx - 1, cy + 4), QPointF(cx + 6, cy - 4)])
        tx = x + self.TW + 20
        tw = r.right() - tx - 10
        f = QFont(p.font())
        f.setPointSizeF(11.5)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(T.TEXT))
        p.drawText(QRectF(tx, y, tw, 24), Qt.AlignmentFlag.AlignLeft,
                   p.fontMetrics().elidedText(it.get("title", ""), Qt.TextElideMode.ElideRight, int(tw)))
        f.setBold(False)
        f.setPointSizeF(9.5)
        p.setFont(f)
        p.setPen(QColor(T.MUTED))
        p.drawText(QRectF(tx, y + 26, tw, 20), Qt.AlignmentFlag.AlignLeft, it.get("subtitle", ""))
        f.setPointSizeF(10)
        p.setFont(f)
        p.setPen(QColor(T.SOFT))
        p.drawText(QRectF(tx, y + 50, tw, self.TH - 50), Qt.AlignmentFlag.AlignLeft | Qt.TextFlag.TextWordWrap,
                   it.get("overview", ""))
        p.restore()


class EpisodeList(QListView):
    activatedItem = pyqtSignal(dict)
    contextItem = pyqtSignal(dict, object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.model_ = PosterModel(self)
        self.setModel(self.model_)
        self.setItemDelegate(EpisodeDelegate(self))
        self.setMouseTracking(True)
        self.setUniformItemSizes(True)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.activated.connect(self._emit_item)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._ctx)
        ImageCache.get().ready.connect(lambda _k: self.viewport().update())

    def _emit_item(self, ix):
        d = ix.data(PosterModel.ItemRole) if ix.isValid() else None
        if d:
            self.activatedItem.emit(d)

    def _ctx(self, pos):
        ix = self.indexAt(pos)
        if ix.isValid():
            self.contextItem.emit(ix.data(PosterModel.ItemRole), self.viewport().mapToGlobal(pos))

    def set_items(self, items):
        self.model_.set_items(items)
        self.setFixedHeight(max(10, len(items) * (EpisodeDelegate.TH + 20) + 6))

    def wheelEvent(self, e):
        e.ignore()   # roluje celá stránka


class ShowDetailPage(DetailBase):
    GENRE_KIND = "shows"

    def __init__(self, db, parent=None):
        super().__init__(db, parent)
        self.item = None
        self.seasons = []
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.setDrawBase(False)
        self.tabs.currentChanged.connect(self._fill_episodes)
        self.extra.addWidget(self.tabs)
        self.episodes = EpisodeList()
        self.episodes.activatedItem.connect(lambda it: self.playItem.emit(it))
        self.episodes.contextItem.connect(self.contextItem)
        self.extra.addWidget(self.episodes)
        # herci až pod epizodami
        self.body.removeWidget(self.cast_title)
        self.body.removeWidget(self.cast)
        self.body.insertWidget(self.body.count() - 2, self.cast_title)
        self.body.insertWidget(self.body.count() - 2, self.cast)

    def show_item(self, item, keep_tab=False):
        self.item = item
        show = self.db.show(item["show_id"])
        if not show:
            return
        self.showrow = show
        self.meta = show_info(self.db, show)
        self.eps = list(self.db.episodes(show["id"]))
        extra = []
        if self.meta.get("networks"):
            extra.append(", ".join(self.meta["networks"][:2]))
        self.fill_meta(self.meta, show["title"], extra)
        people = []
        if self.meta.get("directors"):
            people.append("Tvůrci: " + self.people_links(self.meta))
        self.lb_people.setText("   ".join(people))
        self.lb_files.setText("")

        seasons = sorted({e["season"] if e["season"] is not None else 0 for e in self.eps})
        cur = self.tabs.currentIndex()
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for s in seasons:
            n = sum(1 for e in self.eps if (e["season"] or 0) == s)
            self.tabs.addTab(f"{'Speciály' if s == 0 else f'{s}. řada'}  ({n})")
        self.seasons = seasons
        self.tabs.blockSignals(False)
        nxt = self._next_episode()
        if keep_tab and 0 <= cur < len(seasons):
            self.tabs.setCurrentIndex(cur)
        elif nxt is not None and (nxt["season"] or 0) in seasons:
            self.tabs.setCurrentIndex(seasons.index(nxt["season"] or 0))
        self._fill_episodes()
        self._buttons(nxt)
        if not keep_tab:
            self.scroll.verticalScrollBar().setValue(0)

    def _next_episode(self):
        for e in self.eps:
            if not e["watched"] and (e["position"] or 0) > 30:
                return e
        last = -1
        for i, e in enumerate(self.eps):
            if e["watched"]:
                last = i
        if last + 1 < len(self.eps):
            return self.eps[last + 1]
        return self.eps[0] if self.eps else None

    def _buttons(self, nxt):
        self.clear_buttons()
        if nxt is not None:
            pos = nxt["position"] if not nxt["watched"] else 0
            code = episode_code(nxt)
            if pos and pos > 30:
                b = self.btn(f"▶  Pokračovat {code} ({fmt_time(pos)})", True)
            else:
                b = self.btn(f"▶  Přehrát {code}".strip(), True)
            b.clicked.connect(lambda: self.playItem.emit({"media_id": nxt["id"], "position": pos or 0}))
            self.cloud_btn(nxt["id"])
        all_w = all(e["watched"] for e in self.eps) and self.eps
        bw = self.btn("✓  Vše zhlédnuto" if all_w else "○  Označit řadu jako zhlédnutou")
        bw.clicked.connect(self._mark_season)
        be = self.btn("✎  Upravit")
        be.setToolTip("Ručně upravit název, popis, žánry, plakát…")
        be.clicked.connect(lambda: self.editMeta.emit(self.item))
        bf = self.btn("Opravit shodu")
        bf.setToolTip("Vybrat jiný titul z TMDB")
        bf.clicked.connect(lambda: self.fixMatch.emit(self.item))
        br = self.btn("⟳")
        br.setToolTip("Znovu stáhnout metadata")
        br.clicked.connect(lambda: self.refreshMeta.emit(self.item))
        self.buttons.addStretch()

    def _mark_season(self):
        s = self.seasons[self.tabs.currentIndex()] if self.seasons else None
        ids = [e["id"] for e in self.eps if (e["season"] or 0) == s]
        all_w = all(e["watched"] for e in self.eps if e["id"] in ids)
        self.db.set_watched(ids, not all_w)
        self.show_item(self.item, keep_tab=True)
        self.changed.emit()

    def _fill_episodes(self):
        if not self.seasons:
            self.episodes.set_items([])
            return
        s = self.seasons[max(0, self.tabs.currentIndex())]
        items = []
        for e in self.eps:
            if (e["season"] or 0) != s:
                continue
            em = episode_meta(self.db, self.showrow, e)
            prog = 1.0 if e["watched"] else ((e["position"] or 0) / e["duration"] if e["duration"] else 0)
            num = e["episode"]
            title = em.get("name") or ep_file_title(e)
            sub = [episode_code(e)]
            if em.get("air_date"):
                sub.append(".".join(reversed(em["air_date"].split("-"))))
            if em.get("runtime"):
                sub.append(f"{em['runtime']} min")
            if e["duration"]:
                sub.append(fmt_time(e["duration"]))
            items.append({"type": "episode", "media_id": e["id"], "position": e["position"] if not e["watched"] else 0,
                          "title": f"{num}. {title}" if num is not None else title,
                          "subtitle": "  ·  ".join(x for x in sub if x),
                          "overview": em.get("overview") or e["rel_path"],
                          "image": em.get("still_path") or self.meta.get("backdrop_path"),
                          "progress": prog if prog < 1 else 0, "watched": bool(e["watched"]),
                          "code": episode_code(e) or file_title(e), "show_id": e["show_id"]})
        self.episodes.set_items(items)

    def refresh(self):
        if self.item:
            self.show_item(self.item, keep_tab=True)


# ======================================================================= OSOBA (herec / režisér)
class PersonPage(Page):
    SORTS = [("Rok – nejnovější", "year", True), ("Rok – nejstarší", "year", False),
             ("Název A–Z", "title", False), ("Hodnocení", "vote", True), ("Oblíbenost", "popularity", True)]

    def __init__(self, db, settings, parent=None):
        super().__init__(db, parent)
        self.settings = settings
        self.item = None
        self.person = None
        self.lib = []
        self.other = []
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(self.scroll)
        body = QWidget()
        body.setObjectName("page")
        self.scroll.setWidget(body)
        v = QVBoxLayout(body)
        v.setContentsMargins(40, 30, 30, 30)
        v.setSpacing(12)

        head = QHBoxLayout()
        head.setSpacing(30)
        self.photo = QLabel()
        self.photo.setFixedSize(180, 180)
        head.addWidget(self.photo, 0, Qt.AlignmentFlag.AlignTop)
        info = QVBoxLayout()
        self.lb_name = label("", 26, True, wrap=True)
        self.lb_facts = label("", 11, color="muted", wrap=True)
        self.lb_bio = label("", 11, wrap=True)
        self.lb_bio.setMaximumWidth(900)
        self.btn_more = QPushButton("Celý životopis")
        self.btn_more.setObjectName("flat")
        self.btn_more.clicked.connect(self._toggle_bio)
        info.addWidget(self.lb_name)
        info.addWidget(self.lb_facts)
        info.addWidget(self.lb_bio)
        info.addWidget(self.btn_more, 0, Qt.AlignmentFlag.AlignLeft)
        info.addStretch()
        head.addLayout(info, 1)
        v.addLayout(head)

        sh = QHBoxLayout()
        self.lb_lib = label("Ve vaší knihovně", 16, True)
        sh.addWidget(self.lb_lib)
        sh.addStretch()
        sh.addWidget(label("Řadit:", 10, color="muted"))
        self.sort = QComboBox()
        self.sort.addItems([x[0] for x in self.SORTS])
        self.sort.setCurrentIndex(int(settings.get("sort_person", 0) or 0))
        self.sort.currentIndexChanged.connect(self._apply)
        sh.addWidget(self.sort)
        v.addLayout(sh)
        self.grid_lib = FlowGrid(150)
        self.grid_lib.activatedItem.connect(self.openItem)
        self.grid_lib.contextItem.connect(self.contextItem)
        v.addWidget(self.grid_lib)
        self.lb_empty = label("V knihovně není nic s touto osobou.", 11, color="muted")
        v.addWidget(self.lb_empty)

        self.lb_other = label("Další tvorba (není v knihovně)", 16, True)
        v.addSpacing(10)
        v.addWidget(self.lb_other)
        self.lb_other_hint = label("Kliknutím otevřete titul na themoviedb.org", 9.5, color="muted")
        v.addWidget(self.lb_other_hint)
        self.grid_other = FlowGrid(120)
        self.grid_other.activatedItem.connect(self._open_web)
        v.addWidget(self.grid_other)
        self.lb_status = label("", 10, color="muted")
        v.addWidget(self.lb_status)
        v.addStretch()
        ImageCache.get().ready.connect(self._img_ready)
        self._bio_full = False

    # --- načtení
    def show_item(self, item):
        self.item = item
        self.person = None
        name = item.get("name") or ""
        self.lb_name.setText(name)
        self.lb_facts.setText("")
        self.lb_bio.setText("")
        self.btn_more.hide()
        self.grid_other.set_items([])
        self.lb_other.hide()
        self.lb_other_hint.hide()
        self._photo(item.get("image"))
        self.lib, self._lib_ids = [], set()
        self.refresh()
        self.scroll.verticalScrollBar().setValue(0)
        self._fetch()

    def refresh(self):
        if not self.item:
            return
        from .library import person_library
        pid = (self.person or {}).get("id") or self.item.get("person_id")
        self.lib, self._lib_ids = person_library(self.db, pid, self.item.get("name"))
        self._apply()

    def _fetch(self):
        if not self.settings["tmdb_key"]:
            self.lb_status.setText("Životopis a další tvorba se zobrazí po nastavení TMDB klíče.")
            return
        pid, name = self.item.get("person_id"), self.item.get("name")
        cached = self.db.meta(f"person:{pid}") if pid else None
        if cached and (cached.get("_fetched", 0) > __import__("time").time() - 14 * 86400):
            self._loaded(cached, "")
            return
        from ..tmdb import Tmdb
        from .dialogs import _Call
        tm = Tmdb(self.settings["tmdb_key"], self.settings["language"], self.settings["fallback_language"])

        def job():
            p = pid
            if not p:
                hit = tm.search_person(name)
                p = hit and hit.get("id")
            return tm.person(p) if p else None
        self.lb_status.setText("Načítám údaje z TMDB…")
        token = object()
        self._token = token
        self._call = _Call(job, self)
        self._call.result.connect(lambda res, err: self._loaded(res, err) if self._token is token else None)
        self._call.start()

    def _loaded(self, person, err):
        self.lb_status.setText(f"⚠ {err}" if err else "")
        if not person:
            return
        import time
        if "_fetched" not in person:
            person["_fetched"] = time.time()
            self.db.set_meta(f"person:{person['id']}", self.settings["language"], person)
        self.person = person
        self.lb_name.setText(person.get("name") or self.item.get("name"))
        facts = []
        dept = {"Acting": "Herectví", "Directing": "Režie", "Writing": "Scénář", "Production": "Produkce"}
        if person.get("known_for"):
            facts.append(dept.get(person["known_for"], person["known_for"]))
        def d(x):
            try:
                y, m, dd = x.split("-")
                return f"{int(dd)}. {int(m)}. {y}"
            except Exception:
                return x or ""
        if person.get("birthday"):
            born = f"nar. {d(person['birthday'])}"
            if person.get("place_of_birth"):
                born += f", {person['place_of_birth']}"
            facts.append(born)
        if person.get("deathday"):
            facts.append(f"† {d(person['deathday'])}")
        self.lb_facts.setText("  ·  ".join(facts))
        self._bio = person.get("biography") or ""
        self._bio_full = False
        self._show_bio()
        if person.get("profile_path"):
            self._photo(person["profile_path"])
        self.refresh()          # s id osoby je hledání v knihovně přesnější
        lib_keys = self._lib_ids
        seen, other = set(), []
        for c in person.get("credits", []):
            k = (c["media_type"], c["id"])
            if k in seen or k in lib_keys:
                continue
            if c.get("votes", 0) < 5 and not c.get("poster_path"):
                continue                       # talk show, nevydané apod.
            if any(w in (c.get("role") or "") for w in ("Self", "Himself", "Herself")):
                continue
            seen.add(k)
            year = int(c["year"]) if str(c.get("year", "")).isdigit() else 0
            sub = " · ".join(x for x in (str(year or ""), c.get("role") or "") if x)
            other.append({"type": "tmdb", "media_type": c["media_type"], "tmdb_id": c["id"],
                          "title": c.get("title") or "?", "subtitle": sub, "image": c.get("poster_path"),
                          "year": year, "vote": c.get("vote", 0), "popularity": c.get("popularity", 0),
                          "tooltip": f"{c.get('title')} ({c.get('year') or '?'}) – {c.get('role') or ''}"})
        self.other = other
        self._apply()

    def _show_bio(self):
        bio = self._bio
        short = bio if self._bio_full or len(bio) < 600 else bio[:600].rsplit(" ", 1)[0] + " …"
        self.lb_bio.setText(short)
        self.btn_more.setVisible(len(bio) >= 600)
        self.btn_more.setText("Zkrátit" if self._bio_full else "Celý životopis")

    def _toggle_bio(self):
        self._bio_full = not self._bio_full
        self._show_bio()

    def _apply(self):
        _, key, rev = self.SORTS[self.sort.currentIndex()]
        if self.settings.get("sort_person") != self.sort.currentIndex():
            self.settings["sort_person"] = self.sort.currentIndex()
            self.settings.save()
        self.grid_lib.set_items(sort_items(self.lib, "vote" if key == "popularity" else key, rev))
        self.lb_lib.setText(f"Ve vaší knihovně  ({len(self.lib)})")
        self.lb_empty.setVisible(not self.lib)
        self.grid_lib.setVisible(bool(self.lib))
        self.grid_other.set_items(sort_items(self.other, key, rev)[:120])
        has = bool(self.other)
        self.lb_other.setVisible(has)
        self.lb_other_hint.setVisible(has)
        self.grid_other.setVisible(has)

    def _photo(self, path):
        self._photo_path = path
        size = 180
        pm = ImageCache.get().pixmap(path, "h632") if path else None
        out = QPixmap(size, size)
        out.fill(Qt.GlobalColor.transparent)
        p = QPainter(out)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        from PyQt6.QtGui import QPainterPath
        clip = QPainterPath()
        clip.addEllipse(QRectF(0, 0, size, size))
        p.setClipPath(clip)
        if pm:
            p.drawPixmap(0, 0, cover(pm, size, size))
        else:
            p.fillPath(clip, QColor(T.CARD))
            p.setPen(QColor(T.MUTED))
            f = QFont(p.font())
            f.setPointSize(44)
            p.setFont(f)
            name = (self.item or {}).get("name") or "?"
            p.drawText(QRectF(0, 0, size, size), Qt.AlignmentFlag.AlignCenter,
                       "".join(w[:1] for w in name.split()[:2]))
        p.end()
        self.photo.setPixmap(out)

    def _img_ready(self, key):
        if getattr(self, "_photo_path", None) and key == "h632" + self._photo_path:
            self._photo(self._photo_path)

    def _open_web(self, it):
        from PyQt6.QtCore import QUrl
        from PyQt6.QtGui import QDesktopServices
        QDesktopServices.openUrl(QUrl(f"https://www.themoviedb.org/{it['media_type']}/{it['tmdb_id']}?language=cs-CZ"))


__all__ = ["HomePage", "LibraryPage", "MovieDetailPage", "ShowDetailPage", "QFrame", "QPixmap"]
