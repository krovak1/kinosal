#!/usr/bin/env bash
# Odebere Kinosál nainstalovaný přes install.sh (knihovnu a nastavení ponechá, pokud nepřidáte --vse)
rm -rf "$HOME/.local/lib/kinosal" "$HOME/.local/bin/kinosal" \
       "$HOME/.local/share/applications/kinosal.desktop" \
       "$HOME/.local/share/icons/hicolor/scalable/apps/kinosal.svg"
if [ "$1" = "--vse" ]; then
    rm -rf "$HOME/.config/kinosal" "$HOME/.cache/kinosal" "$HOME/.local/share/kinosal"
    echo "Odebráno včetně nastavení a knihovny."
else
    echo "Odebráno. Nastavení (~/.config/kinosal) a knihovna zůstaly – smažete je: ./odinstalovat.sh --vse"
fi
