"""Návrhy shod pro nerozpoznané soubory – nejpravděpodobnější tituly k potvrzení jedním klikem."""
import posixpath

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton,
                             QTableWidget, QVBoxLayout)


def suggestions_for(db, media_id):
    return db.meta(f"sugg:{media_id}") or []


def pending(db):
    """[(řádek media, návrhy)] pro nerozpoznané soubory, které mají nějaký návrh."""
    out = []
    rows = db.q("""SELECT m.* FROM media m LEFT JOIN shows s ON s.id = m.show_id
                   WHERE m.match_state='failed' OR (m.kind='movie' AND m.tmdb_id IS NULL)
                      OR (m.kind='episode' AND s.tmdb_id IS NULL) ORDER BY m.rel_path""")
    seen_show = set()
    for r in rows:
        if r["kind"] == "episode" and r["show_id"]:
            if r["show_id"] in seen_show:          # seriál stačí nabídnout jednou
                continue
            seen_show.add(r["show_id"])
        sg = suggestions_for(db, r["id"])
        if sg:
            out.append((r, sg))
    return out


def label(c):
    t = c.get("title") or "?"
    if c.get("year"):
        t += f" ({c['year']})"
    if c.get("original") and c["original"] != c.get("title"):
        t += f" – {c['original']}"
    t += "  · seriál" if c.get("kind") == "tv" else ""
    return f"{t}   [{int(round(c.get('sim', 0) * 100))} %]"


class SuggestDialog(QDialog):
    """self.result = [(media_row, kind, tmdb_id, title)]"""

    def __init__(self, db, parent=None):
        super().__init__(parent)
        self.db = db
        self.result = []
        self.setWindowTitle("Návrhy shod")
        self.resize(980, 600)
        v = QVBoxLayout(self)
        t = QLabel("Nejpravděpodobnější tituly pro soubory, které se nepodařilo rozpoznat s jistotou")
        t.setStyleSheet("font-size: 14pt; font-weight: 700;")
        v.addWidget(t)
        s = QLabel("Zaškrtnuté se přiřadí podle zvolené možnosti. Jinou možnost vyberete v rozbalovacím seznamu, "
                   "úplně jiný titul přes pravé tlačítko → Opravit shodu.")
        s.setProperty("role", "muted")
        s.setWordWrap(True)
        v.addWidget(s)
        self.rows = pending(db)
        self.tab = QTableWidget(len(self.rows), 2)
        self.tab.setHorizontalHeaderLabels(["Soubor", "Nejpravděpodobnější titul"])
        self.tab.verticalHeader().hide()
        self.tab.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tab.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.checks, self.combos = [], []
        for i, (r, sg) in enumerate(self.rows):
            name = posixpath.basename(r["rel_path"])
            if r["kind"] == "episode":
                name = f"{r['title_guess'] or name}  (seriál)"
            cb = QCheckBox(name)
            cb.setToolTip(r["rel_path"])
            cb.setChecked(sg[0].get("sim", 0) >= 0.62)
            cb.toggled.connect(self._count)
            self.tab.setCellWidget(i, 0, cb)
            co = QComboBox()
            for c in sg:
                co.addItem(label(c), c)
            co.currentIndexChanged.connect(lambda _i, cb=cb: cb.setChecked(True))
            self.tab.setCellWidget(i, 1, co)
            self.tab.setRowHeight(i, 40)
            self.checks.append(cb)
            self.combos.append(co)
        v.addWidget(self.tab, 1)
        if not self.rows:
            e = QLabel("Žádné návrhy – všechno je rozpoznané, nebo se zatím nic podobného nenašlo.\n"
                       "(Návrhy vzniknou při skenování knihovny.)")
            e.setAlignment(Qt.AlignmentFlag.AlignCenter)
            v.addWidget(e)
        h = QHBoxLayout()
        for text, val in (("Označit vše", True), ("Odznačit vše", False)):
            b = QPushButton(text)
            b.clicked.connect(lambda _c, val=val: [c.setChecked(val) for c in self.checks])
            h.addWidget(b)
        h.addStretch()
        b = QPushButton("Zavřít")
        b.clicked.connect(self.reject)
        h.addWidget(b)
        self.b_ok = QPushButton()
        self.b_ok.setObjectName("primary")
        self.b_ok.clicked.connect(self._ok)
        h.addWidget(self.b_ok)
        v.addLayout(h)
        self._count()

    def _count(self):
        n = sum(c.isChecked() for c in self.checks)
        self.b_ok.setText(f"Použít označené ({n})")
        self.b_ok.setEnabled(n > 0)

    def _ok(self):
        for (r, _sg), cb, co in zip(self.rows, self.checks, self.combos):
            if cb.isChecked():
                c = co.currentData()
                self.result.append((r, c["kind"], c["id"], c["title"]))
        self.accept()
