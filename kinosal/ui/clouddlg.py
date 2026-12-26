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
        acc["_new"] = True                  # jen do prvního výběru složky, neukládá se
    return acc


class FolderDialog(QDialog):
    """Výběr složky v pCloudu / na OneDrivu klikáním (jako v AudioForge). Výsledek v self.target."""

    def __init__(self, acc, settings, parent=None, current=None):
        super().__init__(parent)
        self.c, self.current = cloud.make(acc, settings.save), current
        self.name = "pCloud" if acc["type"] == "pcloud" else "OneDrive"
        self.path, self.gen, self.fresh = "", 0, set()
        self.setWindowTitle(f"Složka: {self.name}")
        self.resize(500, 480)
        v = QVBoxLayout(self)
        t = QLabel("<b>Kam ukládat data Kinosálu?</b>")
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
        self.go(current or "")

    @property
    def target(self):
        return self.path if self.path and self.path == self.current else cloud.target_folder(self.path)

    def go(self, path):
        self.path = path
        self.gen += 1
        gen = self.gen
        self.where.setText(self.name + " / " + path.replace("/", " / "))
        self.b_up.setEnabled(bool(path))
        self.info.setText("Dvojklikem složku otevřete.\n" + (f"Tady data Kinosálu jsou: {path}" if path and path == self.current else
                                                                   f"Databáze, metadata i videa na cestu se uloží do: {self.target}"))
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


def wait(fn, parent=None, text="Pracuji…"):
    """Spustí fn na pozadí a počká s okénkem; vrátí výsledek, nebo vyhodí chybu."""
    d = QProgressDialog(text, None, 0, 0, parent)
    d.setWindowTitle("Kinosál")
    d.setWindowModality(Qt.WindowModality.WindowModal)
    d.setMinimumDuration(300)
    out = {}
    run_bg(fn, lambda res, err: out.update(res=res, err=err))
    while not out:                       # okénko se dá zavřít klávesou Esc, práce ale musí doběhnout
        QApplication.processEvents()
        threading.Event().wait(0.02)
    d.blockSignals(True)
    d.done(0)
    if out["err"]:
        raise out["err"] if isinstance(out["err"], Exception) else cloud.CloudError(str(out["err"]))
    return out["res"]


def relogin(acc, settings, parent=None):
    """Nové přihlášení k témuž účtu: id zůstane, takže umístění databáze i role serveru platí dál."""
    got = login(acc["type"], parent)
    if not got:
        return False
    keep = acc.get("folder")
    acc.update({k: v for k, v in got.items() if k != "id"})
    if keep and "folder" not in got:
        acc["folder"] = keep
    settings.save()
    return True


def _uploading(c):
    """Nahrává se právě nějaké video? (to by přesun složky rozbil)"""
    import json
    try:
        names = [n for n, d, *_ in c.list_dir("na-cestu/stav") if not d]
        return any(json.loads(c.read(f"na-cestu/stav/{n}")).get("state") in ("uploading", "transcoding", "waiting") for n in names)
    except (cloud.Missing, ValueError):
        return False


def place(acc, settings, parent=None, ask=True):
    """Jedna složka na všechno (databáze, metadata, videa na cestu). ask=False: když už v cloudu složka Kinosálu je
    (z jiného zařízení), použije se bez ptaní. → True, když je hotovo; False = zrušeno."""
    c = cloud.make(acc, settings.save)
    try:
        ready = wait(c.set_up, parent, "Hledám složku Kinosálu…")
        if ready and not ask:
            return True
        d = FolderDialog(acc, settings, parent, c.folder if ready and c.folder else None)
        if not d.exec():
            return False
        if ready and d.target == c.folder:
            return True
        if acc["type"] == "onedrive" and not acc.get("wide"):
            if QMessageBox.question(parent, "OneDrive", "Aby Kinosál směl zapisovat do vybrané složky, je potřeba se k OneDrivu "
                                    "jednou znovu přihlásit a potvrdit to. Pokračovat?") != QMessageBox.StandardButton.Yes:
                return False
            if not relogin(acc, settings, parent):
                return False
            c = cloud.make(acc, settings.save)

        def move():
            if ready and _uploading(c):
                raise cloud.CloudError("Právě se nahrává video. Složku změňte, až bude hotové.")
            c.move_root(d.target)
        wait(move, parent, "Přesouvám data Kinosálu…")
        settings.save()
        return True
    except cloud.CloudError as e:
        QMessageBox.warning(parent, "Složka v cloudu", str(e))
        return False


class ChooseDbDialog(QDialog):
    """Kam ukládat data Kinosálu: pCloud, OneDrive, nebo složka na NASu. Vybere se cloud a pak složka, platí pro všechno."""

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.choice = None
        self.setWindowTitle("Kam ukládat data Kinosálu")
        self.resize(520, 330)
        v = QVBoxLayout(self)
        t = QLabel("<b>Kam ukládat data Kinosálu?</b>")
        t.setStyleSheet("font-size: 14pt;")
        v.addWidget(t)
        s = QLabel("Rozkoukané, zhlédnuté, rozpoznané filmy, metadata, obrázky a nastavení. V pCloudu nebo na OneDrivu jsou "
                   "ve stejné složce i videa na cestu a všechno funguje i mimo domov. Na všech zařízeních (PC, Android) "
                   "vyberte totéž; složku v cloudu si další zařízení najdou sama.")
        s.setWordWrap(True)
        s.setProperty("role", "muted")
        v.addWidget(s)
        for kind, text in (("pcloud", "☁   pCloud"), ("onedrive", "☁   OneDrive"),
                           ("nas", "🖧   Složka na NASu (jen databáze, bez videí na cestu)")):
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
        if acc and place(acc, self.settings, self, ask=not acc.pop("_new", False)):
            self.choice = {"kind": "cloud", "account": acc["id"], "path": ""}
            self.accept()
