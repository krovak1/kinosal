#!/usr/bin/env bash
# Nahraje Kinosál na GitHub (krovak1/kinosal).
#   ./"nahraj na git.sh"                 – jen nahraje změny
#   ./"nahraj na git.sh" "popis změn"    – s vlastní zprávou commitu
#   ./"nahraj na git.sh" --vydani        – nahraje + vytvoří vydání vX.Y.Z; GitHub Actions pak
#                                          sestaví RPM, DEB a Windows instalátor (NSIS) a přiloží je
set -e
cd "$(dirname "$0")"
REPO="krovak1/kinosal"
VER=$(python3 tools/version.py)
RELEASE=0
MSG=""
for a in "$@"; do
    case "$a" in
        --vydani|--release) RELEASE=1 ;;
        *) MSG="$a" ;;
    esac
done
[ -n "$MSG" ] || MSG="Kinosál $VER – aktualizace $(date '+%Y-%m-%d %H:%M')"

if [ ! -d .git ]; then
    git init -q
    git branch -M main
fi
git add -A
git commit -qm "$MSG" && echo "✓ Commit: $MSG" || echo "(žádné nové změny)"

if ! git remote get-url origin >/dev/null 2>&1; then
    if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
        if ! gh repo view "$REPO" >/dev/null 2>&1; then
            echo "→ Zakládám repozitář $REPO"
            gh repo create "$REPO" --public \
                --description "Přehrávač filmů a seriálů ze Samba serveru ve stylu Infuse (PyQt6 + libmpv + TMDB)" \
                --homepage "https://krovak1.github.io"
        fi
    else
        echo "⚠ Není přihlášené gh (gh auth login). Repozitář $REPO musí na GitHubu už existovat (prázdný)."
    fi
    git remote add origin "https://github.com/$REPO.git"
fi
git push -u origin main

if [ "$RELEASE" = 1 ]; then
    TAG="v$VER"
    if git rev-parse "$TAG" >/dev/null 2>&1; then
        echo "⚠ Tag $TAG už existuje – zvyšte VERSION v kinosal/config.py (a CHANGELOG.md)."
        exit 1
    fi
    git tag -a "$TAG" -m "Kinosál $VER"
    git push origin "$TAG"
    echo "✓ Vydání $TAG spuštěno. Za ~10 minut budou balíčky na:"
    echo "  https://github.com/$REPO/releases/tag/$TAG   (průběh: https://github.com/$REPO/actions)"
else
    echo "✓ Nahráno: https://github.com/$REPO"
fi
