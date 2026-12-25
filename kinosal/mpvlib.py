"""Příprava knihovny libmpv ve Windows a zkouška přehrávače (Kinosal.exe --selftest výsledek.json)."""
import ctypes
import json
import logging
import sys
import time

from .config import app_dir

log = logging.getLogger("kinosal.mpv")
_keep = []


def prepare():
    """libmpv vyžaduje vulkan-1.dll, kterou do Windows dává až ovladač grafické karty. Na počítači bez něj (server,
    virtuální stroj) se načte přibalená; Windows ji pak libmpv podstrčí podle názvu. Systémová má přednost."""
    if not sys.platform.startswith("win") or _keep:
        return
    try:
        _keep.append(ctypes.WinDLL("vulkan-1.dll", winmode=0x800))        # jen System32
        return
    except OSError:
        pass
    p = app_dir() / "vulkan" / "vulkan-1.dll"
    try:
        _keep.append(ctypes.WinDLL(str(p)))
        log.info("vulkan-1.dll v systému není, používám přibalenou")
    except OSError as e:
        log.warning("vulkan-1.dll: %s", e)


def selftest(out):
    """Přehraje 4 s zkušebního obrazu skutečnou plochou přehrávače a zapíše, jestli se video opravdu kreslí."""
    from PyQt6.QtWidgets import QApplication
    res = {"ok": False}
    try:
        from .config import Settings
        from .player import MpvWidget, mpv_available
        ok, err = mpv_available()
        res["libmpv"] = err or "ok"
        if ok:
            app = QApplication.instance() or QApplication(sys.argv)
            w = MpvWidget(Settings())
            w.resize(640, 360)
            w.show()
            w.mpv.loadfile("av://lavfi:testsrc2=size=640x360:rate=25")
            end = time.time() + 20
            colors = set()
            while time.time() < end and not (w._last_pos > 4 and len(colors) > 8):
                app.processEvents()
                time.sleep(0.01)
                if w._last_pos > 2:
                    im = w.grabFramebuffer()
                    colors = {im.pixel(x, y) for x in range(5, im.width(), 23) for y in range(5, im.height(), 23)}
            fmt = w.format()
            res.update(ok=w._last_pos > 4 and len(colors) > 8, cas=w._last_pos, barev=len(colors),
                       opengl=f"{fmt.majorVersion()}.{fmt.minorVersion()}", mpv=str(w.mpv.mpv_version))
    except Exception as e:
        log.exception("selftest")
        res["chyba"] = f"{type(e).__name__}: {e}"
    log.info("selftest: %s", res)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False)
    return 0 if res["ok"] else 1
