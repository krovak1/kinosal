#!/usr/bin/env bash
# Sestaví DEB balíček (Ubuntu / Debian / KDE Neon). Výsledek: dist/kinosal_<verze>_all.deb
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
VER=$(python3 tools/version.py)
R="$DIR/build/deb/kinosal_${VER}_all"
rm -rf "$R"; mkdir -p "$R/DEBIAN" "$R/usr/share/kinosal" "$R/usr/bin" "$R/usr/share/applications" \
    "$R/usr/share/icons/hicolor/scalable/apps" dist
cp -r kinosal data vendor kinosal.py "$R/usr/share/kinosal/"
find "$R" -name "__pycache__" -type d -prune -exec rm -rf {} +
printf '#!/bin/sh\nexec python3 /usr/share/kinosal/kinosal.py "$@"\n' > "$R/usr/bin/kinosal"
chmod 755 "$R/usr/bin/kinosal"
cp data/kinosal.desktop "$R/usr/share/applications/"
mkdir -p "$R/usr/lib/systemd/user"; cp data/kinosal-server.service "$R/usr/lib/systemd/user/"
cp data/kinosal.svg "$R/usr/share/icons/hicolor/scalable/apps/"
cat > "$R/DEBIAN/control" <<CTRL
Package: kinosal
Version: $VER
Section: video
Priority: optional
Architecture: all
Depends: python3 (>= 3.9), python3-pyqt6, python3-pyqt6.qtsvg, python3-requests, libmpv2 | libmpv1
Recommends: python3-smbprotocol, python3-guessit, python3-mpv, python3-pip
Suggests: ffmpeg
Maintainer: Marek Chromý <marekchromy@seznam.cz>
Homepage: https://github.com/krovak1/kinosal
Description: Přehrávač filmů a seriálů ze Samba serveru (styl Infuse)
 Prochází sdílené složky na Samba serveru, stáhne plakáty a popisy z TMDB
 a přehrává přes libmpv.
CTRL
cat > "$R/DEBIAN/postinst" <<'POST'
#!/bin/sh
# moduly, které v repozitáři distribuce chybí, doinstaluje pip (systémově)
python3 -c "import smbclient" 2>/dev/null || pip3 install --break-system-packages smbprotocol 2>/dev/null || pip3 install smbprotocol || true
python3 -c "import guessit" 2>/dev/null || pip3 install --break-system-packages guessit 2>/dev/null || pip3 install guessit || true
python3 -c "import smb" 2>/dev/null || pip3 install --break-system-packages pysmb 2>/dev/null || true
python3 -c "import pychromecast" 2>/dev/null || pip3 install --break-system-packages pychromecast 2>/dev/null || true
update-desktop-database -q 2>/dev/null || true
exit 0
POST
chmod 755 "$R/DEBIAN/postinst"
dpkg-deb --build --root-owner-group "$R" "dist/kinosal_${VER}_all.deb"
echo "✓ Hotovo: dist/kinosal_${VER}_all.deb   (instalace: sudo apt install ./dist/kinosal_${VER}_all.deb)"
