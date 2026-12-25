"""Přihlášení k pCloudu / OneDrivu a výběr, kam ukládat databázi Kinosálu (NAS, pCloud, OneDrive)."""
import logging
import threading

from PyQt6.QtCore import QObject, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices
from PyQt6.QtWidgets import QDialog, QLabel, QMessageBox, QProgressDialog, QPushButton, QVBoxLayout

from .. import cloud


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
    return acc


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
