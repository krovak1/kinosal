"""Přihlášení k pCloudu / OneDrivu a výběr, kam ukládat databázi Kinosálu (NAS, pCloud, OneDrive)."""
import logging
import threading

from PyQt6.QtCore import QObject, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import (QApplication, QDialog, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QMessageBox,
                             QProgressDialog, QPushButton, QVBoxLayout)

from .. import cloud
from ..player_extras import run_bg

log = logging.getLogger("kinosal.cloud")


class _Bridge(QObject):
    done = pyqtSignal(object, object)
    url = pyqtSignal(str)


def login(kind, parent=None):
    """Přihlášení v prohlížeči (běží na pozadí, okno s Zrušit). → účet dict nebo None."""
    br = _Bridge()
    cancel = threading.Event()
    result = {}
    dlg = QProgressDialog(f"Přihlaste se v prohlížeči k {'pCloudu' if kind == 'pcloud' else 'OneDrivu'}…\n"
                          "Po přihlášení se Kinosál připojí sám.", "Zrušit", 0, 0, parent)
    dlg.setWindowTitle("Přihlášení")
    dlg.setWindowModality(Qt.WindowModality.WindowModal)
    dlg.setMinimumDuration(0)
    br.url.connect(lambda u: QDesktopServices.openUrl(QUrl(u)))

    def finished(acc, err):
        result["acc"], result["err"] = acc, err
        dlg.blockSignals(True)          # zavření okna samo hlásí „canceled“ – chyba by se pak neukázala
        dlg.done(0)
    br.done.connect(finished)
    user_cancel = []
    dlg.canceled.connect(lambda: (user_cancel.append(1), cancel.set()))

    def run():
        try:
            fn = cloud.login_pcloud if kind == "pcloud" else cloud.login_onedrive
            br.done.emit(fn(br.url.emit, cancel), None)
        except Exception as e:
            log.warning("přihlášení %s: %s: %s", kind, type(e).__name__, e)
            br.done.emit(None, e)
    threading.Thread(target=run, daemon=True).start()
    dlg.exec()
    cancel.set()
    if result.get("err") and not user_cancel:
        QMessageBox.warning(parent, "Přihlášení", f"Přihlášení se nepovedlo:\n{result['err']}")
    return result.get("acc")


def account(settings, kind, parent=None, fresh=False):
    """Uložený účet daného druhu, jinak přihlásit a uložit."""
    accs = settings.get("clouds") or []
    acc = next((a for a in accs if a.get("type") == kind), None)
    if acc and not fresh:
        return acc
    acc = login(kind, parent)
    if acc:
        accs = [a for a in accs if a.get("type") != kind] + [acc]
        settings["clouds"] = accs
        settings.save()
        first_folder(acc, settings, parent)
    return acc


class FolderDialog(QDialog):
    """Výběr složky v pCloudu klikáním (jako v AudioForge). Výsledek v self.path."""

    def __init__(self, acc, settings, parent=None):
        super().__init__(parent)
        self.c = cloud.make(acc, settings.save)
        self.path, self.gen, self.fresh = "", 0, set()
        self.setWindowTitle("Složka v pCloudu")
        self.resize(500, 480)
        v = QVBoxLayout(self)
        t = QLabel("<b>Kam v pCloudu ukládat videa a databázi?</b>")
        t.setStyleSheet("font-size: 13pt;")
        v.addWidget(t)
        h = QHBoxLayout()
        self.b_up = QPushButton("↑  O složku výš")
        self.b_up.clicked.connect(lambda: self.go(self.path.rpartition("/")[0]))
        self.where = QLabel()
        self.where.setTextFormat(Qt.TextFormat.PlainText)
        h.addWidget(self.b_up)
        h.addWidget(self.where, 1)
        v.addLayout(h)
        self.ls = QListWidget()
        self.ls.setObjectName("Panel")
        self.ls.itemDoubleClicked.connect(self._open)
        v.addWidget(self.ls, 1)
        self.info = QLabel()
        self.info.setWordWrap(True)
        v.addWidget(self.info)
        h = QHBoxLayout()
        b = QPushButton("Nová složka…")
        b.clicked.connect(self._new)
        h.addWidget(b)
        h.addStretch()
        b = QPushButton("Zrušit")
        b.clicked.connect(self.reject)
        h.addWidget(b)
        self.b_ok = QPushButton("Vybrat tuto složku")
        self.b_ok.setObjectName("primary")
        self.b_ok.clicked.connect(self.accept)
        h.addWidget(self.b_ok)
        v.addLayout(h)
        self.go("")

    @property
    def target(self):
        return cloud.target_folder(self.path)

    def go(self, path):
        self.path = path
        self.gen += 1
        gen = self.gen
        self.where.setText("pCloud / " + path.replace("/", " / "))
        self.b_up.setEnabled(bool(path))
        self.info.setText(f"Dvojklikem složku otevřete.\nKinosál se uloží do: {self.target}")
        self.ls.clear()
        if path in self.fresh:                    # vznikne až při použití
            return
        self.ls.addItem("Načítám…")

        def done(names, err):
            try:
                if gen != self.gen:
                    return
                self.ls.clear()
            except RuntimeError:                  # okno je už zavřené
                return
            if err:
                self.ls.addItem(f"⚠ {err}")
            for n in names or []:
                it = QListWidgetItem("📁  " + n)
                it.setData(Qt.ItemDataRole.UserRole, n)
                self.ls.addItem(it)
        run_bg(lambda: self.c.folders(path), done)

    def _open(self, it):
        n = it.data(Qt.ItemDataRole.UserRole)
        if n:
            self.go(f"{self.path}/{n}".strip("/"))

    def _new(self):
        n, ok = QInputDialog.getText(self, "Nová složka", "Název složky:")
        n = n.replace("/", " ").replace("\\", " ").strip(" .")
        if ok and n:
            p = f"{self.path}/{n}".strip("/")
            if not self.ls.findItems("📁  " + n, Qt.MatchFlag.MatchExactly):
                self.fresh.add(p)
            self.go(p)


def first_folder(acc, settings, parent=None):
    """Po prvním připojení pCloudu nechá vybrat složku. Když už tam Kinosál je (z jiného zařízení), použije ji."""
    if acc.get("type") != "pcloud":
        return
    c = cloud.make(acc, settings.save)
    QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
    try:
        ready = c.set_up()
    except cloud.CloudError as e:
        log.info("složka: %s", e)
        return
    finally:
        QApplication.restoreOverrideCursor()
    if ready:
        return
    d = FolderDialog(acc, settings, parent)
    if d.exec():
        try:
            c.move_root(d.target)
        except cloud.CloudError as e:
            QMessageBox.warning(parent, "Složka v pCloudu", str(e))
        settings.save()


class ChooseDbDialog(QDialog):
    """Kam ukládat databázi Kinosálu: složka na NASu, pCloud, nebo OneDrive (jako v AudioForge)."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.choice = None
        self.setWindowTitle("Kam ukládat databázi")
        self.resize(520, 330)
        v = QVBoxLayout(self)
        t = QLabel("<b>Kam ukládat databázi Kinosálu?</b>")
        t.setStyleSheet("font-size: 14pt;")
        v.addWidget(t)
        s = QLabel("Rozkoukané, zhlédnuté, rozpoznané filmy, metadata, obrázky a nastavení. Na všech zařízeních "
                   "(PC, Android) vyberte totéž. V pCloudu nebo na OneDrivu se rozkoukané synchronizuje i mimo domov.")
        s.setWordWrap(True)
        s.setProperty("role", "muted")
        v.addWidget(s)
        for kind, text in (("nas", "🖧   Složka na NASu / sdílená složka v síti"),
                           ("pcloud", "☁   pCloud"), ("onedrive", "☁   OneDrive")):
            b = QPushButton(text)
            b.setMinimumHeight(44)
            b.setStyleSheet("text-align: left; padding-left: 14px; font-size: 11pt;")
            b.clicked.connect(lambda _c, k=kind: self._pick(k))
            v.addWidget(b)
        v.addStretch()
        c = QPushButton("Zrušit")
        c.clicked.connect(self.reject)
        v.addWidget(c, 0, Qt.AlignmentFlag.AlignRight)

    def _pick(self, kind):
        if kind == "nas":
            self.choice = "nas"
            self.accept()
            return
        acc = account(self.settings, kind, self)
        if acc:
            self.choice = {"kind": "cloud", "account": acc["id"], "path": ""}
            self.accept()
