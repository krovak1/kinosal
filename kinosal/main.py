"""Spuštění aplikace Kinosál."""
import locale
import logging
import os
import sys

from .config import APP_NAME, IS_WINDOWS, VERSION, app_dir, cache_dir


def _setup_logging():
    logging.basicConfig(
        level=logging.DEBUG if os.environ.get("KINOSAL_DEBUG") else logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=[logging.FileHandler(cache_dir() / "kinosal.log", "w", "utf-8"), logging.StreamHandler()],
    )
    logging.getLogger("smbprotocol").setLevel(logging.WARNING)
    logging.getLogger("spnego").setLevel(logging.WARNING)
    logging.getLogger("urllib3").setLevel(logging.WARNING)


def _setup_mpv_path():
    """Ve Windows hledá libmpv-2.dll vedle programu."""
    d = str(app_dir())
    os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
    if IS_WINDOWS and hasattr(os, "add_dll_directory"):
        try:
            os.add_dll_directory(d)
        except OSError:
            pass


def _setup_vendor():
    """Záložní python-mpv přibalený v vendor/ (použije se, jen když není nainstalovaný v systému)."""
    v = str(app_dir() / "vendor")
    if os.path.isdir(v) and v not in sys.path:
        sys.path.append(v)


def main():
    _setup_vendor()
    _setup_logging()
    _setup_mpv_path()
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationVersion(VERSION)
    app.setDesktopFileName("kinosal")
    app.setStyle("Fusion")
    font = app.font()
    font.setPointSizeF(10.5)
    app.setFont(font)
    locale.setlocale(locale.LC_NUMERIC, "C")   # vyžaduje libmpv

    from .config import Settings
    from .db import Database
    from .ui.common import apply_theme
    from .ui.main_window import MainWindow

    settings = Settings()
    apply_theme(app, settings["theme"])
    try:   # při režimu „podle systému“ sledovat změnu světlý/tmavý v KDE/GNOME/Windows
        app.styleHints().colorSchemeChanged.connect(
            lambda _s: apply_theme(app, settings["theme"]) if settings["theme"] == "system" else None)
    except Exception:
        pass
    icon = app_dir() / "data" / "kinosal.svg"
    if icon.exists():
        app.setWindowIcon(QIcon(str(icon)))
    w = MainWindow(Database(), settings)
    w.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
