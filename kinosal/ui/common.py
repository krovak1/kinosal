"""Společné prvky UI: téma, asynchronní načítání obrázků, mřížka plakátů."""
from PyQt6.QtCore import (QAbstractListModel, QModelIndex, QObject, QPointF, QRectF, QRunnable, QSize, Qt,
                          QThreadPool, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap)
from PyQt6.QtWidgets import QListView, QStyle, QStyledItemDelegate

from ..tmdb import fetch_image, image_path

ACCENT = "#ff9f1c"     # akcent (odkazy, hvězdičky) – stejný v obou režimech

THEMES = {
    "dark": dict(
        BG="#0e1116", BG2="#151a22", SIDEBAR="#090b0f", TEXT="#e8ecf1", MUTED="#8b95a5", SOFT="#c9d1dc",
        CARD="#232b38", BORDER="#252d3a", BTN="#1f2632", BTN_HOVER="#2a3342", SEL="#263042",
        SIDE_SEL="#1c2330", STRONG="#ffffff", SCROLL="#2a3240", HOVER=(255, 255, 255, 14),
        ACCENT="#ff9f1c", ACCENT_HOVER="#ffb347", ON_ACCENT="#111111", DISABLED="#555b66", BACKDROP_OPACITY=0.55),
    "light": dict(
        BG="#f4f5f8", BG2="#ffffff", SIDEBAR="#e8ebf0", TEXT="#1a1f27", MUTED="#667085", SOFT="#3b4351",
        CARD="#dde2ea", BORDER="#d2d8e1", BTN="#e2e6ed", BTN_HOVER="#d3d9e3", SEL="#d6e0f0",
        SIDE_SEL="#d8dde6", STRONG="#000000", SCROLL="#c0c7d2", HOVER=(0, 0, 0, 12),
        ACCENT="#f08a00", ACCENT_HOVER="#ff9f1c", ON_ACCENT="#ffffff", DISABLED="#a3a9b3", BACKDROP_OPACITY=0.35),
}


class _Theme:
    """Aktuální barvy – čtou se při každém vykreslení, takže přepnutí režimu platí hned."""
    name = "dark"

    def set(self, name):
        self.name = name if name in THEMES else "dark"
        for k, v in THEMES[self.name].items():
            setattr(self, k, v)


T = _Theme()
T.set("dark")


def system_is_dark():
    from PyQt6.QtGui import QGuiApplication
    try:
        return QGuiApplication.styleHints().colorScheme() != Qt.ColorScheme.Light
    except Exception:
        pal = QGuiApplication.palette()
        return pal.window().color().lightness() < 128


def resolve_theme(mode):
    if mode in ("dark", "light"):
        return mode
    return "dark" if system_is_dark() else "light"


def build_style():
    t = T
    return f"""
QMainWindow, QWidget#page, QDialog {{ background: {t.BG}; color: {t.TEXT}; }}
QWidget {{ color: {t.TEXT}; }}
QWidget#side {{ background: {t.SIDEBAR}; }}
QWidget#topbar {{ background: {t.BG}; }}
QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {t.MUTED}; }}
QLabel[role="soft"] {{ color: {t.SOFT}; }}
QListWidget#sidebar {{ background: {t.SIDEBAR}; border: none; padding-top: 8px; outline: 0; }}
QListWidget#sidebar::item {{ padding: 10px 16px; border-radius: 8px; margin: 2px 8px; color: {t.MUTED}; }}
QListWidget#sidebar::item:selected {{ background: {t.SIDE_SEL}; color: {t.STRONG}; }}
QListWidget#sidebar::item:hover {{ color: {t.STRONG}; }}
QListView, QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget::item:selected {{ background: {t.SEL}; color: {t.TEXT}; border-radius: 6px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 0; }}
QScrollBar::handle:vertical {{ background: {t.SCROLL}; border-radius: 5px; min-height: 30px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; }}
QScrollBar::handle:horizontal {{ background: {t.SCROLL}; border-radius: 5px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit {{
    background: {t.BG2}; border: 1px solid {t.BORDER}; border-radius: 8px; padding: 6px 10px; color: {t.TEXT};
    selection-background-color: {t.ACCENT}; selection-color: {t.ON_ACCENT}; }}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QSpinBox:focus {{ border-color: {t.ACCENT}; }}
QComboBox QAbstractItemView {{ background: {t.BG2}; color: {t.TEXT}; border: 1px solid {t.BORDER};
    selection-background-color: {t.SEL}; selection-color: {t.TEXT}; }}
QPushButton {{ background: {t.BTN}; border: none; border-radius: 8px; padding: 8px 16px; color: {t.TEXT}; }}
QPushButton:hover {{ background: {t.BTN_HOVER}; }}
QPushButton:disabled {{ color: {t.DISABLED}; }}
QPushButton#primary {{ background: {t.ACCENT}; color: {t.ON_ACCENT}; font-weight: bold; }}
QPushButton#primary:hover {{ background: {t.ACCENT_HOVER}; }}
QPushButton#flat {{ background: transparent; color: {t.MUTED}; padding: 6px 10px; }}
QPushButton#flat:hover {{ color: {t.STRONG}; }}
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {t.MUTED}; padding: 8px 16px; border: none; font-weight: bold; }}
QTabBar::tab:selected {{ color: {t.STRONG}; border-bottom: 3px solid {t.ACCENT}; }}
QTabBar::tab:hover {{ color: {t.STRONG}; }}
QCheckBox, QRadioButton {{ spacing: 8px; }}
QGroupBox {{ border: 1px solid {t.BORDER}; border-radius: 10px; margin-top: 14px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; color: {t.MUTED}; }}
QProgressBar {{ background: {t.BTN}; border: none; border-radius: 3px; height: 6px; text-align: center; }}
QProgressBar::chunk {{ background: {t.ACCENT}; border-radius: 3px; }}
QMenu {{ background: {t.BG2}; color: {t.TEXT}; border: 1px solid {t.BORDER}; padding: 6px; }}
QMenu::item {{ padding: 6px 18px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.SEL}; }}
QMenu::separator {{ height: 1px; background: {t.BORDER}; margin: 4px 8px; }}
QStatusBar {{ background: {t.SIDEBAR}; color: {t.MUTED}; }}
QToolTip {{ background: {t.BG2}; color: {t.TEXT}; border: 1px solid {t.BORDER}; }}
QMessageBox, QFileDialog {{ background: {t.BG}; }}
"""


def build_palette():
    from PyQt6.QtGui import QPalette
    t = T
    pal = QPalette()
    R = QPalette.ColorRole
    for role, col in ((R.Window, t.BG), (R.WindowText, t.TEXT), (R.Base, t.BG2), (R.AlternateBase, t.BG),
                      (R.Text, t.TEXT), (R.Button, t.BTN), (R.ButtonText, t.TEXT), (R.ToolTipBase, t.BG2),
                      (R.ToolTipText, t.TEXT), (R.Highlight, t.ACCENT), (R.HighlightedText, t.ON_ACCENT),
                      (R.PlaceholderText, t.MUTED), (R.Link, t.ACCENT), (R.BrightText, t.STRONG),
                      (R.Mid, t.BORDER), (R.Dark, t.SIDEBAR), (R.Light, t.BG2)):
        pal.setColor(role, QColor(col))
    pal.setColor(QPalette.ColorGroup.Disabled, R.Text, QColor(t.DISABLED))
    pal.setColor(QPalette.ColorGroup.Disabled, R.ButtonText, QColor(t.DISABLED))
    return pal


def apply_theme(app, mode):
    """mode: system | dark | light. Vrací skutečně použitý režim."""
    name = resolve_theme(mode)
    T.set(name)
    app.setPalette(build_palette())
    app.setStyleSheet(build_style())
    for w in app.allWidgets():
        w.update()
    return name


# ---------------------------------------------------------------- obrázky
class _ImgSignals(QObject):
    done = pyqtSignal(str, QImage)


class _ImgJob(QRunnable):
    def __init__(self, key, path, size, signals):
        super().__init__()
        self.key, self.path, self.size, self.signals = key, path, size, signals

    def run(self):
        try:
            p = fetch_image(self.path, self.size)
            img = QImage(str(p)) if p else QImage()
            self.signals.done.emit(self.key, img)
        except RuntimeError:
            pass        # aplikace se právě zavírá – objekt pro signál už neexistuje


class _LRU(dict):
    """Slovník s omezeným počtem položek – nejdéle nepoužité se zahodí (hlídá RAM u velkých knihoven)."""

    def __init__(self, limit):
        super().__init__()
        self.limit = limit

    def get(self, key, default=None):
        if key in self:
            val = super().pop(key)
            super().__setitem__(key, val)       # přesunout na konec = naposledy použité
            return val
        return default

    def __setitem__(self, key, val):
        if key in self:
            super().pop(key)
        super().__setitem__(key, val)
        while len(self) > self.limit:
            super().pop(next(iter(self)))


class ImageCache(QObject):
    """Plakáty/fotky z TMDB – stahuje na pozadí, v paměti drží jen posledních ~300 (zbytek je na disku)."""
    ready = pyqtSignal(str)

    _inst = None

    @classmethod
    def get(cls):
        if cls._inst is None:
            cls._inst = ImageCache()
        return cls._inst

    def __init__(self):
        super().__init__()
        self.pool = QThreadPool()
        self.pool.setMaxThreadCount(6)
        self.mem = _LRU(300)
        self.pending = set()
        self._jobs = {}
        self.signals = _ImgSignals()
        self.signals.done.connect(self._done)

    def pixmap(self, tmdb_path, size="w342"):
        if not tmdb_path:
            return None
        key = size + tmdb_path
        pm = self.mem.get(key)
        if pm is not None:
            return pm
        if tmdb_path.startswith("file:"):          # vlastní obrázek zvolený uživatelem
            pm = QPixmap(tmdb_path[5:])
            if pm.isNull():
                return None
            self.mem[key] = pm
            return pm
        p = image_path(tmdb_path, size)
        if p and p.exists() and p.stat().st_size > 0:
            pm = QPixmap(str(p))
            if not pm.isNull():
                self.mem[key] = pm
                return pm
        if key not in self.pending:
            self.pending.add(key)
            job = _ImgJob(key, tmdb_path, size, self.signals)
            job.setAutoDelete(False)          # Python drží odkaz, dokud úloha nedoběhne
            self._jobs[key] = job
            self.pool.start(job)
        return None

    def shutdown(self):
        """Při zavření aplikace: zrušit čekající stahování a počkat na rozběhnutá."""
        self.pool.clear()
        self.pool.waitForDone(3000)

    def _done(self, key, img):
        self.pending.discard(key)
        self._jobs.pop(key, None)
        if not img.isNull():
            self.mem[key] = QPixmap.fromImage(img)
            self.ready.emit(key)


def cover(pm: QPixmap, w, h):
    """Zmenší/ořízne obrázek tak, aby vyplnil w×h."""
    s = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    x = max(0, (s.width() - w) // 2)
    y = max(0, (s.height() - h) // 2)
    return s.copy(x, y, w, h)


def rounded(pm: QPixmap, radius=10):
    out = QPixmap(pm.size())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pm.width(), pm.height()), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


def placeholder(w, h, title, radius=10):
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    g = QLinearGradient(0, 0, w, h)
    hue = (sum(map(ord, title or "?")) * 37) % 360
    g.setColorAt(0, QColor.fromHsv(hue, 90, 70))
    g.setColorAt(1, QColor.fromHsv((hue + 40) % 360, 120, 30))
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), radius, radius)
    p.fillPath(path, QBrush(g))
    p.setPen(QColor(255, 255, 255, 220))
    f = QFont()
    f.setPointSizeF(max(9, w / 12))
    f.setBold(True)
    p.setFont(f)
    p.drawText(QRectF(10, 10, w - 20, h - 20), Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, title or "?")
    p.end()
    return pm


# ---------------------------------------------------------------- mřížka plakátů
class PosterModel(QAbstractListModel):
    ItemRole = Qt.ItemDataRole.UserRole + 1

    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        ImageCache.get().ready.connect(self._img_ready)

    def set_items(self, items):
        self.beginResetModel()
        self.items = list(items)
        self._by_img = {}
        for i, it in enumerate(self.items):
            if it.get("image"):
                self._by_img.setdefault(it.get("image_size", "w342") + it["image"], []).append(i)
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.items)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid():
            return None
        it = self.items[index.row()]
        if role == self.ItemRole:
            return it
        if role == Qt.ItemDataRole.DisplayRole:
            return it.get("title")
        if role == Qt.ItemDataRole.ToolTipRole:
            return it.get("tooltip") or it.get("title")
        return None

    def _img_ready(self, key):
        for i in getattr(self, "_by_img", {}).get(key, ()):
            if i < len(self.items):
                ix = self.index(i)
                self.dataChanged.emit(ix, ix)


class PosterDelegate(QStyledItemDelegate):
    def __init__(self, w=160, landscape=False, parent=None):
        super().__init__(parent)
        self.landscape = landscape
        self.pw = w
        self.ph = int(w * 9 / 16) if landscape else int(w * 1.5)
        self._cache = _LRU(400)

    def sizeHint(self, option, index):
        return QSize(self.pw + 20, self.ph + 62)

    def paint(self, p: QPainter, option, index):
        it = index.data(PosterModel.ItemRole)
        if not it:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = option.rect
        x, y = r.x() + 10, r.y() + 8
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)

        key = (it.get("image"), it.get("title"), self.pw, self.ph)
        pm = self._cache.get(key)
        if pm is None:
            raw = ImageCache.get().pixmap(it.get("image"), it.get("image_size", "w342"))
            if raw is not None:
                pm = rounded(cover(raw, self.pw, self.ph))
                self._cache[key] = pm
            else:
                pm = placeholder(self.pw, self.ph, it.get("title"))
                if not it.get("image"):
                    self._cache[key] = pm
        p.drawPixmap(x, y, pm)

        if hover or sel:
            pen = QPen(QColor(T.ACCENT if sel else T.STRONG), 2.5)
            p.setPen(pen)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(x - 1, y - 1, self.pw + 2, self.ph + 2), 11, 11)

        prog = it.get("progress") or 0
        if 0 < prog < 1:
            bw = self.pw - 20
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 170))
            p.drawRoundedRect(QRectF(x + 10, y + self.ph - 14, bw, 5), 2.5, 2.5)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(x + 10, y + self.ph - 14, max(5, bw * prog), 5), 2.5, 2.5)
        if it.get("watched"):
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT))
            p.drawEllipse(QRectF(x + self.pw - 30, y + 8, 22, 22))
            p.setPen(QPen(QColor(T.ON_ACCENT), 2.4))
            cx, cy = x + self.pw - 19, y + 19
            p.drawPolyline([QPointF(cx - 5, cy), QPointF(cx - 1, cy + 4), QPointF(cx + 6, cy - 4)])
        badge = it.get("badge")
        if badge:
            f = QFont(p.font())
            f.setPointSizeF(8.5)
            f.setBold(True)
            p.setFont(f)
            tw = p.fontMetrics().horizontalAdvance(badge) + 12
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(0, 0, 0, 180))
            p.drawRoundedRect(QRectF(x + 8, y + 8, tw, 20), 6, 6)
            p.setPen(QColor("white"))
            p.drawText(QRectF(x + 8, y + 8, tw, 20), Qt.AlignmentFlag.AlignCenter, badge)

        f = QFont(p.font())
        f.setPointSizeF(10)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(T.TEXT))
        title = p.fontMetrics().elidedText(it.get("title") or "", Qt.TextElideMode.ElideRight, self.pw)
        p.drawText(x, y + self.ph + 22, title)
        f.setBold(False)
        f.setPointSizeF(9)
        p.setFont(f)
        p.setPen(QColor(T.MUTED))
        sub = p.fontMetrics().elidedText(it.get("subtitle") or "", Qt.TextElideMode.ElideRight, self.pw)
        p.drawText(x, y + self.ph + 42, sub)
        p.restore()


class PosterGrid(QListView):
    activatedItem = pyqtSignal(dict)
    contextItem = pyqtSignal(dict, object)

    def __init__(self, width=160, landscape=False, horizontal=False, parent=None):
        super().__init__(parent)
        self.model_ = PosterModel(self)
        self.setModel(self.model_)
        self.delegate = PosterDelegate(width, landscape, self)
        self.setItemDelegate(self.delegate)
        self.setMouseTracking(True)
        self.setViewMode(QListView.ViewMode.IconMode)
        self.setMovement(QListView.Movement.Static)
        self.setSelectionMode(QListView.SelectionMode.SingleSelection)
        self.setUniformItemSizes(True)
        self.setVerticalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollMode(QListView.ScrollMode.ScrollPerPixel)
        self.verticalScrollBar().setSingleStep(30)
        self.horizontalScrollBar().setSingleStep(40)
        if horizontal:
            self.setFlow(QListView.Flow.LeftToRight)
            self.setWrapping(False)
            self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            sh = self.delegate.sizeHint(None, None)
            self.setFixedHeight(sh.height() + 16)
        else:
            self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setWrapping(True)
            self.setSpacing(0)
        self.activated.connect(self._act)
        self.clicked.connect(self._act)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._ctx)

    def set_items(self, items):
        v, h = self.verticalScrollBar().value(), self.horizontalScrollBar().value()
        self.model_.set_items(items)
        # obnovení seznamu (např. během skenování) nemá vracet pohled nahoru
        self.verticalScrollBar().setValue(v)
        self.horizontalScrollBar().setValue(h)

    def _act(self, index):
        it = index.data(PosterModel.ItemRole)
        if it:
            self.activatedItem.emit(it)

    def _ctx(self, pos):
        idx = self.indexAt(pos)
        if idx.isValid():
            self.contextItem.emit(idx.data(PosterModel.ItemRole), self.viewport().mapToGlobal(pos))

    def wheelEvent(self, e):
        if self.flow() == QListView.Flow.LeftToRight and not self.isWrapping():
            dx = e.angleDelta().x()
            if dx:
                self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - dx)
                e.accept()
            else:
                e.ignore()  # svislé kolečko roluje stránkou
            return
        super().wheelEvent(e)
