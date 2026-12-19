"""Levá navigace s akcentovým proužkem (stejná jako TV Watch 4.0, Strážce a Stahovač)."""
from PyQt6.QtCore import QRectF, QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPainter
from PyQt6.QtWidgets import QButtonGroup, QPushButton, QVBoxLayout, QWidget

from .common import T
from .icons import icon


class NavButton(QPushButton):
    def __init__(self, text, icon_name, checkable=True):
        super().__init__("  " + text)
        self.icon_name = icon_name
        self.setCheckable(checkable)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(40)
        self.setIconSize(QSize(20, 20))
        self.toggled.connect(lambda _: self.restyle())
        self.restyle()

    def restyle(self):
        on = self.isChecked()
        self.setIcon(icon(self.icon_name, T.ACCENT if on else T.MUTED, 20))
        self.setStyleSheet(
            "QPushButton{text-align:left;padding:0 0 0 14px;border:none;border-radius:10px;"
            "background:%s;color:%s;font-weight:%s;font-size:13.5px;}"
            "QPushButton:hover{background:%s;color:%s;}"
            % (T.SIDE_SEL if on else "transparent", T.TEXT if on else T.MUTED, "700" if on else "600",
               T.SIDE_SEL, T.TEXT))

    def paintEvent(self, e):
        super().paintEvent(e)
        if self.isChecked():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(T.ACCENT))
            p.drawRoundedRect(QRectF(0, 10, 4, self.height() - 20), 2, 2)
            p.end()


class NavBar(QWidget):
    """Skupina navigačních tlačítek s rozhraním podobným QListWidget (currentRow, currentRowChanged)."""
    currentRowChanged = pyqtSignal(int)
    rowClicked = pyqtSignal(int)          # i klik na už vybranou položku

    def __init__(self, items):
        super().__init__()
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons = []
        for i, (text, ic) in enumerate(items):
            b = NavButton(text, ic)
            b.clicked.connect(lambda _=False, k=i: self._clicked(k))
            self.group.addButton(b, i)
            self.buttons.append(b)
            v.addWidget(b)
        self._row = -1

    def _clicked(self, k):
        if k != self._row:
            self._row = k
            if not self.signalsBlocked():
                self.currentRowChanged.emit(k)
        self.rowClicked.emit(k)

    def setCurrentRow(self, k):
        if 0 <= k < len(self.buttons):
            self.buttons[k].setChecked(True)
        if k != self._row:
            self._row = k
            if not self.signalsBlocked():
                self.currentRowChanged.emit(k)

    def currentRow(self):
        return self._row

    def restyle(self):
        for b in self.buttons:
            b.restyle()
