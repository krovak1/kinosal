#!/usr/bin/env bash
# Doinstaluje chybějící Python moduly přes pip (--user). Volá install.sh i spustit.sh.
PY=${PY:-python3}
missing=$($PY - <<'PYEOF'
import importlib.util as u
mods = {"PyQt6": "PyQt6", "requests": "requests", "smbclient": "smbprotocol", "guessit": "guessit"}
print(" ".join(p for m, p in mods.items() if u.find_spec(m) is None))
PYEOF
)
if [ -n "$missing" ]; then
    echo "→ Doinstalovávám přes pip: $missing"
    $PY -m pip install --user $missing 2>/dev/null \
      || $PY -m pip install --user --break-system-packages $missing
fi
# nepovinné: Chromecast
$PY -c "import smb" 2>/dev/null || $PY -m pip install --user pysmb 2>/dev/null \
  || $PY -m pip install --user --break-system-packages pysmb 2>/dev/null || true
$PY -c "import pychromecast" 2>/dev/null || $PY -m pip install --user pychromecast 2>/dev/null \
  || $PY -m pip install --user --break-system-packages pychromecast 2>/dev/null || true
$PY -c "import ctypes.util,sys; sys.exit(0 if (ctypes.util.find_library('mpv') or ctypes.util.find_library('libmpv')) else 1)" \
  || echo "⚠ Chybí knihovna libmpv (Fedora: sudo dnf install mpv-libs, Ubuntu: sudo apt install libmpv2, Arch: sudo pacman -S mpv)"
exit 0
