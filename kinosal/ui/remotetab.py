"""Nastavení → Mimo domov: role počítače (klient / server), účty pCloud / OneDrive a co je v cloudu."""
import threading
import time

from PyQt6.QtCore import QObject, Qt, pyqtSignal
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                             QPushButton, QRadioButton, QSpinBox, QVBoxLayout, QWidget)

from .. import autostart, cloud
from ..server import core

STATES = {"waiting": "čeká", "transcoding": "převádí se", "uploading": "nahrává se", "ready": "připraveno",
          "error": "chyba"}


def describe(s):
    t = f"{s.get('title', '?')}  –  {STATES.get(s.get('state'), s.get('state'))}"
    if s.get("state") in ("uploading", "transcoding"):
        t += f" {int(float(s.get('progress') or 0) * 100)} %"
        if s.get("eta"):
            t += f", zbývá asi {max(1, int(s['eta'] / 60))} min"
    if s.get("state") == "error":
        t += f": {s.get('error', '')}"
    if s.get("size"):
        t += f"  ·  {s['size'] / 1024 ** 3:.2f} GB"
    if s.get("created"):
        t += "  ·  " + time.strftime("%d.%m. %H:%M", time.localtime(float(s["created"])))
    return t


class _Sig(QObject):
    items = pyqtSignal(object, object, object)
    encoder = pyqtSignal(object)


class RemoteTab(QWidget):
    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings, self.cfg = settings, core.AppConfig(settings)
        self.sig = _Sig(self)
        self.sig.items.connect(self._show_items)
        self.sig.encoder.connect(lambda e: self.enc.setText(
            f"Kodér: {e[1]}" if e else "Převod není k dispozici – chybí program ffmpeg."))
        v = QVBoxLayout(self)
        self.server_name = None
        h = QHBoxLayout()
        h.addWidget(QLabel("<b>Tento počítač je:</b>"))
        self.client = QRadioButton("Klient – přehrává")
        self.on = QRadioButton("Server – i nahrává do cloudu  ")
        (self.on if self.cfg["enabled"] else self.client).setChecked(True)
        h.addWidget(self.client)
        h.addWidget(self.on)
        h.addStretch()
        v.addLayout(h)
        t = QLabel("Doma se videa přehrávají přímo ze sítě. Mimo domov (notebook, mobil) vyberete film, server ho nahraje "
                   "do vašeho cloudu a odtud se přehraje. Na všech zařízeních se přihlaste ke stejnému účtu. "
                   "Server je v domácnosti jen jeden a musí být zapnutý, Kinosál na něm stačí v oznamovací oblasti.")
        t.setWordWrap(True)
        t.setProperty("role", "muted")
        v.addWidget(t)
        self.who = QLabel()
        v.addWidget(self.who)
        h = QHBoxLayout()
        self.where = QLabel()
        self.where.setWordWrap(True)
        h.addWidget(QLabel("<b>Data Kinosálu:</b>"))
        h.addWidget(self.where, 1)
        b = QPushButton("Změnit cloud nebo složku…")
        b.clicked.connect(self._place)
        h.addWidget(b)
        v.addLayout(h)
        self.acc = {}
        for kind, name in (("pcloud", "pCloud"), ("onedrive", "OneDrive")):
            h = QHBoxLayout()
            lab, b = QLabel(), QPushButton()
            b.clicked.connect(lambda _c, k=kind: self._account(k))
            h.addWidget(QLabel(f"<b>{name}</b>"))
            h.addWidget(lab, 1)
            h.addWidget(b)
            v.addLayout(h)
            self.acc[kind] = (lab, b)
        h = QHBoxLayout()
        self.default = QComboBox()
        for k, n in (("ask", "vždy se zeptat"), ("pcloud", "pCloud"), ("onedrive", "OneDrive"), ("space", "kde je víc místa")):
            self.default.addItem(n, k)
        self.default.setCurrentIndex(max(0, self.default.findData(self.cfg["default_cloud"])))
        self.default.setToolTip("S vybraným cloudem se video začne nahrávat hned, bez dalšího potvrzování.")
        h.addWidget(QLabel("Výchozí cloud"))
        h.addWidget(self.default)
        h.addStretch()
        v.addLayout(h)
        self.pre = QCheckBox("Při sledování seriálu přes cloud připravovat rovnou i další díl")
        self.pre.setChecked(bool(self.cfg["prefetch"]))
        v.addWidget(self.pre)
        outer = v
        self.box = QWidget()
        v = QVBoxLayout(self.box)
        v.setContentsMargins(0, 0, 0, 0)
        outer.addWidget(self.box)
        self.on.toggled.connect(self._role)
        self.auto = QCheckBox("Spouštět Kinosál po přihlášení do počítače (schovaný v oznamovací oblasti)")
        self.auto.setChecked(autostart.enabled())
        v.addWidget(self.auto)
        h = QHBoxLayout()
        self.days = QSpinBox()
        self.days.setRange(1, 90)
        self.days.setValue(int(self.cfg["keep_days"]))
        self.days.setSuffix(" dnech")
        self.gb = QSpinBox()
        self.gb.setRange(0, 2000)
        self.gb.setSpecialValueText("bez omezení")
        self.gb.setSuffix(" GB")
        self.gb.setValue(int(self.cfg["max_gb"]))
        for w in (QLabel("Mazat z cloudu po"), self.days, QLabel("Nejvýš v cloudu"), self.gb):
            h.addWidget(w)
        h.addStretch()
        v.addLayout(h)
        h = QHBoxLayout()
        self.tr = QCheckBox("Před odesláním zmenšit na")
        self.tr.setChecked(bool(self.cfg["transcode"]))
        self.height_ = QComboBox()
        for n in (480, 720, 1080):
            self.height_.addItem(f"{n}p", n)
        self.height_.setCurrentIndex(max(0, self.height_.findData(int(self.cfg["tr_height"]))))
        self.kbps = QSpinBox()
        self.kbps.setRange(300, 20000)
        self.kbps.setSingleStep(100)
        self.kbps.setSuffix(" kb/s")
        self.kbps.setValue(int(self.cfg["tr_kbps"]))
        self.enc = QLabel("Zjišťuji kodér…")
        self.enc.setProperty("role", "muted")
        for w in (self.tr, self.height_, self.kbps, self.enc):
            h.addWidget(w)
        h.addStretch()
        v.addLayout(h)
        v = outer
        h = QHBoxLayout()
        h.addWidget(QLabel("<b>V cloudu</b>"), 1)
        for text, fn in (("Obnovit", self.refresh), ("Smazat vybrané", self._delete), ("Smazat vše", self._delete_all)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            h.addWidget(b)
        v.addLayout(h)
        self.list = QListWidget()
        self.list.setObjectName("Panel")
        self.list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self.list.setMinimumHeight(110)
        v.addWidget(self.list, 1)
        self._accounts()
        self.box.setVisible(self.on.isChecked())
        self.refresh()
        sig, cfg = self.sig, self.cfg
        threading.Thread(target=lambda: self._emit(sig.encoder, core.detect_encoder(core.ffmpeg_path(cfg))),
                         daemon=True).start()

    def _role(self, server):
        if server and self.server_name:
            if QMessageBox.question(self, "Server", f"Serverem už je počítač „{self.server_name}“. Chcete ho nahradit "
                                    "tímto? Původní se sám přepne na klienta.") != QMessageBox.StandardButton.Yes:
                self.client.setChecked(True)
                return
        self.box.setVisible(server)

    @staticmethod
    def _emit(signal, *a):
        try:
            signal.emit(*a)
        except RuntimeError:            # okno se mezitím zavřelo
            pass

    def _find(self, kind):
        return next((a for a in self.cfg["clouds"] if a.get("type") == kind), None)

    def _accounts(self):
        for kind, (lab, b) in self.acc.items():
            a = self._find(kind)
            lab.setText(a.get("user") or "připojeno" if a else "nepřihlášeno")
            b.setText("Odhlásit" if a else "Přihlásit")
            if a:
                lab.setText(f"{lab.text()}  ·  složka {cloud.folder_label(a)}")
        from .. import sync
        self.where.setText(sync.target_label(sync.target_cfg(self.settings)))

    def reload(self):
        """Umístění se změnilo (tady nebo na kartě Metadata)."""
        self.default.setCurrentIndex(max(0, self.default.findData(self.cfg["default_cloud"])))
        self._accounts()
        self.refresh()

    def _place(self):
        """Jedna volba na všechno: cloud → přihlášení → složka (databáze, metadata i videa na cestu)."""
        dlg = self.window()
        if hasattr(dlg, "_pick_sync"):
            dlg._pick_sync()

    def _account(self, kind):
        a = self._find(kind)
        if a:
            loc = self.settings.get("sync_location") or {}
            if loc.get("account") == a["id"]:
                if QMessageBox.question(self, "Odhlášení", "Na tomto účtu jsou data Kinosálu. Odhlásit půjde, až je přesunete jinam "
                                        "(Změnit cloud nebo složku…).\n\nChcete se k účtu jen znovu přihlásit?"
                                        ) == QMessageBox.StandardButton.Yes:
                    from .clouddlg import relogin
                    if relogin(a, self.settings, self):
                        self.reload()
                return
            self.settings["clouds"] = [x for x in self.cfg["clouds"] if x["id"] != a["id"]]
            self.settings.save()
        else:
            from .clouddlg import account, place
            new = account(self.settings, kind, self)
            if new:
                new.pop("_new", None)
                place(new, self.settings, self, ask=False)
                dlg = self.window()
                if (self.settings.get("sync_location") or {}).get("kind") != "cloud" and QMessageBox.question(
                        self, "Data Kinosálu", "Ukládat do stejné složky i databázi, metadata a nastavení? Budou se slaďovat i "
                        "mimo domov.") == QMessageBox.StandardButton.Yes and hasattr(dlg.parent(), "use_cloud"):
                    dlg.parent().use_cloud(new)
                    self.reload()
        self._accounts()
        self.refresh()

    def _bg(self, job=None):
        sig, cfg = self.sig, self.cfg

        def run():
            out, err, who, failed = [], None, None, None
            srv = core.Server(cfg)
            try:
                if job:
                    job(srv)
            except Exception as e:
                err = failed = str(e)
            for a in list(cfg["clouds"]):
                try:
                    r = srv.registered(a)
                    if r and r.get("id") != srv.worker:
                        who = r.get("name") or "jiný počítač"
                    out += [(a, s) for s in srv.items(a)]
                except Exception as e:
                    err = f"{cloud.label(a)}: {e}"
            self._emit(sig.items, out, failed or err, who)
        self.list.clear()
        self.list.addItem("Načítám…")
        threading.Thread(target=run, daemon=True).start()

    def refresh(self, *_a):
        if self.cfg["clouds"]:
            self._bg()
        else:
            self.list.clear()

    def _show_items(self, items, err, who):
        self.server_name = who
        self._accounts()
        self.who.setText(f"Serverem je teď počítač: <b>{who}</b>" if who else "")
        self.list.clear()
        for a, s in items:
            it = QListWidgetItem(describe(s) + f"  ·  {'pCloud' if a['type'] == 'pcloud' else 'OneDrive'}")
            it.setData(Qt.ItemDataRole.UserRole, (a, s["id"]))
            self.list.addItem(it)
        if err:
            self.list.addItem("⚠ " + err)
        elif not items:
            self.list.addItem("Nic tu není.")

    def _delete(self, *_a, items=None):
        picks = [i.data(Qt.ItemDataRole.UserRole) for i in (items if items is not None else self.list.selectedItems())]
        picks = [p for p in picks if p]
        if picks:
            self._bg(lambda srv: [srv.delete(a, rid) for a, rid in picks])

    def _delete_all(self, *_a):
        items = [self.list.item(i) for i in range(self.list.count())]
        if any(i.data(Qt.ItemDataRole.UserRole) for i in items) and QMessageBox.question(
                self, "Smazat vše", "Smazat z cloudu všechna videa nahraná Kinosálem? Originály doma zůstanou."
        ) == QMessageBox.StandardButton.Yes:
            self._delete(items=items)

    def save(self):
        c = self.cfg
        if self.on.isChecked() and not c["enabled"]:
            c["claim"] = [a["id"] for a in c["clouds"]]          # právě označen jako server → převzít roli
        c["enabled"], c["keep_days"], c["max_gb"] = self.on.isChecked(), self.days.value(), self.gb.value()
        c["default_cloud"] = self.default.currentData()
        c["prefetch"] = self.pre.isChecked()
        c["transcode"], c["tr_height"], c["tr_kbps"] = self.tr.isChecked(), self.height_.currentData(), self.kbps.value()
        if self.auto.isChecked() != autostart.enabled():
            try:
                autostart.set_enabled(self.auto.isChecked())
            except OSError as e:
                QMessageBox.warning(self, "Spouštění po přihlášení", str(e))
