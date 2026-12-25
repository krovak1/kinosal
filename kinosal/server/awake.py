"""Po dobu role serveru nepustit počítač do spánku (obrazovka zhasnout smí)."""
import logging
import shutil
import subprocess
import sys

log = logging.getLogger("kinosal.server")


class KeepAwake:
    """Volat ze stejného vlákna: start() na začátku, stop() na konci (ve Windows platí požadavek pro vlákno)."""

    def __init__(self):
        self.proc = None

    def start(self):
        try:
            if sys.platform.startswith("win"):
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000 | 0x00000001)   # CONTINUOUS | SYSTEM_REQUIRED
            elif sys.platform.startswith("linux") and shutil.which("systemd-inhibit"):
                # „cat“ skončí sám, když Kinosál skončí (zavře se roura), takže zámek nikdy nezůstane viset
                self.proc = subprocess.Popen(
                    ["systemd-inhibit", "--what=sleep:idle", "--who=Kinosál", "--why=Server pro mobil", "cat"],
                    stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            log.info("spánek počítače: %s", e)

    def stop(self):
        try:
            if sys.platform.startswith("win"):
                import ctypes
                ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
            elif self.proc:
                self.proc.stdin.close()
                self.proc.wait(3)
        except Exception:
            pass
        self.proc = None
