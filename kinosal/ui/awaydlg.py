"""Přehrávání mimo domov: hlídání požadavků na pozadí a okno s průběhem nahrávání do cloudu."""
import logging
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QHBoxLayout, QLabel, QProgressBar, QPushButton, QVBoxLayout

from .. import away, cloud
from ..player_extras import run_bg

log = logging.getLogger("kinosal.away")
NAMES = {"pcloud": "pCloud", "onedrive": "OneDrive"}


def progress_text(st, since):
    """(text, procenta nebo None) pro zobrazení stavu."""
    if not st:
        if time.time() - since > away.QUIET_S:
            return ("Server doma zatím neodpovídá. Je zapnutý, běží na něm Kinosál v roli Server a je přihlášený "
                    "ke stejnému účtu? Požadavek na něj počká.", None)
        return "Požadavek odeslán, čekám na server doma…", None
    s, p = st.get("state"), float(st.get("progress") or 0)
    if s == "waiting":
        return "Server o filmu ví, čeká ve frontě za jiným videem.", None
    if s == "transcoding":
        return "Server video zmenšuje…", p
    if s == "uploading":
        t = "Server nahrává video do cloudu…"
        if st.get("total"):
            t += f"  {st.get('bytes', 0) / 1024 ** 3:.2f} z {st['total'] / 1024 ** 3:.2f} GB"
        if st.get("eta"):
            t += f", zbývá asi {max(1, round(st['eta'] / 60))} min"
        return t, p
    if s == "error":
        return "Nepovedlo se: " + str(st.get("error") or "neznámá chyba"), None
    return "Připraveno.", 1.0


class Watcher(QObject):
    """Sleduje rozdělané požadavky tohoto počítače, i když je okno s průběhem zavřené."""
    changed = pyqtSignal(str, object)        # id, stav
    ready = pyqtSignal(object)               # {"rid","acc","media_id","title","pos","st","quiet"}

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        self.settings = settings
        self.jobs = {}
        self._busy = False
        self.t = QTimer(self)
        self.t.setInterval(3000)
        self.t.timeout.connect(self._tick)

    def client(self, acc):
        return cloud.make(acc, self.settings.save)

    def add(self, rid, acc, media_id, title, pos, st=None, quiet=False):
        self.jobs[rid] = {"rid": rid, "acc": acc, "media_id": media_id, "title": title, "pos": pos, "st": st,
                          "quiet": quiet, "since": time.time()}
        self.t.start()
        return self.jobs[rid]

    def drop(self, rid):
        self.jobs.pop(rid, None)
        if not self.jobs:
            self.t.stop()

    def _tick(self):
        if self._busy or not self.jobs:
            return
        self._busy = True
        jobs = list(self.jobs.values())

        def work():
            out = {}
            for j in jobs:
                try:
                    out[j["rid"]] = away.status(self.client(j["acc"]), j["rid"])
                except Exception as e:                  # bez signálu se prostě zkouší dál
                    log.info("stav %s: %s", j["rid"], e)
            return out

        def done(res, _err):
            self._busy = False
            for rid, st in (res or {}).items():
                j = self.jobs.get(rid)
                if not j:
                    continue
                j["st"] = st
                self.changed.emit(rid, st)
                if st and st.get("state") in ("ready", "error"):
                    self.drop(rid)
                    if st["state"] == "ready":
                        self.ready.emit(j)
        run_bg(work, done)


class AwayDialog(QDialog):
    """Film mimo domov: vybrat cloud, sledovat nahrávání, přehrát. Zavřít jde kdykoli, hlídá se to dál."""
    play = pyqtSignal(object, object)        # účet, stav
    direct = pyqtSignal()

    def __init__(self, watcher, accounts, media_id, title, ref, pos, parent=None, prepare=False):
        super().__init__(parent)
        self.w, self.accounts, self.media_id, self.title_, self.ref, self.pos = watcher, accounts, media_id, title, ref, pos
        self.job = None
        self.found = None
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setWindowTitle("Přehrát přes cloud")
        self.setMinimumWidth(500)
        v = QVBoxLayout(self)
        t = QLabel(title)
        t.setWordWrap(True)
        t.setTextFormat(Qt.TextFormat.PlainText)
        t.setStyleSheet("font-size: 14pt; font-weight: bold;")
        v.addWidget(t)
        self.info = QLabel("Zjišťuji, jestli už video v cloudu je…")
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(56)
        v.addWidget(self.info)
        self.bar = QProgressBar()
        self.bar.setRange(0, 0)
        v.addWidget(self.bar)
        h = QHBoxLayout()
        self.b_direct = QPushButton("Zkusit přímo ze sítě")
        self.b_direct.setVisible(not prepare)
        self.b_direct.clicked.connect(lambda: (self.direct.emit(), self.accept()))
        h.addWidget(self.b_direct)
        h.addStretch()
        self.pick = []
        for a in accounts:
            b = QPushButton(f"☁  Nahrát do {'pCloudu' if a['type'] == 'pcloud' else 'OneDrivu'}")
            b.clicked.connect(lambda _c, x=a: self._start(x))
            b.hide()
            h.addWidget(b)
            self.pick.append(b)
        self.b_play = QPushButton("▶  Přehrát")
        self.b_play.clicked.connect(self._play)
        self.b_cancel = QPushButton("Zrušit nahrávání")
        self.b_cancel.clicked.connect(self._cancel)
        self.b_hide = QPushButton("Zavřít")
        self.b_hide.clicked.connect(self.accept)
        for b in (self.b_play, self.b_cancel, self.b_hide):
            h.addWidget(b)
        self.b_play.hide()
        self.b_cancel.hide()
        v.addLayout(h)
        self.w.changed.connect(self._changed)
        self.t = QTimer(self)
        self.t.setInterval(5000)
        self.t.timeout.connect(self._show)
        self.t.start()
        self.prepare = prepare
        self._bg(self._find, self._found)

    def _bg(self, fn, cb):
        def safe(res, err):
            try:
                self.windowTitle()
            except RuntimeError:            # okno už je zavřené
                return
            cb(res, err)
        run_bg(fn, safe)

    def _find(self):
        best, errs = None, []
        for a in self.accounts:
            try:
                rid, st = away.find(self.w.client(a), self.ref)
            except Exception as e:
                errs.append(e)
                continue
            if rid and (not st or st.get("state") != "error") and not (best and best[2]):
                best = (a, rid, st)
                if st and st.get("state") == "ready":
                    break
        if errs and len(errs) == len(self.accounts):
            raise errs[0]
        if best is None:                 # nikde není → rovnou podle volby „Výchozí cloud“
            mode = (self.w.settings.get("remote") or {}).get("default_cloud", "ask")
            return ("auto", away.pick(mode, self.accounts, self.w.client))
        return best

    def _found(self, res, err):
        if err:
            self.bar.hide()
            self.info.setText(f"Ke cloudu se teď nedá připojit ({err}).")
            return
        if res and res[0] == "auto":
            if res[1]:
                self._start(res[1])
                return
            res = None
        if res:
            a, rid, st = res
            if st and st.get("state") == "ready":
                self.found = (a, st, rid)
                if self.prepare:
                    self._show()
                else:
                    self._play()
                return
            if rid.startswith("z") and not st:       # dosud jen předpříprava → přednostně
                self._start(a)
                return
            self.job = self.w.jobs.get(rid) or self.w.add(rid, a, self.media_id, self.title_, self.pos, st)
            self.job["quiet"] = False
            self._show()
            return
        self.bar.hide()
        head = "" if self.prepare else "Domácí server odsud není vidět. "
        self.info.setText(head + "Počítač doma video nahraje do cloudu a odtud se přehraje. Než se nahraje, chvíli to "
                          "trvá, podle rychlosti připojení doma.")
        for b in self.pick:
            b.show()

    def _start(self, acc):
        for b in self.pick:
            b.hide()
        self.bar.setRange(0, 0)
        self.bar.show()
        self.info.setText("Posílám požadavek…")

        def done(res, err):
            if err:
                self.bar.hide()
                self.info.setText(f"Požadavek se nepodařilo odeslat ({err}).")
                for b in self.pick:
                    b.show()
                return
            rid, st = res
            self.job = self.w.add(rid, acc, self.media_id, self.title_, self.pos, st)
            self._show()
        self._bg(lambda: away.ensure(self.w.client(acc), self.ref, self.title_), done)

    def _changed(self, rid, st):
        if not self.job or rid != self.job["rid"]:
            return
        self.job["st"] = st
        if st and st.get("state") == "ready":
            self.found = (self.job["acc"], st, rid)
        self._show()

    def _show(self):
        if not self.job and not self.found:
            return
        st = self.found[1] if self.found else self.job["st"]
        text, p = progress_text(st, self.job["since"] if self.job else 0)
        self.info.setText(text)
        state = (st or {}).get("state")
        self.bar.setVisible(state != "error")
        if p is None:
            self.bar.setRange(0, 0)
        else:
            self.bar.setRange(0, 1000)
            self.bar.setValue(int(p * 1000))
        self.b_play.setVisible(state == "ready")
        self.b_cancel.setVisible(state != "error")
        self.b_cancel.setText("Smazat z cloudu" if state == "ready" else "Zrušit nahrávání")
        self.b_direct.setVisible(self.b_direct.isVisible() and state != "ready")
        if state == "error":
            for b in self.pick:
                b.show()

    def _play(self):
        if self.found:
            self.play.emit(self.found[0], self.found[1])
            self.accept()

    def _cancel(self):
        a, rid = (self.found[0], self.found[2]) if self.found else (self.job["acc"], self.job["rid"])
        self.w.drop(rid)
        c = self.w.client(a)
        run_bg(lambda: away.delete(c, rid), lambda _r, e: e and log.warning("zrušení: %s", e))
        self.accept()
