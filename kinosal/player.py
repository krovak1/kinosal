"""Vestavěný přehrávač: libmpv vykresluje přes OpenGL přímo do okna aplikace
(render API – funguje na Waylandu, X11 i ve Windows), ovládání je v Qt."""
import json
import logging
import posixpath

from PyQt6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QLinearGradient, QOpenGLContext, QPainter
from PyQt6.QtOpenGLWidgets import QOpenGLWidget
from PyQt6.QtWidgets import (QHBoxLayout, QLabel, QMenu, QPushButton, QSlider, QStyle,
                             QStyleOptionSlider, QVBoxLayout, QWidget)

from .config import fmt_time
from .sources import make_source
from . import player_extras as X

log = logging.getLogger("kinosal.player")


def mpv_available():
    try:
        import mpv  # noqa: F401
        return True, ""
    except Exception as e:  # knihovna libmpv chybí
        return False, str(e)


# ======================================================================= VIDEO PLOCHA
class MpvWidget(QOpenGLWidget):
    """Plocha, do které libmpv kreslí obraz."""
    _sigUpdate = pyqtSignal()
    # signály z vlákna mpv → Qt
    posChanged = pyqtSignal(float)
    durChanged = pyqtSignal(float)
    pauseChanged = pyqtSignal(bool)
    tracksChanged = pyqtSignal()
    volumeChanged = pyqtSignal(float, bool)
    fileLoaded = pyqtSignal()
    eof = pyqtSignal()
    failed = pyqtSignal()
    bufferingChanged = pyqtSignal(bool)

    def __init__(self, settings, parent=None):
        super().__init__(parent)
        import mpv
        self._mpvmod = mpv
        s = settings
        self.mpv = mpv.MPV(
            vo="libmpv", hwdec=s["hwdec"] or "auto-safe",
            alang=s["alang"], slang=s["slang"], ytdl=False, idle="yes", keep_open="no",
            cache="yes", demuxer_max_bytes="300MiB", demuxer_readahead_secs=30, network_timeout=30,
            osc=False, input_default_bindings=False, input_vo_keyboard=False, osd_level=1,
            sub_font_size=44, sub_border_size=2.5, volume=100, volume_max=150,
            log_handler=lambda lvl, comp, msg: log.debug("mpv %s: %s", comp, msg.strip()),
            loglevel="warn",
        )
        self.ctx = None
        self._sigUpdate.connect(self.update, Qt.ConnectionType.QueuedConnection)
        self.setMinimumSize(320, 180)

        m = self.mpv

        self._last_pos = 0.0
        self._last_dur = 0.0

        @m.property_observer("time-pos")
        def _tp(_n, v):
            if v is not None:
                self._last_pos = float(v)
                self.posChanged.emit(float(v))

        @m.property_observer("duration")
        def _du(_n, v):
            if v:
                self._last_dur = float(v)
                self.durChanged.emit(float(v))

        @m.property_observer("pause")
        def _pa(_n, v):
            self.pauseChanged.emit(bool(v))

        @m.property_observer("track-list")
        def _tl(_n, _v):
            self.tracksChanged.emit()

        @m.property_observer("volume")
        def _vo(_n, v):
            if v is not None:
                self.volumeChanged.emit(float(v), bool(m.mute))

        @m.property_observer("mute")
        def _mu(_n, v):
            self.volumeChanged.emit(float(m.volume or 0), bool(v))

        @m.property_observer("paused-for-cache")
        def _pc(_n, v):
            self.bufferingChanged.emit(bool(v))

        @m.event_callback("file-loaded")
        def _fl(_ev):
            self.fileLoaded.emit()

        @m.event_callback("end-file")
        def _ef(ev):
            try:
                r = ev.data.reason
                near_end = self._last_dur and self._last_pos >= self._last_dur - 3
                # ERROR těsně u konce = soubor dohrál (např. selhal jen zvukový výstup)
                if r == mpv.MpvEventEndFile.EOF or (r == mpv.MpvEventEndFile.ERROR and near_end):
                    self.eof.emit()
                elif r == mpv.MpvEventEndFile.ERROR:
                    self.failed.emit()
            except Exception:
                pass

    # --- OpenGL ---
    def initializeGL(self):
        mpv = self._mpvmod

        def get_proc(_ctx, name):
            glctx = QOpenGLContext.currentContext()
            if glctx is None:
                return 0
            addr = glctx.getProcAddress(name)
            return int(addr) if addr else 0

        self._proc = mpv.MpvGlGetProcAddressFn(get_proc)
        self.ctx = mpv.MpvRenderContext(self.mpv, "opengl", opengl_init_params={"get_proc_address": self._proc})
        self.ctx.update_cb = self._sigUpdate.emit

    def paintGL(self):
        if self.ctx is None:
            return
        r = self.devicePixelRatioF()
        self.ctx.render(flip_y=True, opengl_fbo={"w": int(self.width() * r), "h": int(self.height() * r),
                                                  "fbo": self.defaultFramebufferObject()})

    # ------------------------------------------------------------ režimy: velký / mini / skrytý
    def _set_mode(self, mode):
        self.mode = mode
        full, mini = mode == "full", mode == "mini"
        for w in self.overlays:
            w.setVisible(full)
        for w in (self.mini_bg, self.mini, self.m_prog):
            w.setVisible(mini)
        self.setVisible(mode != "hidden")
        if mode != "hidden":
            self.raise_()
        # ovládací prvky musí ležet NAD videem (video vzniká až při prvním přehrání)
        for w in ((self.mini_bg, self.mini, self.m_prog) if mini else self.overlays):
            w.raise_()
        if not full:
            self._hide_timer.stop()
            if self.video:
                self.video.unsetCursor()
        self._layout_overlays()
        self.modeChanged.emit(mode)

    def minimize(self):
        """Zpět: video se zmenší do rohu a hraje dál."""
        if not self.current:
            self.close_player()
            return
        if self.is_fullscreen:
            self.toggle_fullscreen()
        self._save()
        self._set_mode("mini")

    def expand(self):
        self._set_mode("full")
        self.setFocus()
        self._show_controls()

    def shutdown(self):
        try:
            if self.ctx is not None:
                self.makeCurrent()
                self.ctx.free()
                self.ctx = None
                self.doneCurrent()
            self.mpv.terminate()
        except Exception:
            pass


# ======================================================================= OVLÁDÁNÍ
class SeekSlider(QSlider):
    """Posuvník: kliknutí skočí přímo na místo, při najetí ukazuje čas."""
    seekTo = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(Qt.Orientation.Horizontal, parent)
        self.setRange(0, 1000)
        self.duration = 0.0
        self.dragging = False
        self.setMouseTracking(True)
        self.sliderPressed.connect(lambda: setattr(self, "dragging", True))
        self.sliderReleased.connect(self._released)

    def _value_at(self, x):
        opt = QStyleOptionSlider()
        self.initStyleOption(opt)
        gr = self.style().subControlRect(QStyle.ComplexControl.CC_Slider, opt, QStyle.SubControl.SC_SliderGroove, self)
        return QStyle.sliderValueFromPosition(self.minimum(), self.maximum(), int(x - gr.x()), gr.width())

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            v = self._value_at(e.position().x())
            self.setValue(v)
            self.dragging = True
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.duration:
            v = self._value_at(e.position().x())
            self.setToolTip(fmt_time(self.duration * v / 1000))
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        self._released()

    def _released(self):
        if self.dragging:
            self.dragging = False
            if self.duration:
                self.seekTo.emit(self.duration * self.value() / 1000)


class _Gradient(QWidget):
    """Poloprůhledný přechod pod ovládacími prvky (nahoře / dole)."""

    def __init__(self, top, parent=None):
        super().__init__(parent)
        self.top = top
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

    def paintEvent(self, e):
        p = QPainter(self)
        g = QLinearGradient(0, 0, 0, self.height())
        a, b = (QColor(0, 0, 0, 190), QColor(0, 0, 0, 0)) if self.top else (QColor(0, 0, 0, 0), QColor(0, 0, 0, 215))
        g.setColorAt(0, a)
        g.setColorAt(1, b)
        p.fillRect(self.rect(), g)


PLAYER_QSS = """
QWidget#ctl QPushButton { background: transparent; color: white; border: none; border-radius: 8px;
    padding: 6px 10px; font-size: 13pt; }
QWidget#ctl QPushButton:hover { background: rgba(255,255,255,0.15); }
QWidget#ctl QPushButton#play { font-size: 18pt; padding: 4px 14px; }
QWidget#ctl QLabel { color: white; background: transparent; }
QWidget#ctl QLabel#ptitle { font-size: 15pt; font-weight: bold; }
QWidget#ctl QLabel#psub { color: rgba(255,255,255,0.7); }
QWidget#ctl QSlider::groove:horizontal { height: 5px; background: rgba(255,255,255,0.25); border-radius: 2px; }
QWidget#ctl QSlider::sub-page:horizontal { background: #ff9f1c; border-radius: 2px; }
QWidget#ctl QSlider::handle:horizontal { background: white; width: 14px; height: 14px; margin: -5px 0;
    border-radius: 7px; }
QWidget#ctl QSlider#vol { max-width: 110px; }
QMenu { background: #151a22; color: #e8ecf1; border: 1px solid #252d3a; padding: 6px; }
QMenu::item { padding: 6px 20px; border-radius: 6px; }
QMenu::item:selected { background: #263042; }
"""


class PlayerPage(QWidget):
    """Stránka přehrávače uvnitř hlavního okna."""
    closed = pyqtSignal()
    nowPlaying = pyqtSignal(int)
    nextAway = pyqtSignal(int)           # další díl při přehrávání z cloudu
    fullscreenRequested = pyqtSignal(bool)
    modeChanged = pyqtSignal(str)        # full | mini | hidden

    def __init__(self, db, settings, streamer, parent=None):
        super().__init__(parent)
        self.db, self.settings, self.streamer = db, settings, streamer
        self.setObjectName("playerpage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setStyleSheet("QWidget#playerpage { background: black; }" + PLAYER_QSS)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.video = None
        self.current = None
        self.pos = 0.0
        self.dur = 0.0
        self.paused = False
        self.title_fn = None
        self.is_fullscreen = False
        self.mode = "hidden"

        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self._video_holder = lay

        # --- horní lišta
        self.top_bg = _Gradient(True, self)
        self.top = QWidget(self)
        self.top.setObjectName("ctl")
        th = QHBoxLayout(self.top)
        th.setContentsMargins(18, 12, 18, 12)
        self.b_back = self._btn("‹  Zpět", "Zmenšit do rohu – video hraje dál (Esc)", self.minimize)
        th.addWidget(self.b_back)
        tv = QVBoxLayout()
        tv.setSpacing(0)
        self.l_title = QLabel("")
        self.l_title.setObjectName("ptitle")
        self.l_sub = QLabel("")
        self.l_sub.setObjectName("psub")
        tv.addWidget(self.l_title)
        tv.addWidget(self.l_sub)
        th.addSpacing(10)
        th.addLayout(tv, 1)

        # --- spodní ovládání
        self.bot_bg = _Gradient(False, self)
        self.bot = QWidget(self)
        self.bot.setObjectName("ctl")
        bv = QVBoxLayout(self.bot)
        bv.setContentsMargins(22, 6, 22, 14)
        sr = QHBoxLayout()
        self.l_pos = QLabel("0:00")
        self.seek = SeekSlider()
        self.seek.seekTo.connect(self.seek_abs)
        self.l_dur = QLabel("0:00")
        sr.addWidget(self.l_pos)
        sr.addWidget(self.seek, 1)
        sr.addWidget(self.l_dur)
        bv.addLayout(sr)
        br = QHBoxLayout()
        br.setSpacing(4)
        self.b_back10 = self._btn("↺ 10", "Zpět o 10 s (←)", lambda: self.seek_rel(-10))
        self.b_play = self._btn("⏸", "Přehrát / pauza (mezerník)", self.toggle_pause)
        self.b_play.setObjectName("play")
        self.b_fwd30 = self._btn("30 ↻", "Vpřed o 30 s (→)", lambda: self.seek_rel(30))
        self.b_next = self._btn("⏭  Další díl", "Přehrát další díl (N)", self.play_next)
        for b in (self.b_back10, self.b_play, self.b_fwd30, self.b_next):
            br.addWidget(b)
        br.addStretch()
        self.l_buf = QLabel("")
        br.addWidget(self.l_buf)
        self.b_audio = self._btn("🔊 Zvuk", "Zvuková stopa (A)", lambda: self._track_menu("audio", self.b_audio))
        self.b_subs = self._btn("💬 Titulky", "Titulky (S)", lambda: self._track_menu("sub", self.b_subs))
        self.b_mute = self._btn("🔈", "Ztlumit (M)", self.toggle_mute)
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setObjectName("vol")
        self.vol.setRange(0, 150)
        self.vol.setValue(100)
        self.vol.setFixedWidth(110)
        self.vol.valueChanged.connect(self._set_volume)
        self.b_fs = self._btn("⛶", "Celá obrazovka (F / dvojklik)", self.toggle_fullscreen)
        self.b_opts = self._btn("⚙", "Možnosti přehrávání – rychlost, časovač, posun titulků, úvod (O)", self.open_options)
        self.b_cast = self._btn("📺", "Přehrát v televizi (DLNA / Chromecast)", self.open_cast)
        for w in (self.b_audio, self.b_subs, self.b_opts, self.b_cast, self.b_mute, self.vol, self.b_fs):
            br.addWidget(w)
        bv.addLayout(br)

        # --- lišta mini přehrávače (zobrazí se jen ve zmenšeném režimu)
        self.mini_bg = _Gradient(True, self)
        self.mini = QWidget(self)
        self.mini.setObjectName("ctl")
        mh = QHBoxLayout(self.mini)
        mh.setContentsMargins(6, 4, 6, 4)
        mh.setSpacing(2)
        self.mb_expand = self._btn("⤢", "Zvětšit přehrávač", self.expand)
        self.mb_play = self._btn("⏸", "Přehrát / pauza", self.toggle_pause)
        self.m_title = QLabel("")
        self.m_title.setStyleSheet("font-size: 9.5pt; font-weight: bold;")
        self.mb_close = self._btn("✕", "Zavřít přehrávání", self.close_player)
        self.mb_close.setStyleSheet("QPushButton { font-size: 13pt; background: rgba(0,0,0,0.55); border-radius: 15px;"
                                    " min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; }"
                                    "QPushButton:hover { background: #d9363e; }")
        for b in (self.mb_expand, self.mb_play):
            b.setStyleSheet("QPushButton { font-size: 12pt; background: rgba(0,0,0,0.45); border-radius: 15px;"
                            " min-width: 30px; max-width: 30px; min-height: 30px; max-height: 30px; padding: 0; }"
                            "QPushButton:hover { background: rgba(255,255,255,0.25); }")
        mh.addWidget(self.mb_expand)
        mh.addWidget(self.mb_play)
        mh.addWidget(self.m_title, 1)
        mh.addWidget(self.mb_close)
        self.m_prog = QWidget(self)
        self.m_prog.setStyleSheet("background: #ff9f1c;")
        for w in (self.mini_bg, self.mini, self.m_prog):
            w.hide()

        # odpočet dalšího dílu, přeskočení úvodu, lišta přehrávání v TV
        self.nextup = X.NextUpBox(self)
        self.nextup.playNow.connect(self._next_now)
        self.nextup.cancel.connect(self._next_cancel)
        self._next_left = 0
        self._next_id = None
        self._next_timer = QTimer(self)
        self._next_timer.setInterval(1000)
        self._next_timer.timeout.connect(self._next_tick)
        self.b_skip = X.skip_button(self)
        self.b_skip.clicked.connect(self._skip_intro)
        self._intro = None
        self.castbar = X.CastBar(self)
        self.castbar.stop.connect(self.stop_cast)
        self.cast_dev = None
        self._cast_poll = None
        self._sleep_at = 0.0
        self._sleep_after = False
        self._sleep_timer = QTimer(self)
        self._sleep_timer.setSingleShot(True)
        self._sleep_timer.timeout.connect(self._sleep_fire)

        self.overlays = (self.top_bg, self.top, self.bot_bg, self.bot)
        for w in self.overlays:
            w.setMouseTracking(True)
        self._hide_timer = QTimer(self)
        self._hide_timer.setSingleShot(True)
        self._hide_timer.setInterval(3000)
        self._hide_timer.timeout.connect(self._auto_hide)
        self.cloud = None                 # (účet, stav) když se hraje z pCloudu / OneDrivu
        self._cloud_wait = QTimer(self)
        self._cloud_wait.setSingleShot(True)
        self._cloud_wait.setInterval(4000)
        self._cloud_wait.timeout.connect(self._cloud_resume)
        self._save_timer = QTimer(self)
        self._save_timer.setInterval(5000)
        self._save_timer.timeout.connect(self._save)
        self._click_timer = QTimer(self)
        self._click_timer.setSingleShot(True)
        self._click_timer.setInterval(250)
        self._click_timer.timeout.connect(self.toggle_pause)

    def _btn(self, text, tip, fn):
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        b.clicked.connect(fn)
        return b

    # ------------------------------------------------------------ video
    def _ensure_video(self):
        if self.video is not None:
            return
        v = MpvWidget(self.settings, self)
        v.setMouseTracking(True)
        v.installEventFilter(self)
        v.posChanged.connect(self._on_pos)
        v.durChanged.connect(self._on_dur)
        v.pauseChanged.connect(self._on_pause)
        v.volumeChanged.connect(self._on_volume)
        v.fileLoaded.connect(self._on_loaded)
        v.eof.connect(self._on_eof)
        v.failed.connect(self._on_failed)
        v.bufferingChanged.connect(lambda b: self.l_buf.setText("⏳ Načítám…" if b else ""))
        self._video_holder.addWidget(v)
        self.video = v
        for w in self.overlays + (self.mini_bg, self.mini, self.m_prog, self.nextup, self.b_skip, self.castbar):
            w.raise_()

    @property
    def mpv(self):
        return self.video.mpv if self.video else None

    @property
    def active(self):
        return self.current is not None

    # ------------------------------------------------------------ veřejné API
    def play(self, media_id, start=0.0, title_fn=None, cloud=None):
        """cloud = (účet, stav hotového požadavku) → video se čte z pCloudu / OneDrivu."""
        self._ensure_video()
        if self.current:
            self._save()
        self.title_fn = title_fn
        self.cloud = cloud
        self._load(media_id, start, cloud)
        self._save_timer.start()
        self.expand()
        if self.settings["fullscreen"] and not self.is_fullscreen:
            self.toggle_fullscreen()

    def _load(self, media_id, start, cloud=None):
        m = self.db.media(media_id)
        if not m:
            return
        if self.cloud and not cloud and media_id != self.current_id():
            # další díl mimo domov: hlavní okno zjistí, jestli je připravený v cloudu
            self.current = None
            self.close_player()
            self.nextAway.emit(media_id)
            return
        self.cloud = cloud
        self._cloud_wait.stop()
        if cloud:
            from .away import video_cfg
            self.streamer.set_cloud(media_id, (video_cfg(*cloud), cloud[1]["file"], cloud[1].get("subs") or []))
        else:
            self.streamer.set_cloud(media_id, None)
        self.current = m
        self._next_timer.stop()
        self.nextup.hide()
        self.b_skip.hide()
        self._intro = None
        self.pos, self.dur = float(start or 0), 0.0
        if self.video:
            self.video._last_pos, self.video._last_dur = 0.0, 0.0
        self.seek.duration = 0
        self.seek.setValue(0)
        cfg = self.settings.source(m["source_id"])
        src = make_source(cfg) if cfg else None
        local = src.local_path(m["rel_path"]) if src and not cloud else None
        target = local or self.streamer.url(m)
        title = self.title_fn(m) if self.title_fn else posixpath.basename(m["rel_path"])
        parts = title.split(" – ", 1)
        self.l_title.setText(parts[0])
        self.l_sub.setText(parts[1] if len(parts) > 1 else "")
        self.m_title.setText(title)
        self.m_title.setToolTip(title)
        self.b_next.setVisible(self.db.next_episode(m["id"]) is not None)
        # název a start jako vlastnosti – ne jako volby loadfile, kde čárka/rovnítko v názvu
        # („Haló, haló!“) rozbije zápis a mpv hlásí „Invalid value for mpv parameter“
        self.mpv.force_media_title = title
        self.mpv.start = str(int(max(0, start - 3))) if start and start > 5 else "none"
        log.info("play %s", target)
        self.mpv.pause = False
        self.mpv.loadfile(target)
        self.nowPlaying.emit(media_id)

    def close_player(self):
        self._next_timer.stop()
        self.nextup.hide()
        self.b_skip.hide()
        if self.cast_dev:
            self.stop_cast(resume=False)
        if self.current is None and self.mpv is None:
            self.closed.emit()
            return
        self._save()
        self._save_timer.stop()
        self._cloud_wait.stop()
        self.current, self.cloud = None, None
        if self.mpv:
            try:
                self.mpv.command("stop")
            except Exception:
                pass
        if self.is_fullscreen:
            self.toggle_fullscreen()
        self.unsetCursor()
        self._set_mode("hidden")
        self.closed.emit()

    # ------------------------------------------------------------ režimy: velký / mini / skrytý
    def _set_mode(self, mode):
        self.mode = mode
        full, mini = mode == "full", mode == "mini"
        for w in self.overlays:
            w.setVisible(full)
        for w in (self.mini_bg, self.mini, self.m_prog):
            w.setVisible(mini)
        self.setVisible(mode != "hidden")
        if mode != "hidden":
            self.raise_()
        # ovládací prvky musí ležet NAD videem (video vzniká až při prvním přehrání)
        for w in ((self.mini_bg, self.mini, self.m_prog) if mini else self.overlays):
            w.raise_()
        if not full:
            self._hide_timer.stop()
            if self.video:
                self.video.unsetCursor()
        self._layout_overlays()
        self.modeChanged.emit(mode)

    def minimize(self):
        """Zpět: video se zmenší do rohu a hraje dál."""
        if not self.current:
            self.close_player()
            return
        if self.is_fullscreen:
            self.toggle_fullscreen()
        self._save()
        self._set_mode("mini")

    def expand(self):
        self._set_mode("full")
        self.setFocus()
        self._show_controls()

    def shutdown(self):
        self._save()
        if self.video:
            self.video.shutdown()

    # ------------------------------------------------------------ ovládání
    def toggle_pause(self):
        if self.cast_dev:
            self.paused = not self.paused
            self._on_pause(self.paused)
            X.run_bg(lambda: self._cast_mod().pause(self.cast_dev, self.paused), lambda r, e: None)
            return
        if self.mpv and self.current:
            self.mpv.pause = not self.mpv.pause
            self._show_controls()

    def seek_rel(self, sec):
        if self.cast_dev:
            self.seek_abs(max(0, self.pos + sec))
            return
        if self.mpv and self.current:
            try:
                self.mpv.seek(sec, "relative")
            except Exception:
                pass
            self._show_controls()

    def seek_abs(self, sec):
        if self.cast_dev:
            self.pos = sec
            X.run_bg(lambda: self._cast_mod().seek(self.cast_dev, sec), lambda r, e: None)
            return
        if self.mpv and self.current:
            try:
                self.mpv.seek(sec, "absolute")
            except Exception:
                pass

    def _set_volume(self, v):
        if self.mpv:
            self.mpv.volume = v

    def toggle_mute(self):
        if self.mpv:
            self.mpv.mute = not self.mpv.mute

    def toggle_fullscreen(self):
        if self.mode != "full" and not self.is_fullscreen:
            return
        self.is_fullscreen = not self.is_fullscreen
        self.b_fs.setText("⛶" if not self.is_fullscreen else "🗗")
        self.fullscreenRequested.emit(self.is_fullscreen)
        self.setFocus()

    def play_next(self):
        if not self.current:
            return
        nxt = self.db.next_episode(self.current["id"])
        if nxt:
            self._save()
            self._load(nxt["id"], 0)

    def cycle(self, kind):
        if self.mpv:
            try:
                self.mpv.command("cycle", kind)
                self._osd_track(kind)
                self._remember_tracks()
            except Exception:
                pass

    def _osd_track(self, kind):
        prop = "aid" if kind == "audio" else "sid"
        cur = self.mpv[prop]
        name = "vypnuto"
        for t in self.mpv.track_list or []:
            if t.get("type") == kind and t.get("id") == cur:
                name = self._track_name(t)
        self.mpv.show_text(("Zvuk: " if kind == "audio" else "Titulky: ") + name, 1800)

    @staticmethod
    def _track_name(t):
        parts = []
        if t.get("lang"):
            parts.append(t["lang"].upper())
        if t.get("title"):
            parts.append(t["title"])
        codec = t.get("codec")
        if t.get("type") == "audio":
            ch = t.get("demux-channel-count")
            parts.append(f"{codec or ''} {ch}ch" if ch else (codec or ""))
        elif codec:
            parts.append(codec)
        return " · ".join(p for p in parts if p) or f"Stopa {t.get('id')}"

    def _track_menu(self, kind, btn):
        if not self.mpv:
            return
        menu = QMenu(self)
        prop = "aid" if kind == "audio" else "sid"
        cur = self.mpv[prop]
        if kind == "sub":
            a = menu.addAction("Vypnuto")
            a.setCheckable(True)
            a.setChecked(cur in (False, "no", None))
            a.triggered.connect(lambda: (setattr(self.mpv, "sid", "no"), self._remember_tracks()))
        for t in self.mpv.track_list or []:
            if t.get("type") != kind:
                continue
            a = menu.addAction(self._track_name(t) + ("  (externí)" if t.get("external") else ""))
            a.setCheckable(True)
            a.setChecked(t.get("id") == cur)
            a.triggered.connect(lambda _c=False, tid=t["id"]: (self.mpv.__setattr__(prop, tid), self._remember_tracks()))
        if kind == "sub":
            menu.addSeparator()
            menu.addAction("🌐  Hledat titulky na internetu…").triggered.connect(self.open_subs_search)
            sz = menu.addMenu("Velikost titulků")
            for label, val in (("Malé", 36), ("Střední", 44), ("Velké", 54), ("Největší", 66)):
                a = sz.addAction(label)
                a.triggered.connect(lambda _c=False, v=val: setattr(self.mpv, "sub_font_size", v))
            dl = menu.addMenu("Posun titulků")
            for label, d in (("−0,5 s", -0.5), ("+0,5 s", 0.5), ("Vynulovat", None)):
                a = dl.addAction(label)
                a.triggered.connect(lambda _c=False, d=d: self._sub_delay(d))
        if not menu.actions():
            menu.addAction("Žádné stopy").setEnabled(False)
        self._hide_timer.stop()
        menu.exec(btn.mapToGlobal(QPoint(0, -menu.sizeHint().height() - 4)))
        self._hide_timer.start()

    def _sub_delay(self, d):
        if d is None:
            self.mpv.sub_delay = 0
        else:
            self.mpv.sub_delay = (self.mpv.sub_delay or 0) + d
        self.mpv.show_text(f"Posun titulků: {self.mpv.sub_delay:+.1f} s", 1500)

    # ------------------------------------------------------------ události z mpv
    def _on_pos(self, p):
        if self.cast_dev:
            return                       # čas hlásí televize (CastPoller)
        self._update_pos(p)

    def _update_pos(self, p):
        self.pos = p
        ir = self._intro
        show_skip = bool(ir and ir[0] - 0.5 <= p < ir[1] - 1 and self.mode == "full")
        if show_skip != self.b_skip.isVisible():
            self.b_skip.setVisible(show_skip)
            if show_skip:
                self._layout_overlays()
                self.b_skip.raise_()
        self.l_pos.setText(fmt_time(p))
        if self.mode == "mini" and self.dur:
            self.m_prog.setGeometry(0, self.height() - 3, int(self.width() * p / self.dur), 3)
        if self.dur and not self.seek.dragging:
            self.seek.blockSignals(True)
            self.seek.setValue(int(p / self.dur * 1000))
            self.seek.blockSignals(False)

    def _on_dur(self, d):
        self.dur = d
        self.seek.duration = d
        self.l_dur.setText(fmt_time(d))

    def _on_pause(self, p):
        self.paused = p
        self.b_play.setText("▶" if p else "⏸")
        self.mb_play.setText("▶" if p else "⏸")
        if p:
            self._show_controls(keep=True)
        else:
            self._hide_timer.start()

    def _on_volume(self, v, mute):
        self.vol.blockSignals(True)
        self.vol.setValue(int(v))
        self.vol.blockSignals(False)
        self.b_mute.setText("🔇" if mute or v == 0 else ("🔉" if v < 60 else "🔊"))

    def _on_loaded(self):
        m = self.current
        if not m or not self.mpv:
            return
        # styl titulků a předvolby seriálu (zvuk/titulky, úvod) – až se načtou externí titulky
        try:
            X.apply_sub_style(self.mpv, int(self.settings.get("sub_style", 0) or 0))
            if self.settings.get("sub_size"):
                self.mpv.sub_font_size = int(self.settings["sub_size"])
            if self.settings.get("sub_pos"):
                self.mpv.sub_pos = int(self.settings["sub_pos"])
        except Exception:
            pass
        QTimer.singleShot(1200, self._after_loaded)
        cfg = self.settings.source(m["source_id"])
        src = make_source(cfg) if cfg else None
        for i, rel in enumerate(self.cloud[1].get("subs") or [] if self.cloud else json.loads(m["subs"] or "[]")):
            local = src.local_path(rel) if src and not self.cloud else None
            url = local or self.streamer.sub_url(m, i, rel)
            name = posixpath.basename(rel)
            lang = None
            parts = name.lower().rsplit(".", 2)
            if len(parts) == 3 and 2 <= len(parts[1]) <= 3:
                lang = parts[1]
            try:
                self.mpv.sub_add(url, "auto", title=name, lang=lang)
            except Exception as e:
                log.warning("sub_add %s: %s", name, e)

    def _save(self):
        m = self.current
        if not m or not self.dur:
            return
        thr = float(self.settings["watched_threshold"] or 0.92)
        watched = self.pos >= self.dur * thr or ((self.dur - self.pos) < 120 and self.dur > 600)
        if watched:
            self.db.set_progress(m["id"], 0, self.dur, True)
        else:
            self.db.set_progress(m["id"], self.pos, self.dur, None)

    def _on_eof(self):
        m = self.current
        if not m:
            return
        if self.cloud and not (self.dur and self.dur - self.pos < max(60, self.dur * 0.03)):
            # vypadl signál, ne konec filmu → počkat a navázat od stejného místa
            self._save()
            self._on_failed()
            return
        self.db.set_progress(m["id"], 0, self.dur or 0, True)
        if self._sleep_after:                       # časovač „po tomto dílu“
            self._sleep_after = False
            self.current = None
            self.close_player()
            return
        nxt = self.db.next_episode(m["id"]) if self.settings["autoplay_next"] else None
        cd = int(self.settings.get("next_countdown", 10) or 0)
        if nxt and cd > 0 and self.mode != "hidden":
            self._next_id, self._next_left = nxt["id"], cd
            self._next_title = self.title_fn(nxt) if self.title_fn else posixpath.basename(nxt["rel_path"])
            self.nextup.show_for(cd, self._next_title)
            self._layout_overlays()
            self._next_timer.start()
        elif nxt:
            self._load(nxt["id"], 0)
        else:
            self.current = None
            self.close_player()

    def current_id(self):
        return self.current["id"] if self.current else None

    def _cloud_resume(self):
        if self.current and self.cloud:
            at = self.pos
            self._load(self.current["id"], at + 3 if at > 2 else 0, self.cloud)     # _load se vrací o 3 s
            self.pos = at
            self.l_sub.setText("Čekám na připojení…")

    def _on_failed(self):
        if self.current and self.cloud:
            self.l_sub.setText("Čekám na připojení…")
            self._show_controls()
            self._cloud_wait.start()

    # ------------------------------------------------------------ odpočet dalšího dílu
    def _next_tick(self):
        self._next_left -= 1
        if self._next_left <= 0:
            self._next_now()
        else:
            self.nextup.show_for(self._next_left, self._next_title)

    def _next_now(self):
        self._next_timer.stop()
        self.nextup.hide()
        if self._next_id:
            nid, self._next_id = self._next_id, None
            self._load(nid, 0)

    def _next_cancel(self):
        self._next_timer.stop()
        self.nextup.hide()
        self._next_id = None
        self.current = None
        self.close_player()

    # ------------------------------------------------------------ úvod, předvolby seriálu
    def show_pref(self):
        return self.db.show_pref(self.current["show_id"]) if self.current and self.current["show_id"] else {}

    def refresh_intro(self):
        self._intro = X.intro_range(self.mpv, self.show_pref()) if self.mpv else None
        self._update_pos(self.pos)

    def _after_loaded(self):
        if not self.current or not self.mpv:
            return
        self.refresh_intro()
        pref = self.show_pref()
        if pref:
            X.apply_track_prefs(self.mpv, pref)

    def _remember_tracks(self):
        if not self.current or not self.current["show_id"] or not self.mpv:
            return
        QTimer.singleShot(300, lambda: self._store_tracks(self.current["show_id"]) if self.current else None)

    def _store_tracks(self, sid):
        al, sl = X.current_track_langs(self.mpv)
        self.db.set_show_pref(sid, alang=al, slang=sl)

    def _skip_intro(self):
        if self._intro:
            self.seek_abs(self._intro[1])
            self.b_skip.hide()

    # ------------------------------------------------------------ Možnosti, časovač, titulky z internetu
    def open_options(self):
        if not self.mpv or not self.current:
            return
        self._hide_timer.stop()
        X.OptionsDialog(self).exec()
        self._show_controls()
        self.setFocus()

    def set_sleep(self, minutes):
        import time as _t
        self._sleep_timer.stop()
        self._sleep_after = minutes == -1
        self._sleep_at = _t.time() + minutes * 60 if minutes and minutes > 0 else 0.0
        if minutes and minutes > 0:
            self._sleep_timer.start(minutes * 60_000)
        if self.mpv:
            self.mpv.show_text(self.sleep_text(), 2000)

    def sleep_text(self):
        import time as _t
        if self._sleep_after:
            return "Zastaví se po tomto dílu / filmu"
        if self._sleep_at:
            return f"Zastaví se za {max(1, int((self._sleep_at - _t.time()) / 60) + 1)} min"
        return "Časovač vypnut"

    def _sleep_fire(self):
        self._sleep_at = 0.0
        if self.mpv and self.current:
            self.mpv.pause = True
            self._save()
            self.mpv.show_text("Časovač vypnutí – pozastaveno", 4000)

    def search_query(self):
        m = self.current
        q = {"query": self.l_title.text()}
        if not m:
            return q
        if m["show_id"]:
            show = self.db.show(m["show_id"])
            q = {"query": (show["title"] if show else self.l_title.text()), "kind": "tv",
                 "tmdb_id": show["tmdb_id"] if show else None,
                 "season": m["season"], "episode": m["episode"]}
        elif m["tmdb_id"]:
            q = {"query": self.l_title.text(), "tmdb_id": m["tmdb_id"], "kind": "movie"}
        return q

    def open_subs_search(self):
        if not self.mpv or not self.current:
            return
        if not (self.settings.get("os_key") or "").strip():
            from PyQt6.QtWidgets import QMessageBox
            QMessageBox.information(self, "Titulky z internetu",
                                    "Pro hledání titulků vložte vlastní API klíč OpenSubtitles do "
                                    "Nastavení → Titulky.\n\nKlíč je zdarma: zaregistrujte se na opensubtitles.com "
                                    "a v profilu založte „API consumer“.")
            return
        self._hide_timer.stop()
        X.SubsDialog(self).exec()
        self._show_controls()

    # ------------------------------------------------------------ přehrání v televizi
    @staticmethod
    def _cast_mod():
        from . import cast
        return cast

    def open_cast(self):
        if not self.current:
            return
        if self.cast_dev:
            self.stop_cast()
            return
        self._hide_timer.stop()
        X.CastDialog(self).exec()
        self._show_controls()

    def start_cast(self, dev):
        m = self.current
        if not m:
            return
        import mimetypes
        url = self.streamer.lan_url(m, dev.ip)
        mime = mimetypes.guess_type(m["rel_path"])[0] or "video/mp4"
        if m["rel_path"].lower().endswith(".mkv"):
            mime = "video/x-matroska"
        title = self.l_title.text()
        start = self.pos
        if self.mpv:
            self.mpv.pause = True
        self.cast_dev = dev
        self.castbar.l.setText(f"📺  Přehrává se na: {dev.name}")
        self.castbar.show()
        self._layout_overlays()
        self.castbar.raise_()
        self.b_cast.setText("📺✕")

        def done(_r, err):
            if err:
                from PyQt6.QtWidgets import QMessageBox
                QMessageBox.warning(self, "Přehrát v televizi", f"Zařízení {dev.name} video nepřijalo:\n{err}")
                self.stop_cast(resume=True)
                return
            self.paused = False
            self._on_pause(False)
            self._cast_poll = X.CastPoller(self._cast_mod(), dev)
            self._cast_poll.pos.connect(self._cast_pos)
        X.run_bg(lambda: self._cast_mod().play(dev, url, title, start, mime), done)

    def _cast_pos(self, p, d):
        if d and not self.dur:
            self._on_dur(d)
        self._update_pos(p)
        if d and p >= d - 2:
            self.stop_cast(resume=False)
            self._on_eof()

    def stop_cast(self, resume=True):
        dev = self.cast_dev
        if not dev:
            return
        self.cast_dev = None
        if self._cast_poll:
            self._cast_poll.running = False
            self._cast_poll = None
        X.run_bg(lambda: self._cast_mod().stop(dev), lambda r, e: None)
        self.castbar.hide()
        self.b_cast.setText("📺")
        if resume and self.mpv and self.current:
            self.seek_abs(self.pos)
            self.mpv.pause = False

    # ------------------------------------------------------------ skrývání ovládání, myš, klávesy
    def resizeEvent(self, e):
        self._layout_overlays()
        super().resizeEvent(e)

    def _layout_overlays(self):
        w, h = self.width(), self.height()
        mh = self.mini.sizeHint().height()
        self.mini.setGeometry(0, 0, w, mh)
        self.mini_bg.setGeometry(0, 0, w, mh + 24)
        th = self.top.sizeHint().height()
        bh = self.bot.sizeHint().height()
        self.top.setGeometry(0, 0, w, th)
        self.top_bg.setGeometry(0, 0, w, th + 50)
        self.bot.setGeometry(0, h - bh, w, bh)
        self.bot_bg.setGeometry(0, h - bh - 70, w, bh + 70)
        nh = self.nextup.sizeHint()
        self.nextup.setGeometry(w - nh.width() - 30, h - bh - nh.height() - 20, nh.width(), nh.height())
        sh = self.b_skip.sizeHint()
        self.b_skip.setGeometry(w - sh.width() - 30, h - bh - sh.height() - 20, sh.width(), sh.height())
        ch = self.castbar.sizeHint()
        cw = min(w - 40, max(ch.width(), 520))
        self.castbar.setGeometry((w - cw) // 2, th + 10, cw, ch.height())

    def _show_controls(self, keep=False):
        if self.mode != "full":
            return
        for w in self.overlays:
            w.show()
            w.raise_()
        self.unsetCursor()
        if self.video:
            self.video.unsetCursor()
        if keep or self.paused:
            self._hide_timer.stop()
        else:
            self._hide_timer.start()

    def _auto_hide(self):
        if self.paused or not self.current or self.mode != "full":
            return
        if any(w.underMouse() for w in (self.top, self.bot)):
            self._hide_timer.start()
            return
        for w in self.overlays:
            w.hide()
        if self.video:
            self.video.setCursor(Qt.CursorShape.BlankCursor)

    def eventFilter(self, obj, e):
        if obj is self.video:
            t = e.type()
            if self.mode == "mini":
                if t == QEvent.Type.MouseButtonRelease and e.button() == Qt.MouseButton.LeftButton:
                    self.expand()
                    return True
                if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
                    return True
            if t == QEvent.Type.MouseMove:
                self._show_controls()
            elif t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton:
                self._click_timer.start()
            elif t == QEvent.Type.MouseButtonDblClick:
                self._click_timer.stop()
                self.toggle_fullscreen()
                return True
            elif t == QEvent.Type.Wheel:
                d = e.angleDelta().y()
                self.vol.setValue(self.vol.value() + (5 if d > 0 else -5))
                self._show_controls()
                return True
        return super().eventFilter(obj, e)

    def mouseMoveEvent(self, e):
        self._show_controls()
        super().mouseMoveEvent(e)

    def keyPressEvent(self, e):
        k = e.key()
        K = Qt.Key
        if k in (K.Key_Space, K.Key_K, K.Key_MediaTogglePlayPause, K.Key_MediaPlay, K.Key_MediaPause):
            self.toggle_pause()
        elif k == K.Key_Left:
            self.seek_rel(-60 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else -10)
        elif k == K.Key_Right:
            self.seek_rel(60 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 30)
        elif k == K.Key_Up:
            self.vol.setValue(self.vol.value() + 5)
            self._show_controls()
        elif k == K.Key_Down:
            self.vol.setValue(self.vol.value() - 5)
            self._show_controls()
        elif k in (K.Key_F, K.Key_F11):
            self.toggle_fullscreen()
        elif k == K.Key_M:
            self.toggle_mute()
        elif k in (K.Key_S, K.Key_J):
            self.cycle("sub")
        elif k in (K.Key_A, K.Key_NumberSign):
            self.cycle("audio")
        elif k in (K.Key_N, K.Key_MediaNext):
            self.play_next()
        elif k in (K.Key_Q, K.Key_MediaStop):
            self.close_player()
        elif k == K.Key_Backspace:
            self.minimize()
        elif k == K.Key_O:
            self.open_options()
        elif k == K.Key_I and self.b_skip.isVisible():
            self._skip_intro()
        else:
            super().keyPressEvent(e)
            return
        e.accept()

    def escape(self):
        """Esc: nejdřív opustí celou obrazovku, pak zmenší přehrávač do rohu."""
        if self.is_fullscreen:
            self.toggle_fullscreen()
        else:
            self.minimize()


__all__ = ["PlayerPage", "MpvWidget", "mpv_available", "QSize", "QRectF", "QFont", "QCursor"]
