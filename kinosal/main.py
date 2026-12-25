"""Spuštění aplikace Kinosál."""
import locale
import logging
from logging.handlers import RotatingFileHandler
import os
import sys

from .config import APP_NAME, IS_WINDOWS, VERSION, app_dir, cache_dir


def _setup_logging():
    logging.basicConfig(
        level=logging.DEBUG if os.environ.get("KINOSAL_DEBUG") else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[RotatingFileHandler(cache_dir() / "kinosal.log", maxBytes=2_000_000, backupCount=1,
                                      encoding="utf-8"), logging.StreamHandler()],
    )
    logging.getLogger("smbprotocol").setLevel(logging.WARNING)
    logging.getLogger("spnego").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _setup_crash_handling():
    """Chyba v reakci na kliknutí nesmí shodit celou aplikaci (PyQt6 jinak volá abort).
    Vše se zapíše do ~/.cache/kinosal/kinosal.log, tvrdé pády (segfault) do crash.log."""
    import faulthandler
    import threading
    import traceback
    log = logging.getLogger("kinosal")
    # Ve Windows ne: Lua uvnitř libmpv používá výjimky systému (0xE24C4A02) k běžným věcem, faulthandler je má za pád
    # a jeho výpis všech vláken za běhu pak aplikaci občas opravdu shodí.
    if not IS_WINDOWS:
        try:
            faulthandler.enable(open(cache_dir() / "crash.log", "a", encoding="utf-8"), all_threads=True)
        except Exception:
            faulthandler.enable()
    state = {"shown": 0.0}

    def hook(etype, value, tb):
        text = "".join(traceback.format_exception(etype, value, tb))
        log.error("Neošetřená chyba:\n%s", text)
        import time
        now = time.time()
        if now - state["shown"] < 5:          # nezahltit uživatele okny
            return
        state["shown"] = now
        try:
            from PyQt6.QtCore import QTimer
            from PyQt6.QtWidgets import QApplication, QMessageBox
            if QApplication.instance():
                QTimer.singleShot(0, lambda: QMessageBox.warning(
                    None, "Kinosál – chyba",
                    f"Nastala chyba, aplikace ale běží dál.\n\n{etype.__name__}: {value}\n\n"
                    f"Podrobnosti: {cache_dir() / 'kinosal.log'}"))
        except Exception:
            pass

    sys.excepthook = hook
    threading.excepthook = lambda a: hook(a.exc_type, a.exc_value, a.exc_traceback)


def _setup_mpv_path():
    """Ve Windows hledá libmpv-2.dll vedle programu."""
    d = str(app_dir())
    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    if IS_WINDOWS and hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(d)
        except OSError:
            pass
    from .mpvlib import prepare
    prepare()


def _setup_vendor():
    """Záložní python-mpv přibalený v vendor/ (použije se, jen když není nainstalovaný v systému)."""
    v = str(app_dir() / "vendor")
    if os.path.isdir(v) and v not in sys.path:
        sys.path.append(v)


def main():
    _setup_vendor()
    _setup_logging()
    from . import tls
    tls.setup()
    if "--nettest" in sys.argv:
        sys.exit(tls.nettest(sys.argv[sys.argv.index("--nettest") + 1]))
    if any(a in sys.argv for a in ("--server", "--server-login")):
        from .server.cli import main as server_main
        sys.exit(server_main(sys.argv))
    _setup_crash_handling()
    _setup_mpv_path()
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    # režim TV: vše větší (písmo, plakáty, tlačítka) – nastavení musí být před vytvořením aplikace
    try:
        from .config import Settings as _S
        if _S()["tv_mode"] and "QT_SCALE_FACTOR" not in os.environ:
            os.environ["QT_SCALE_FACTOR"] = "1.6"
    except Exception:
        pass
    app = QApplication(sys.argv)
    if "--selftest" in sys.argv:
        from .mpvlib import selftest
        locale.setlocale(locale.LC_NUMERIC, "C")
        rc = selftest(sys.argv[sys.argv.index("--selftest") + 1])
        logging.shutdown()
        os._exit(rc)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setDesktopFileName("kinosal")
    app.setStyle("Fusion")
    font = app.font()
    font.setPointSizeF(10.5)
    app.setFont(font)
    locale.setlocale(locale.LC_NUMERIC, "C")   # vyžaduje libmpv

    # druhé spuštění jen ukáže už běžící okno (Kinosál může být schovaný v oznamovací oblasti)
    single = None
    try:
        import getpass
        from PyQt6.QtNetwork import QLocalServer, QLocalSocket
        name = "kinosal-" + getpass.getuser()
        sock = QLocalSocket()
        sock.connectToServer(name)
        if sock.waitForConnected(400):
            sock.write(b"tray" if "--tray" in sys.argv else b"show")
            sock.waitForBytesWritten(1000)
            sys.exit(0)
        QLocalServer.removeServer(name)
        single = QLocalServer()
        single.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        single.listen(name)
    except ImportError:
        pass

    from .config import Settings
    from .db import Database
    from .ui.common import apply_theme
    from .ui.main_window import MainWindow

    settings = Settings()
    apply_theme(app, settings["theme"], settings.get("accent", ""))
    try:   # při režimu „podle systému“ sledovat změnu světlý/tmavý v KDE/GNOME/Windows
        app.styleHints().colorSchemeChanged.connect(
            lambda _s: apply_theme(app, settings["theme"], settings.get("accent", "")) if settings["theme"] == "system" else None)
    except Exception:
        pass
    icon = app_dir() / "data" / "kinosal.svg"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow(Database(), settings)
    # --tray (spuštění po přihlášení): zůstat schovaný a jen vyřizovat požadavky z mobilu
    hidden = "--tray" in sys.argv and w.remote_on() and w._make_tray() is not None
    app.setQuitOnLastWindowClosed(not w.remote_on())
    if hidden:
        pass
    elif settings["tv_mode"]:
        w.showFullScreen()
    else:
        w.show()
    if single is not None:
        def other():
            s = single.nextPendingConnection()
            if s is None:
                return

            def got():
                if bytes(s.readAll()) == b"show":
                    w.showNormal()
                    w.raise_()
                    w.activateWindow()
            s.readyRead.connect(got)
            if s.bytesAvailable():
                got()
        single.newConnection.connect(other)
    # odhlášení / vypnutí počítače: okno se nesmí jen schovat, jinak by vypnutí zdržovalo
    app.commitDataRequest.connect(lambda _m: setattr(w, "_quitting", True))
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
