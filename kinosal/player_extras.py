"""Doplňky přehrávače: odpočet dalšího dílu, přeskočení úvodu, paměť zvuku/titulků u seriálu,
Možnosti přehrávání (rychlost, časovač, posuny, titulky, úvod), titulky z OpenSubtitles, přehrání v TV."""
import logging
import re
import threading
import time

from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
                             QListWidget, QListWidgetItem, QMessageBox, QPushButton, QSlider, QVBoxLayout)

from .config import fmt_time

log = logging.getLogger("kinosal.player")

INTRO_RE = re.compile(r"(?i)\b(intro|opening|op|úvod|uvod|znělka|znelka|titulky na začátku)\b")


# ======================================================================= odpočet dalšího dílu
class NextUpBox(QFrame):
    playNow = pyqtSignal()
    cancel = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setObjectName("nextup")
        self.setStyleSheet("QFrame#nextup { background: rgba(10,10,14,0.88); border-radius: 12px; }"
                           "QLabel { color: white; } QPushButton { color: white; background: rgba(255,255,255,0.12);"
                           " border: none; border-radius: 8px; padding: 8px 14px; font-size: 11pt; }"
                           "QPushButton#go { background: #ff9f1c; color: black; font-weight: bold; }"
                           "QPushButton:hover { background: rgba(255,255,255,0.25); }")
        v = QVBoxLayout(self)
        v.setContentsMargins(16, 12, 16, 12)
        self.l_head = QLabel("")
        self.l_head.setStyleSheet("font-size: 13pt; font-weight: bold;")
        self.l_title = QLabel("")
        self.l_title.setStyleSheet("color: #bbb; font-size: 10pt;")
        v.addWidget(self.l_head)
        v.addWidget(self.l_title)
        h = QHBoxLayout()
        b1 = QPushButton("▶  Přehrát hned")
        b1.setObjectName("go")
        b2 = QPushButton("Zrušit")
        for b in (b1, b2):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b1.clicked.connect(self.playNow.emit)
        b2.clicked.connect(self.cancel.emit)
        h.addWidget(b1)
        h.addWidget(b2)
        v.addLayout(h)
        self.hide()

    def show_for(self, seconds, title):
        self.l_head.setText(f"Další díl za {seconds} s")
        self.l_title.setText(title)
        self.adjustSize()
        self.show()
        self.raise_()


# ======================================================================= tlačítko Přeskočit úvod
def skip_button(parent):
    b = QPushButton("Přeskočit úvod  ⏭", parent)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    b.setStyleSheet("QPushButton { background: rgba(255,255,255,0.92); color: black; border: none; border-radius: 10px;"
                    " padding: 10px 18px; font-size: 12pt; font-weight: bold; }"
                    "QPushButton:hover { background: #ff9f1c; }")
    b.hide()
    return b


def intro_range(mpv, pref):
    """Rozsah úvodu (od, do) v s: ručně označený u seriálu, jinak kapitola „Intro/Opening/Úvod“."""
    if pref.get("intro_end"):
        return float(pref.get("intro_start") or 0), float(pref["intro_end"])
    try:
        chapters = mpv.chapter_list or []
    except Exception:
        return None
    for i, c in enumerate(chapters):
        if INTRO_RE.search(c.get("title") or ""):
            start = float(c.get("time") or 0)
            end = float(chapters[i + 1]["time"]) if i + 1 < len(chapters) else start + 90
            if end - start <= 300:
                return start, end
    return None


# ======================================================================= paměť zvuku a titulků u seriálu
def current_track_langs(mpv):
    """(jazyk zvuku, jazyk titulků nebo 'no')."""
    al, sl = None, "no"
    try:
        aid, sid = mpv.aid, mpv.sid
        for t in mpv.track_list or []:
            if t.get("type") == "audio" and t.get("id") == aid:
                al = (t.get("lang") or "").lower() or None
            if t.get("type") == "sub" and sid not in (False, "no", None) and t.get("id") == sid:
                sl = (t.get("lang") or t.get("title") or "?").lower()
    except Exception:
        pass
    return al, sl


def apply_track_prefs(mpv, pref):
    """Nastaví zvuk a titulky podle toho, co si uživatel naposledy zvolil u tohoto seriálu."""
    try:
        tracks = mpv.track_list or []
        al = pref.get("alang")
        if al:
            for t in tracks:
                if t.get("type") == "audio" and (t.get("lang") or "").lower() == al:
                    mpv.aid = t["id"]
                    break
        sl = pref.get("slang")
        if sl == "no":
            mpv.sid = "no"
        elif sl:
            for t in tracks:
                if t.get("type") == "sub" and sl in ((t.get("lang") or "").lower(), (t.get("title") or "").lower()):
                    mpv.sid = t["id"]
                    break
    except Exception as e:
        log.debug("track prefs: %s", e)


# ======================================================================= Možnosti přehrávání
class OptionsDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        self.page = page
        mpv = page.mpv
        self.setWindowTitle("Možnosti přehrávání")
        self.setMinimumWidth(460)
        g = QGridLayout(self)
        r = 0

        def row(title, *ws):
            nonlocal r
            g.addWidget(QLabel(f"<b>{title}</b>"), r, 0)
            h = QHBoxLayout()
            for w in ws:
                h.addWidget(w)
            h.addStretch()
            g.addLayout(h, r, 1)
            r += 1

        def btn(text, fn):
            b = QPushButton(text)
            b.clicked.connect(fn)
            return b

        # rychlost
        self.speed = QComboBox()
        speeds = [0.5, 0.75, 1.0, 1.1, 1.25, 1.5, 2.0]
        for s in speeds:
            self.speed.addItem(f"{s:g}×".replace(".", ","), s)
        cur = float(mpv.speed or 1.0)
        self.speed.setCurrentIndex(min(range(len(speeds)), key=lambda i: abs(speeds[i] - cur)))
        self.speed.currentIndexChanged.connect(lambda: setattr(mpv, "speed", self.speed.currentData()))
        row("Rychlost", self.speed)

        # časovač
        self.sleep = QComboBox()
        for label, val in (("Vypnuto", 0), ("15 min", 15), ("30 min", 30), ("45 min", 45), ("1 hodina", 60),
                           ("1,5 hodiny", 90), ("Po tomto dílu / filmu", -1)):
            self.sleep.addItem(label, val)
        self.sleep_info = QLabel(page.sleep_text())
        self.sleep_info.setStyleSheet("color: gray;")
        self.sleep.setCurrentIndex(-1)
        self.sleep.currentIndexChanged.connect(self._sleep)
        row("Časovač vypnutí", self.sleep, self.sleep_info)

        # posuny
        self.l_sd = QLabel()
        self.l_ad = QLabel()
        row("Posun titulků", btn("−0,5 s", lambda: self._delay("sub", -0.5)), btn("−0,1", lambda: self._delay("sub", -0.1)),
            btn("+0,1", lambda: self._delay("sub", 0.1)), btn("+0,5 s", lambda: self._delay("sub", 0.5)),
            btn("0", lambda: self._delay("sub", None)), self.l_sd)
        row("Posun zvuku", btn("−0,5 s", lambda: self._delay("audio", -0.5)), btn("−0,1", lambda: self._delay("audio", -0.1)),
            btn("+0,1", lambda: self._delay("audio", 0.1)), btn("+0,5 s", lambda: self._delay("audio", 0.5)),
            btn("0", lambda: self._delay("audio", None)), self.l_ad)

        # titulky – velikost, pozice, styl
        self.size = QSlider(Qt.Orientation.Horizontal)
        self.size.setRange(24, 90)
        self.size.setValue(int(mpv.sub_font_size or 44))
        self.size.setFixedWidth(200)
        self.size.valueChanged.connect(self._sub_size)
        row("Velikost titulků", self.size)
        self.subpos = QSlider(Qt.Orientation.Horizontal)
        self.subpos.setRange(50, 100)
        self.subpos.setValue(int(mpv.sub_pos or 100))
        self.subpos.setFixedWidth(200)
        self.subpos.valueChanged.connect(self._sub_pos)
        row("Výška titulků", self.subpos)
        self.style = QComboBox()
        self.style.addItems(["Bílé s obrysem", "Žluté s obrysem", "Bílé na tmavém pruhu"])
        self.style.setCurrentIndex(int(page.settings.get("sub_style", 0) or 0))
        self.style.currentIndexChanged.connect(self._sub_style)
        row("Styl titulků", self.style)

        # úvodní znělka (jen u seriálu)
        self.l_intro = QLabel()
        if page.current and page.current["show_id"]:
            row("Úvod seriálu", btn("Začátek = teď", lambda: self._intro("start")),
                btn("Konec = teď", lambda: self._intro("end")), btn("Smazat", lambda: self._intro(None)))
            g.addWidget(self.l_intro, r, 1)
            r += 1

        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.StandardButton.Close).setText("Zavřít")
        g.addWidget(bb, r, 0, 1, 2)
        self._labels()

    def _labels(self):
        mpv = self.page.mpv
        self.l_sd.setText(f"{float(mpv.sub_delay or 0):+.1f} s".replace(".", ","))
        self.l_ad.setText(f"{float(mpv.audio_delay or 0):+.1f} s".replace(".", ","))
        p = self.page.show_pref()
        if p.get("intro_end"):
            self.l_intro.setText(f"Úvod: {fmt_time(p.get('intro_start') or 0)} – {fmt_time(p['intro_end'])} "
                                 "(platí pro všechny díly)")
        else:
            self.l_intro.setText("Úvod: z kapitol videa, pokud je označený")
        self.l_intro.setStyleSheet("color: gray;")

    def _sleep(self):
        self.page.set_sleep(self.sleep.currentData())
        self.sleep_info.setText(self.page.sleep_text())

    def _delay(self, kind, d):
        mpv = self.page.mpv
        prop = "sub_delay" if kind == "sub" else "audio_delay"
        setattr(mpv, prop, 0 if d is None else float(getattr(mpv, prop) or 0) + d)
        self._labels()

    def _sub_size(self, v):
        self.page.mpv.sub_font_size = v
        self.page.settings["sub_size"] = v
        self.page.settings.save()

    def _sub_pos(self, v):
        self.page.mpv.sub_pos = v
        self.page.settings["sub_pos"] = v
        self.page.settings.save()

    def _sub_style(self, i):
        self.page.settings["sub_style"] = i
        self.page.settings.save()
        apply_sub_style(self.page.mpv, i)

    def _intro(self, what):
        pos = self.page.pos
        sid = self.page.current["show_id"]
        db = self.page.db
        if what is None:
            db.set_show_pref(sid, intro_start=None, intro_end=None)
        elif what == "start":
            db.set_show_pref(sid, intro_start=round(pos, 1))
        else:
            p = db.show_pref(sid)
            db.set_show_pref(sid, intro_end=round(pos, 1), intro_start=p.get("intro_start") or 0)
        self.page.refresh_intro()
        self._labels()


def apply_sub_style(mpv, i):
    try:
        if i == 1:
            mpv.sub_color = "#FFFFE14A"
            mpv.sub_border_style = "outline-and-shadow"
            mpv.sub_back_color = "#00000000"
        elif i == 2:
            mpv.sub_color = "#FFFFFFFF"
            mpv.sub_border_style = "opaque-box"
            mpv.sub_back_color = "#B0000000"
        else:
            mpv.sub_color = "#FFFFFFFF"
            mpv.sub_border_style = "outline-and-shadow"
            mpv.sub_back_color = "#00000000"
    except Exception as e:
        log.debug("sub style: %s", e)


# ======================================================================= titulky z internetu
class _Bridge(QObject):
    done = pyqtSignal(object, object)


def run_bg(fn, cb):
    """Spustí fn() ve vlákně, výsledek (výsledek, chyba) předá cb v hlavním vlákně."""
    br = _Bridge()

    def finished(res, err):              # hlavní vlákno
        try:
            cb(res, err)
        finally:
            _KEEP.discard(br)
            br.deleteLater()
    br.done.connect(finished)
    _KEEP.add(br)                        # držet až do předání výsledku – jinak by ho Python mohl uvolnit z cizího vlákna

    def job():
        try:
            res, err = fn(), None
        except Exception as e:
            res, err = None, e
        br.done.emit(res, err)
    threading.Thread(target=job, daemon=True).start()


_KEEP = set()


class SubsDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        from .opensubs import OpenSubs
        self.page = page
        s = page.settings
        self.os = OpenSubs(s.get("os_key", "") or "", s.get("os_user", "") or "", s.get("os_pass", "") or "")
        self.setWindowTitle("Titulky z OpenSubtitles")
        self.resize(620, 420)
        v = QVBoxLayout(self)
        self.info = QLabel("Hledám české a slovenské titulky…")
        v.addWidget(self.info)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._pick)
        v.addWidget(self.list, 1)
        h = QHBoxLayout()
        h.addStretch()
        self.b_ok = QPushButton("Stáhnout a zapnout")
        self.b_ok.setObjectName("primary")
        self.b_ok.clicked.connect(lambda: self._pick(self.list.currentItem()))
        b_c = QPushButton("Zavřít")
        b_c.clicked.connect(self.reject)
        h.addWidget(self.b_ok)
        h.addWidget(b_c)
        v.addLayout(h)
        q = page.search_query()
        run_bg(lambda: self.os.search(**q), self._found)

    def _found(self, res, err):
        if err:
            self.info.setText(f"Chyba: {err}")
            return
        if not res:
            self.info.setText("Žádné titulky nenalezeny.")
            return
        self.info.setText(f"Nalezeno {len(res)} – vyberte a dejte Stáhnout (dvojklik).")
        for r in res[:80]:
            it = QListWidgetItem(f"[{r['lang']}]  {r['name']}   ·  {r['downloads']}× staženo" + ("  · neslyšící" if r["hi"] else ""))
            it.setData(Qt.ItemDataRole.UserRole, r["file_id"])
            self.list.addItem(it)
        self.list.setCurrentRow(0)

    def _pick(self, it):
        if it is None:
            return
        fid = it.data(Qt.ItemDataRole.UserRole)
        self.info.setText("Stahuji…")
        self.b_ok.setEnabled(False)
        run_bg(lambda: self.os.download(fid), self._downloaded)

    def _downloaded(self, res, err):
        self.b_ok.setEnabled(True)
        if err:
            self.info.setText(f"Chyba: {err}")
            return
        path, remaining = res
        try:
            self.page.mpv.sub_add(path, "select", title="OpenSubtitles", lang="cs")
        except Exception as e:
            self.info.setText(f"Titulky se nepodařilo načíst: {e}")
            return
        self.page.mpv.show_text("Titulky z OpenSubtitles zapnuty" +
                                (f" (dnes zbývá {remaining} stažení)" if remaining is not None else ""), 2500)
        self.accept()


# ======================================================================= přehrání v TV
class CastDialog(QDialog):
    def __init__(self, page):
        super().__init__(page)
        from . import cast
        self.cast, self.page = cast, page
        self.setWindowTitle("Přehrát v televizi")
        self.resize(460, 340)
        v = QVBoxLayout(self)
        self.info = QLabel("Hledám zařízení v síti (DLNA, Chromecast)…")
        v.addWidget(self.info)
        if not cast.chromecast_available():
            n = QLabel("Chromecast: nainstalujte balíček <i>pychromecast</i> (pip install pychromecast). "
                       "Chytré TV s DLNA fungují bez něj.")
            n.setWordWrap(True)
            n.setStyleSheet("color: gray;")
            v.addWidget(n)
        self.list = QListWidget()
        self.list.itemDoubleClicked.connect(self._go)
        v.addWidget(self.list, 1)
        h = QHBoxLayout()
        b_r = QPushButton("Hledat znovu")
        b_r.clicked.connect(self._search)
        b_go = QPushButton("Přehrát")
        b_go.setObjectName("primary")
        b_go.clicked.connect(lambda: self._go(self.list.currentItem()))
        b_c = QPushButton("Zavřít")
        b_c.clicked.connect(self.reject)
        h.addWidget(b_r)
        h.addStretch()
        h.addWidget(b_go)
        h.addWidget(b_c)
        v.addLayout(h)
        self.devices = []
        self._search()

    def _search(self):
        self.list.clear()
        self.info.setText("Hledám zařízení v síti (DLNA, Chromecast)…")
        run_bg(lambda: self.cast.discover(3.0), self._found)

    def _found(self, res, err):
        self.devices = res or []
        if err:
            self.info.setText(f"Chyba hledání: {err}")
        elif not self.devices:
            self.info.setText("Nic nenalezeno. TV musí být zapnutá a ve stejné síti (u TV zapněte DLNA / sdílení médií).")
        else:
            self.info.setText("Vyberte zařízení:")
        for d in self.devices:
            it = QListWidgetItem(("📺 " if d.kind == "dlna" else "🔵 ") + d.name +
                                 ("  (Chromecast)" if d.kind == "chromecast" else "  (DLNA)") + f"  · {d.ip}")
            self.list.addItem(it)
        if self.devices:
            self.list.setCurrentRow(0)

    def _go(self, it):
        if it is None:
            return
        d = self.devices[self.list.row(it)]
        self.page.start_cast(d)
        self.accept()


class CastBar(QFrame):
    """Lišta „Přehrává se na TV“ přes video, když se přehrává v televizi."""
    stop = pyqtSignal()

    def __init__(self, parent):
        super().__init__(parent)
        self.setStyleSheet("QFrame { background: rgba(10,10,14,0.9); border-radius: 12px; } QLabel { color: white; }"
                           "QPushButton { color: white; background: #d9363e; border: none; border-radius: 8px;"
                           " padding: 8px 14px; }")
        h = QHBoxLayout(self)
        h.setContentsMargins(16, 10, 16, 10)
        self.l = QLabel("")
        self.l.setStyleSheet("font-size: 12pt;")
        h.addWidget(self.l, 1)
        b = QPushButton("Ukončit přehrávání v TV")
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(self.stop.emit)
        h.addWidget(b)
        self.hide()


class CastPoller(QObject):
    pos = pyqtSignal(float, float)

    def __init__(self, cast, dev):
        super().__init__()
        self.cast, self.dev, self.running = cast, dev, True
        threading.Thread(target=self._loop, daemon=True, name="cast-poll").start()

    def _loop(self):
        while self.running:
            r = self.cast.position(self.dev)
            if r and self.running:
                self.pos.emit(*r)
            time.sleep(2)
