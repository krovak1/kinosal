"""Společné prvky UI: téma, asynchronní načítání obrázků, mřížka plakátů."""
from PyQt6.QtCore import (QAbstractListModel, QModelIndex, QObject, QPointF, QRectF, QRunnable, QSize, Qt,
                          QThreadPool, pyqtSignal)
from PyQt6.QtGui import (QBrush, QColor, QFont, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen, QPixmap)
from PyQt6.QtWidgets import QListView, QStyle, QStyledItemDelegate, QWidget

from ..tmdb import fetch_image, image_path

# Vzhled stejný jako TV Watch 4.0, Stahovač, Strážce a Čistič: motivy Tmavý / Světlý / Mušle,
# levá navigace s akcentovým proužkem, karty se zaoblenými rohy, přechodová tlačítka.
ACCENTS = {"Podle motivu": "", "Tyrkysová": "#14b8a6", "Modrá": "#3b82f6", "Fialová": "#8b5cf6",
           "Zelená": "#10b981", "Oranžová": "#f59e0b", "Růžová": "#ec4899", "Červená": "#ef4444"}

THEMES = {
    "dark": dict(
        LABEL="Tmavý", DARK=True,
        BG="#0d1014", BG2="#1c222a", SIDEBAR="#11151a", PANEL="#161b21", TEXT="#e8ebf0", MUTED="#8a94a3",
        SOFT="#c3cad5", CARD="#1c222a", BORDER="#262d36", BTN="#1c222a", BTN_HOVER="#232a33", SEL="#123a3a",
        SIDE_SEL="#232a33", STRONG="#ffffff", SCROLL="#2c343e", HOVER=(255, 255, 255, 14),
        ACCENT="#14b8a6", ACCENT2="#0ea5e9", ON_ACCENT="#ffffff", DISABLED="#555b66", BACKDROP_OPACITY=0.55,
        NACRE=False),
    "light": dict(
        LABEL="Světlý", DARK=False,
        BG="#f3f5f8", BG2="#ffffff", SIDEBAR="#ffffff", PANEL="#ffffff", TEXT="#141a22", MUTED="#5f6b7a",
        SOFT="#2f3946", CARD="#e7ebf0", BORDER="#dde3ea", BTN="#f0f3f6", BTN_HOVER="#e8edf2", SEL="#d5f0ec",
        SIDE_SEL="#e8edf2", STRONG="#000000", SCROLL="#c7ced8", HOVER=(0, 0, 0, 12),
        ACCENT="#0d9488", ACCENT2="#0284c7", ON_ACCENT="#ffffff", DISABLED="#a3a9b3", BACKDROP_OPACITY=0.30,
        NACRE=False),
    "mussel": dict(
        LABEL="Mušle", DARK=False,
        BG="#f4f2f8", BG2="#ffffff", SIDEBAR="#ece9f4", PANEL="#ffffff", TEXT="#1c1e35", MUTED="#6a6782",
        SOFT="#33354f", CARD="#e9e5f2", BORDER="#ddd7e8", BTN="#f4f1f9", BTN_HOVER="#e8e3f2", SEL="#e1ddf3",
        SIDE_SEL="#e8e3f2", STRONG="#000000", SCROLL="#cbc4da", HOVER=(40, 30, 80, 14),
        ACCENT="#3d4a8f", ACCENT2="#7b5aa6", ON_ACCENT="#ffffff", DISABLED="#a7a3b8", BACKDROP_OPACITY=0.30,
        NACRE=True),
}
THEME_ORDER = ["dark", "light", "mussel"]
ACCENT = THEMES["dark"]["ACCENT"]


class _Theme:
    """Aktuální barvy – čtou se při každém vykreslení, takže přepnutí motivu platí hned."""
    name = "dark"

    def set(self, name, accent=""):
        self.name = name if name in THEMES else "dark"
        for k, v in THEMES[self.name].items():
            setattr(self, k, v)
        own = ACCENTS.get(accent or "")
        if own:                                  # vlastní barva zvýraznění: bez přechodu
            self.ACCENT = self.ACCENT2 = own
        self.ACCENT_HOVER = self.ACCENT2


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
    if mode in THEMES:
        return mode
    return "dark" if system_is_dark() else "light"


def build_style():
    t = T
    css = f"""
QWidget {{ color: {t.TEXT}; font-family: 'Inter','Segoe UI Variable','Segoe UI','Noto Sans','Cantarell','DejaVu Sans',sans-serif; }}
QMainWindow, QWidget#page, QDialog, QMessageBox, QFileDialog {{ background: {t.BG}; color: {t.TEXT}; }}
QWidget#central {{ background: {t.BG}; }}
QLabel {{ background: transparent; }}
QLabel[role="muted"] {{ color: {t.MUTED}; }}
QLabel[role="soft"] {{ color: {t.SOFT}; }}

/* ---- levá navigace (jako TV Watch / Strážce) */
QWidget#side {{ background: {t.SIDEBAR}; border-right: 1px solid {t.BORDER}; }}
QWidget#side QLabel {{ background: transparent; }}
QLabel#Brand {{ font-size: 18px; font-weight: 700; letter-spacing: 0.3px; }}
QLabel#BrandSub {{ color: {t.MUTED}; font-size: 11px; }}
QLabel#Section {{ color: {t.MUTED}; font-size: 11px; font-weight: 700; letter-spacing: 1px; }}
QWidget#topbar {{ background: transparent; }}

/* ---- karty */
QFrame#Card {{ background: {t.PANEL}; border: 1px solid {t.BORDER}; border-radius: 14px; }}
QLabel#Chip {{ color: {t.MUTED}; background: {t.CARD}; border: 1px solid {t.BORDER}; border-radius: 9px; padding: 2px 8px; }}

QListView, QListWidget {{ background: transparent; border: none; outline: 0; }}
QListWidget::item {{ border-radius: 8px; }}
QListWidget::item:hover {{ background: {t.BTN_HOVER}; }}
QListWidget::item:selected {{ background: {t.SEL}; color: {t.TEXT}; }}
QListWidget#Panel {{ background: {t.PANEL}; border: 1px solid {t.BORDER}; border-radius: 12px; padding: 6px; }}
QListWidget#Panel::item {{ padding: 9px 10px; border-radius: 8px; margin: 1px 0; }}
QListWidget#Panel::item:hover {{ background: {t.BTN_HOVER}; }}
QListWidget#Panel::item:selected {{ background: {t.SEL}; color: {t.TEXT}; }}
QListView::indicator, QTreeView::indicator {{ width: 16px; height: 16px; border-radius: 5px; border: 2px solid {t.MUTED}; background: transparent; }}
QListView::indicator:checked, QTreeView::indicator:checked {{ background: {t.ACCENT}; border-color: {t.ACCENT}; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ---- posuvníky */
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {t.SCROLL}; border-radius: 4px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {t.MUTED}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {t.SCROLL}; border-radius: 4px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: none; }}

/* ---- vstupy */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTextEdit, QPlainTextEdit {{
    background: {t.BG2}; border: 1px solid {t.BORDER}; border-radius: 9px; padding: 7px 10px; color: {t.TEXT};
    selection-background-color: {t.ACCENT}; selection-color: {t.ON_ACCENT}; }}
QLineEdit:hover, QComboBox:hover, QSpinBox:hover {{ border-color: {t.MUTED}; }}
QLineEdit:focus, QComboBox:focus, QTextEdit:focus, QSpinBox:focus {{ border: 1px solid {t.ACCENT}; }}
QLineEdit#Search {{ padding: 8px 14px; border-radius: 17px; }}
QComboBox::drop-down {{ border: 0; width: 24px; }}
QComboBox QAbstractItemView {{ background: {t.PANEL}; color: {t.TEXT}; border: 1px solid {t.BORDER}; border-radius: 10px;
    selection-background-color: {t.BTN_HOVER}; selection-color: {t.TEXT}; outline: 0; padding: 4px; }}
QCheckBox, QRadioButton {{ spacing: 9px; }}
QCheckBox::indicator {{ width: 16px; height: 16px; border-radius: 5px; border: 2px solid {t.MUTED}; background: transparent; }}
QCheckBox::indicator:checked {{ background: {t.ACCENT}; border-color: {t.ACCENT}; }}
QRadioButton::indicator {{ width: 16px; height: 16px; border-radius: 9px; border: 1px solid {t.MUTED}; background: {t.BG2}; }}
QRadioButton::indicator:checked {{ background: {t.ACCENT}; border: 4px solid {t.BG2}; }}

/* ---- tlačítka */
QPushButton {{ background: {t.BTN}; border: 1px solid {t.BORDER}; border-radius: 9px; padding: 8px 16px; color: {t.TEXT}; font-weight: 600; }}
QPushButton:hover {{ background: {t.BTN_HOVER}; }}
QPushButton:pressed {{ background: {t.BORDER}; }}
QPushButton:checked {{ background: {t.SEL}; border-color: {t.ACCENT}; }}
QPushButton:disabled {{ color: {t.DISABLED}; }}
QPushButton#primary {{ color: {t.ON_ACCENT}; border: none; font-weight: 700;
    background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {t.ACCENT}, stop:1 {t.ACCENT2}); }}
QPushButton#primary:hover {{ background: {t.ACCENT}; }}
QPushButton#flat {{ background: transparent; border: 1px solid transparent; color: {t.MUTED}; padding: 6px 10px; }}
QPushButton#flat:hover {{ color: {t.TEXT}; background: {t.BTN_HOVER}; }}
QPushButton#Icon {{ background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 0;
    min-width: 36px; max-width: 36px; min-height: 36px; max-height: 36px; }}
QPushButton#Icon:hover {{ background: {t.BTN_HOVER}; border-color: {t.BORDER}; }}
QPushButton::menu-indicator {{ image: none; width: 0; }}

/* ---- záložky, skupiny, průběh */
QTabWidget::pane {{ border: none; }}
QTabBar::tab {{ background: transparent; color: {t.MUTED}; padding: 8px 16px; margin-right: 4px; border: none;
    border-bottom: 2px solid transparent; font-weight: 600; }}
QTabBar::tab:selected {{ color: {t.TEXT}; border-bottom: 2px solid {t.ACCENT}; }}
QTabBar::tab:hover {{ color: {t.TEXT}; }}
QGroupBox {{ border: 1px solid {t.BORDER}; border-radius: 12px; margin-top: 14px; padding: 12px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 12px; color: {t.MUTED}; }}
QProgressBar {{ background: {t.CARD}; border: none; border-radius: 3px; height: 6px; text-align: center; }}
QProgressBar::chunk {{ border-radius: 3px; background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 {t.ACCENT}, stop:1 {t.ACCENT2}); }}
QSlider::groove:horizontal {{ height: 4px; background: {t.BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {t.ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ background: white; border: 1px solid {t.BORDER}; width: 12px; height: 12px; margin: -5px 0; border-radius: 7px; }}

/* ---- nabídky */
QMenu {{ background: {t.PANEL}; color: {t.TEXT}; border: 1px solid {t.BORDER}; border-radius: 10px; padding: 6px; }}
QMenu::item {{ padding: 7px 24px 7px 12px; border-radius: 6px; }}
QMenu::item:selected {{ background: {t.BTN_HOVER}; color: {t.TEXT}; }}
QMenu::item:disabled {{ color: {t.MUTED}; }}
QMenu::separator {{ height: 1px; background: {t.BORDER}; margin: 5px 8px; }}
QStatusBar {{ background: {t.SIDEBAR}; color: {t.MUTED}; border-top: 1px solid {t.BORDER}; }}
QToolTip {{ background: {t.CARD}; color: {t.TEXT}; border: 1px solid {t.BORDER}; border-radius: 6px; padding: 5px 8px; }}
"""
    if t.NACRE:
        css += f"""
QWidget#central {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #f6f3fa, stop:0.5 #f2f4f9, stop:1 #f6f1f6); }}
QWidget#side {{ background: qlineargradient(x1:0,y1:0,x2:0.4,y2:1, stop:0 #f3effa, stop:0.45 #e9eef8, stop:0.8 #f1eaf3, stop:1 #ebe8f5);
    border-right: 1px solid {t.BORDER}; }}
QPushButton#primary {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 #2f3a78, stop:0.55 {t.ACCENT}, stop:1 {t.ACCENT2}); }}
"""
    return css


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


def apply_theme(app, mode, accent=""):
    """mode: system | dark | light | mussel. Vrací skutečně použitý motiv."""
    global ACCENT
    name = resolve_theme(mode)
    T.set(name, accent)
    ACCENT = T.ACCENT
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
# ---------------------------------------------------------------- zobrazení knihovny (jako v Androidu)
VIEW_MODES = [("grid", "Velké plakáty", "view-grid"), ("small", "Malé plakáty", "view-small"),
              ("list", "Seznam", "view-list"), ("compact", "Kompaktní seznam", "view-compact")]


class _ViewBus(QObject):
    changed = pyqtSignal(str)
    mode = "grid"

    def set(self, m):
        if m != self.mode:
            self.mode = m
            self.changed.emit(m)


_bus = None


def view_bus():
    global _bus
    if _bus is None:
        _bus = _ViewBus()
    return _bus


class ViewSwitcher(QWidget):
    """Čtyři ikonová tlačítka: velké / malé plakáty, seznam, kompaktní seznam."""

    def __init__(self, parent=None):
        super().__init__(parent)
        from PyQt6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton
        h = QHBoxLayout(self)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(2)
        self.group = QButtonGroup(self)
        self.btns = {}
        for key, name, ic in VIEW_MODES:
            b = QPushButton()
            b.setObjectName("Icon")
            b.setCheckable(True)
            b.setToolTip(name)
            b.setIconSize(QSize(18, 18))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: view_bus().set(k))
            self.group.addButton(b)
            self.btns[key] = (b, ic)
            h.addWidget(b)
        view_bus().changed.connect(self.sync)
        self.sync(view_bus().mode)

    def sync(self, mode=None):
        from .icons import icon
        mode = mode or view_bus().mode
        for key, (b, ic) in self.btns.items():
            on = key == mode
            b.setChecked(on)
            b.setIcon(icon(ic, T.ACCENT if on else T.MUTED, 18))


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
    LIST_H, COMPACT_H = 96, 36

    def __init__(self, w=160, landscape=False, parent=None):
        super().__init__(parent)
        self.landscape = landscape
        self.base = w
        self.mode = "grid"
        self.pw = w
        self.ph = int(w * 9 / 16) if landscape else int(w * 1.5)
        self._cache = _LRU(400)

    def set_mode(self, mode):
        self.mode = mode
        w = int(self.base * 0.66) if mode == "small" else self.base
        self.pw = w
        self.ph = int(w * 9 / 16) if self.landscape else int(w * 1.5)

    def _row_w(self):
        v = self.parent()
        return max(300, v.viewport().width() - 4) if v is not None else 600

    def sizeHint(self, option, index):
        if self.mode == "list":
            return QSize(self._row_w(), self.LIST_H)
        if self.mode == "compact":
            return QSize(self._row_w(), self.COMPACT_H)
        if self.mode == "small":
            return QSize(self.pw + 14, self.ph + 44)
        return QSize(self.pw + 20, self.ph + 62)

    @staticmethod
    def _info(it):
        parts = []
        if it.get("year"):
            parts.append(str(it["year"]))
        if it.get("vote"):
            parts.append(f"★ {float(it['vote']):.1f}".replace(".", ","))
        rt = it.get("runtime") or 0
        if rt:
            parts.append(f"{rt // 60} h {rt % 60} min" if rt >= 60 else f"{rt} min")
        return " · ".join(parts) or (it.get("subtitle") or "")

    def _paint_row(self, p, option, it):
        r = option.rect
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        sel = bool(option.state & QStyle.StateFlag.State_Selected)
        p.setPen(Qt.PenStyle.NoPen)
        if sel or hover:
            p.setBrush(QColor(T.SEL) if sel else QColor(*T.HOVER))
            p.drawRoundedRect(QRectF(r.x() + 2, r.y() + 2, r.width() - 4, r.height() - 4), 10, 10)
        compact = self.mode == "compact"
        x = r.x() + 12
        if compact:
            col = QColor(T.ACCENT)
            if not it.get("watched"):
                col.setAlpha(110 if (it.get("progress") or 0) > 0 else 0)
            p.setBrush(col if col.alpha() else QColor(T.CARD))
            p.drawEllipse(QRectF(x, r.center().y() - 4, 8, 8))
            x += 20
            f = QFont(p.font())
            f.setPointSizeF(10.5)
            f.setBold(True)
            p.setFont(f)
            right = self._info(it) if (it.get("year") or it.get("vote")) else ""
            fm = p.fontMetrics()
            f2 = QFont(f)
            f2.setBold(False)
            f2.setPointSizeF(9.5)
            from PyQt6.QtGui import QFontMetrics
            rw = QFontMetrics(f2).horizontalAdvance(right) + 16 if right else 0
            p.setPen(QColor(T.TEXT))
            title = fm.elidedText(it.get("title") or "", Qt.TextElideMode.ElideRight, r.right() - x - rw - 12)
            p.drawText(QRectF(x, r.y(), r.width(), r.height()), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, title)
            if right:
                p.setFont(f2)
                p.setPen(QColor(T.MUTED))
                p.drawText(QRectF(r.right() - rw - 12, r.y(), rw, r.height()),
                           Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, right)
            return
        # seznam: malý plakát + texty
        pw, ph = 56, 84
        key = (it.get("image"), it.get("title"), pw, ph)
        pm = self._cache.get(key)
        if pm is None:
            raw = ImageCache.get().pixmap(it.get("image"), it.get("image_size", "w342"))
            if raw is not None:
                pm = rounded(cover(raw, pw, ph), 8)
                self._cache[key] = pm
            else:
                pm = placeholder(pw, ph, (it.get("title") or "")[:2].upper(), 8)
                if not it.get("image"):
                    self._cache[key] = pm
        py = r.y() + (r.height() - ph) // 2
        p.drawPixmap(x, py, pm)
        if it.get("watched"):
            p.setBrush(QColor(T.ACCENT))
            p.drawEllipse(QRectF(x + pw - 18, py + 4, 15, 15))
            p.setPen(QPen(QColor(T.ON_ACCENT), 1.8))
            cx, cy = x + pw - 10.5, py + 11.5
            p.drawPolyline([QPointF(cx - 3.5, cy), QPointF(cx - 0.5, cy + 3), QPointF(cx + 4, cy - 3)])
            p.setPen(Qt.PenStyle.NoPen)
        tx = x + pw + 14
        tw = r.right() - tx - 16
        f = QFont(p.font())
        f.setPointSizeF(11.5)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(T.TEXT))
        p.drawText(tx, py + 20, p.fontMetrics().elidedText(it.get("title") or "", Qt.TextElideMode.ElideRight, tw))
        f.setBold(False)
        f.setPointSizeF(9.5)
        p.setFont(f)
        p.setPen(QColor(T.MUTED))
        p.drawText(tx, py + 42, p.fontMetrics().elidedText(self._info(it), Qt.TextElideMode.ElideRight, tw))
        g = " · ".join((it.get("genres") or [])[:3])
        if g:
            p.drawText(tx, py + 61, p.fontMetrics().elidedText(g, Qt.TextElideMode.ElideRight, tw))
        prog = it.get("progress") or 0
        if 0 < prog < 1:
            bw = min(260, tw)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.CARD))
            p.drawRoundedRect(QRectF(tx, py + 72, bw, 4), 2, 2)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(tx, py + 72, max(4, bw * prog), 4), 2, 2)
        badge = it.get("badge")
        if badge:
            f.setBold(True)
            f.setPointSizeF(8.5)
            p.setFont(f)
            bw = p.fontMetrics().horizontalAdvance(badge) + 14
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(r.right() - bw - 16, r.center().y() - 10, bw, 20), 9, 9)
            p.setPen(QColor(T.ON_ACCENT))
            p.drawText(QRectF(r.right() - bw - 16, r.center().y() - 10, bw, 20), Qt.AlignmentFlag.AlignCenter, badge)

    def paint(self, p: QPainter, option, index):
        it = index.data(PosterModel.ItemRole)
        if not it:
            return
        if self.mode in ("list", "compact"):
            p.save()
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            self._paint_row(p, option, it)
            p.restore()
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
        f.setPointSizeF(9 if self.mode == "small" else 10)
        f.setBold(True)
        p.setFont(f)
        p.setPen(QColor(T.TEXT))
        title = p.fontMetrics().elidedText(it.get("title") or "", Qt.TextElideMode.ElideRight, self.pw)
        p.drawText(x, y + self.ph + 22, title)
        if self.mode != "small":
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
        self.horizontal = horizontal
        self.view_mode = "grid"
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

    def set_view(self, mode, shelf_rows=None):
        """Velké / malé plakáty, seznam, kompaktní seznam. U řady na Domů (shelf_rows) seznam pod sebou."""
        self.view_mode = mode
        self.delegate.set_mode(mode)
        rows = mode in ("list", "compact")
        if rows:
            self.setViewMode(QListView.ViewMode.ListMode)
            self.setFlow(QListView.Flow.TopToBottom)
            self.setWrapping(False)
            self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setUniformItemSizes(True)
            if self.horizontal:
                self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                n = shelf_rows if shelf_rows is not None else self.model_.rowCount()
                rh = self.delegate.LIST_H if mode == "list" else self.delegate.COMPACT_H
                self.setFixedHeight(max(1, n) * rh + 6)
        else:
            self.setViewMode(QListView.ViewMode.IconMode)
            if self.horizontal:
                self.setFlow(QListView.Flow.LeftToRight)
                self.setWrapping(False)
                self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
                self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
                self.setFixedHeight(self.delegate.sizeHint(None, None).height() + 16)
            else:
                self.setFlow(QListView.Flow.LeftToRight)
                self.setWrapping(True)
                self.setResizeMode(QListView.ResizeMode.Adjust)
            self.setMovement(QListView.Movement.Static)
        self.doItemsLayout()
        self.viewport().update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self.view_mode in ("list", "compact"):
            self.doItemsLayout()      # řádky přes celou šířku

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
