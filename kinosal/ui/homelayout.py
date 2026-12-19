"""Nastavitelná karta Domů: pořadí řad, skrytí, vlastní řady podle žánru."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QHBoxLayout, QLabel, QListWidget,
                             QListWidgetItem, QPushButton, QVBoxLayout)

# id, název, výchozí zapnuto
SECTIONS = [
    ("continue", "Pokračovat ve sledování", True),
    ("next", "Další díly", True),
    ("new_movies", "Nově přidané filmy", True),
    ("new_shows", "Nově přidané seriály", True),
    ("collections", "Kolekce", True),
    ("top_genres", "Nejčastější žánry (4 řady)", True),
    ("recent_watched", "Naposledy sledované", False),
    ("top_rated", "Nejlépe hodnocené filmy", False),
    ("top_rated_shows", "Nejlépe hodnocené seriály", False),
    ("unwatched", "Nezhlédnuté filmy", False),
    ("random", "Náhodný výběr", False),
    ("unmatched", "Nerozpoznané", False),
]
NAMES = {k: n for k, n, _ in SECTIONS}


def default_layout():
    return [{"id": k, "on": on} for k, _n, on in SECTIONS]


def section_name(sid):
    if sid.startswith("genre:"):
        return "Žánr: " + sid[6:]
    return NAMES.get(sid, sid)


def layout(settings):
    """Uložené rozvržení doplněné o nově přidané typy řad (vypnuté na konci)."""
    lay = [dict(x) for x in (settings.get("home_layout") or []) if isinstance(x, dict) and x.get("id")]
    if not lay:
        return default_layout()
    have = {x["id"] for x in lay}
    for k, _n, _on in SECTIONS:
        if k not in have:
            lay.append({"id": k, "on": False})
    return [x for x in lay if x["id"] in NAMES or x["id"].startswith("genre:")]


class HomeLayoutDialog(QDialog):
    def __init__(self, settings, genres, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.setWindowTitle("Upravit kartu Domů")
        self.resize(480, 560)
        v = QVBoxLayout(self)
        info = QLabel("Zaškrtnuté řady se zobrazí na Domů. Pořadí změníte přetažením nebo šipkami.")
        info.setWordWrap(True)
        info.setProperty("role", "muted")
        v.addWidget(info)
        self.list = QListWidget()
        self.list.setObjectName("Panel")
        self.list.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.list.setDefaultDropAction(Qt.DropAction.MoveAction)
        v.addWidget(self.list, 1)
        h = QHBoxLayout()
        for text, fn in (("▲  Nahoru", lambda: self._move(-1)), ("▼  Dolů", lambda: self._move(1))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        self.b_del = QPushButton("Odebrat žánr")
        self.b_del.clicked.connect(self._remove)
        h.addWidget(self.b_del)
        h.addStretch()
        v.addLayout(h)
        g = QHBoxLayout()
        g.addWidget(QLabel("Přidat řadu podle žánru:"))
        self.genre = QComboBox()
        self.genre.addItems(genres)
        g.addWidget(self.genre, 1)
        b_add = QPushButton("＋ Přidat")
        b_add.clicked.connect(self._add_genre)
        b_add.setEnabled(bool(genres))
        g.addWidget(b_add)
        v.addLayout(g)
        bb = QHBoxLayout()
        b_def = QPushButton("Výchozí rozvržení")
        b_def.clicked.connect(lambda: self._fill(default_layout()))
        bb.addWidget(b_def)
        bb.addStretch()
        ok = QPushButton("Uložit")
        ok.setObjectName("primary")
        ok.clicked.connect(self._save)
        cancel = QPushButton("Zrušit")
        cancel.clicked.connect(self.reject)
        bb.addWidget(ok)
        bb.addWidget(cancel)
        v.addLayout(bb)
        self.list.currentRowChanged.connect(self._sel)
        self._fill(layout(settings))

    def _item(self, sid, on):
        it = QListWidgetItem(section_name(sid))
        it.setData(Qt.ItemDataRole.UserRole, sid)
        it.setFlags(it.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsDragEnabled)
        it.setCheckState(Qt.CheckState.Checked if on else Qt.CheckState.Unchecked)
        return it

    def _fill(self, lay):
        self.list.clear()
        for x in lay:
            self.list.addItem(self._item(x["id"], x.get("on", True)))
        self.list.setCurrentRow(0)

    def _sel(self, row):
        it = self.list.item(row)
        self.b_del.setEnabled(bool(it and str(it.data(Qt.ItemDataRole.UserRole)).startswith("genre:")))

    def _move(self, d):
        r = self.list.currentRow()
        n = r + d
        if r < 0 or not (0 <= n < self.list.count()):
            return
        it = self.list.takeItem(r)
        self.list.insertItem(n, it)
        self.list.setCurrentRow(n)

    def _remove(self):
        r = self.list.currentRow()
        it = self.list.item(r)
        if it and str(it.data(Qt.ItemDataRole.UserRole)).startswith("genre:"):
            self.list.takeItem(r)

    def _add_genre(self):
        g = self.genre.currentText()
        if not g:
            return
        sid = "genre:" + g
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == sid:
                self.list.setCurrentRow(i)
                return
        self.list.insertItem(0, self._item(sid, True))
        self.list.setCurrentRow(0)

    def result_layout(self):
        return [{"id": self.list.item(i).data(Qt.ItemDataRole.UserRole),
                 "on": self.list.item(i).checkState() == Qt.CheckState.Checked} for i in range(self.list.count())]

    def _save(self):
        self.settings["home_layout"] = self.result_layout()
        self.settings.save()
        self.accept()
