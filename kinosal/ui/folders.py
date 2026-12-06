"""Stránka „Složky“: procházení sdílených složek na serverech a přehrání videa přímo ze složky."""
import json
import posixpath

from PyQt6.QtCore import QCollator, QLocale, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton,
                             QVBoxLayout)

from ..config import SUB_EXT, VIDEO_EXT, fmt_time, human_size
from ..sources import make_source
from .dialogs import _Call
from .pages import Page, label


class FolderPage(Page):
    playPath = pyqtSignal(dict, str, int, float, list)     # zdroj, cesta, velikost, mtime, titulky

    def __init__(self, db, settings, parent=None):
        super().__init__(db, parent)
        self.settings = settings
        self.src = None            # konfigurace zdroje, None = seznam zdrojů
        self.path = ""
        self._entries = []
        self._coll = QCollator(QLocale(QLocale.Language.Czech, QLocale.Country.CzechRepublic))
        self._coll.setNumericMode(True)
        self._coll.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        v = QVBoxLayout(self)
        v.setContentsMargins(24, 16, 24, 0)
        top = QHBoxLayout()
        self.title = label("Složky", 20, True)
        top.addWidget(self.title)
        top.addSpacing(16)
        self.btn_up = QPushButton("↑  Nahoru")
        self.btn_up.clicked.connect(self.up)
        top.addWidget(self.btn_up)
        self.lb_path = label("", 11, color="muted")
        self.lb_path.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        top.addWidget(self.lb_path, 1)
        self.btn_reload = QPushButton("⟳")
        self.btn_reload.setToolTip("Obnovit")
        self.btn_reload.clicked.connect(self.refresh)
        top.addWidget(self.btn_reload)
        v.addLayout(top)
        self.list = QListWidget()
        self.list.setStyleSheet("QListWidget::item { padding: 8px 6px; border-radius: 6px; }")
        # jen „activated“ (dvojklik/Enter, příp. jednoklik dle systému) – dvojí napojení
        # spouštělo akci dvakrát a podruhé už s položkou smazanou předchozím obnovením
        self.list.itemActivated.connect(self._on_item)
        v.addWidget(self.list, 1)
        self.status = label("", 10, color="muted")
        v.addWidget(self.status)

    # ------------------------------------------------------------ navigace
    def up(self):
        if self.src is None:
            return False
        if self.path:
            self.path = posixpath.dirname(self.path)
        else:
            self.src = None
        self.refresh()
        return True

    def refresh(self):
        self.btn_up.setEnabled(self.src is not None)
        self.list.clear()
        if self.src is None:
            self.lb_path.setText("Zdroje")
            srcs = self.settings.sources()
            for s in srcs:
                where = s.get("folder") if s.get("type") == "local" else \
                    "smb://" + "/".join(x for x in (s.get("host"), s.get("share"), s.get("path")) if x)
                it = QListWidgetItem(f"🖧   {s.get('name')}\n       {where}")
                it.setData(Qt.ItemDataRole.UserRole, ("src", s["id"]))
                self.list.addItem(it)
            self.status.setText("" if srcs else "Nejdřív přidejte zdroj (Nastavení → Zdroje).")
            return
        name = self.src.get("name") or self.src.get("host")
        self.lb_path.setText("  ›  ".join([name] + [p for p in self.path.split("/") if p]))
        self.status.setText("Načítám…")
        src, path = dict(self.src), self.path
        token = object()
        self._token = token
        self._call = _Call(lambda: make_source(src).list_dir(path))
        self._call.result.connect(lambda res, err: self._listed(res, err) if self._token is token else None)
        self._call.start()

    def _listed(self, entries, err):
        self.list.clear()
        if err:
            self.status.setText(f"Složku nelze otevřít: {err}")
            return
        key = self._coll.sortKey
        dirs = sorted((e for e in entries if e[1] and not e[0].startswith((".", "@", "$"))), key=lambda e: key(e[0]))
        vids = sorted((e for e in entries if not e[1] and posixpath.splitext(e[0])[1].lower() in VIDEO_EXT),
                      key=lambda e: key(e[0]))
        subs = [e[0] for e in entries if not e[1] and posixpath.splitext(e[0])[1].lower() in SUB_EXT]
        for n, _, _, _ in dirs:
            it = QListWidgetItem(f"📁   {n}")
            it.setData(Qt.ItemDataRole.UserRole, ("dir", n))
            self.list.addItem(it)
        for n, _, size, mtime in vids:
            rel = posixpath.join(self.path, n) if self.path else n
            row = self.db.one("SELECT m.id, p.position, p.watched FROM media m LEFT JOIN progress p ON p.media_id=m.id "
                              "WHERE m.source_id=? AND m.rel_path=?", (self.src["id"], rel))
            state = ""
            if row and row["watched"]:
                state = "  ·  ✓ zhlédnuto"
            elif row and (row["position"] or 0) > 30:
                state = f"  ·  rozkoukáno {fmt_time(row['position'])}"
            stem = posixpath.splitext(n)[0].lower()
            my_subs = [posixpath.join(self.path, s) if self.path else s for s in subs
                       if s.lower().startswith(stem) or len(vids) == 1]
            it = QListWidgetItem(f"🎬   {n}\n       {human_size(size)}{state}")
            it.setData(Qt.ItemDataRole.UserRole, ("file", n, size, mtime, my_subs))
            self.list.addItem(it)
        self.status.setText(f"{len(dirs)} složek · {len(vids)} videí" if dirs or vids
                            else "Ve složce nejsou žádné podsložky ani videa.")

    def _on_item(self, item):
        if item is None:
            return
        try:
            d = item.data(Qt.ItemDataRole.UserRole)
        except RuntimeError:          # položka už byla smazána
            return
        if d:
            # navigace až po návratu ze signálu – refresh() maže položky seznamu
            QTimer.singleShot(0, lambda d=d: self._activate(d))

    def _activate(self, d):
        if not d:
            return
        if d[0] == "src":
            self.src = self.settings.source(d[1])
            self.path = ""
            self.refresh()
        elif d[0] == "dir":
            self.path = posixpath.join(self.path, d[1]) if self.path else d[1]
            self.refresh()
        elif d[0] == "file":
            _, n, size, mtime, subs = d
            rel = posixpath.join(self.path, n) if self.path else n
            self.playPath.emit(dict(self.src), rel, int(size), float(mtime), list(subs))


__all__ = ["FolderPage", "json"]
