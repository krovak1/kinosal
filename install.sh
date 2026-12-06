#!/usr/bin/env bash
# Kinosál – instalace pro aktuálního uživatele (Fedora, Ubuntu/Debian/KDE Neon, Arch/Manjaro, openSUSE)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/.local/lib/kinosal"
echo "=== Kinosál – instalace ==="

echo "→ Systémové balíčky (bude potřeba heslo pro sudo)…"
if command -v dnf >/dev/null; then
    sudo dnf install -y --skip-unavailable python3 python3-pip python3-pyqt6 python3-requests mpv-libs \
        python3-smbprotocol python3-guessit python3-mpv 2>/dev/null \
    || sudo dnf install -y --skip-broken python3 python3-pip python3-pyqt6 python3-requests mpv-libs
elif command -v apt-get >/dev/null; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-pip python3-pyqt6 python3-requests
    sudo apt-get install -y libmpv2 || sudo apt-get install -y libmpv1 || true
    for p in python3-smbprotocol python3-guessit python3-mpv; do sudo apt-get install -y "$p" || true; done
elif command -v pacman >/dev/null; then
    sudo pacman -S --needed --noconfirm python python-pip python-pyqt6 python-requests mpv
elif command -v zypper >/dev/null; then
    sudo zypper install -y python3 python3-pip python3-PyQt6 python3-requests libmpv2 || true
else
    echo "⚠ Neznámý správce balíčků – nainstalujte ručně Python 3, PyQt6 a libmpv."
fi

echo "→ Python moduly…"
bash "$DIR/tools/deps.sh"

echo "→ Kopíruji aplikaci do $APP"
rm -rf "$APP"
mkdir -p "$APP" "$HOME/.local/bin" "$HOME/.local/share/applications" "$HOME/.local/share/icons/hicolor/scalable/apps"
cp -r "$DIR/kinosal" "$DIR/data" "$DIR/vendor" "$DIR/kinosal.py" "$APP/"
find "$APP" -name "__pycache__" -type d -prune -exec rm -rf {} +

cat > "$HOME/.local/bin/kinosal" <<LAUNCH
#!/usr/bin/env bash
exec python3 "$APP/kinosal.py" "\$@"
LAUNCH
chmod +x "$HOME/.local/bin/kinosal"
cp "$DIR/data/kinosal.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/kinosal.svg"
sed "s|^Exec=.*|Exec=$HOME/.local/bin/kinosal %U|" "$DIR/data/kinosal.desktop" > "$HOME/.local/share/applications/kinosal.desktop"
update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
gtk-update-icon-cache "$HOME/.local/share/icons/hicolor" 2>/dev/null || true

echo
echo "✓ Hotovo. Kinosál najdete v nabídce aplikací (Multimédia) nebo spusťte příkazem: kinosal"
