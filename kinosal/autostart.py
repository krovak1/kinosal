"""Spouštění Kinosálu po přihlášení (schovaný v oznamovací oblasti, volba „--tray“)."""
import os
import sys
from pathlib import Path

from .config import IS_WINDOWS, app_dir

RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def _command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --tray'
    if Path("/usr/bin/kinosal").exists():
        return "/usr/bin/kinosal --tray"
    return f'"{sys.executable}" "{app_dir() / "kinosal.py"}" --tray'


def _desktop():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "autostart" / "kinosal.desktop"


def enabled():
    if IS_WINDOWS:
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN) as k:
                winreg.QueryValueEx(k, "Kinosal")
            return True
        except OSError:
            return False
    return _desktop().exists()


def set_enabled(on):
    if IS_WINDOWS:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN) as k:
            if on:
                winreg.SetValueEx(k, "Kinosal", 0, winreg.REG_SZ, _command())
            else:
                try:
                    winreg.DeleteValue(k, "Kinosal")
                except OSError:
                    pass
        return
    f = _desktop()
    if on:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("[Desktop Entry]\nType=Application\nName=Kinosál\nIcon=kinosal\n"
                     f"Exec={_command()}\nX-GNOME-Autostart-enabled=true\n", encoding="utf-8")
    else:
        f.unlink(missing_ok=True)
