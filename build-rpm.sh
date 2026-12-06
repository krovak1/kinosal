#!/usr/bin/env bash
# Sestaví RPM balíček (Fedora / openSUSE). Výsledek: dist/kinosal-<verze>-1.noarch.rpm
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
VER=$(python3 tools/version.py)
command -v rpmbuild >/dev/null || sudo dnf install -y rpm-build
TOP="$DIR/build/rpm"
rm -rf "$TOP"; mkdir -p "$TOP"/{SOURCES,SPECS,BUILD,RPMS,SRPMS} dist
tar --exclude='__pycache__' --exclude='build' --exclude='dist' --exclude='.git' \
    -czf "$TOP/SOURCES/kinosal-$VER.tar.gz" --transform "s,^\.,kinosal-$VER," \
    ./kinosal ./data ./vendor ./kinosal.py ./README.md
sed "s/@VERSION@/$VER/" packaging/kinosal.spec > "$TOP/SPECS/kinosal.spec"
rpmbuild --define "_topdir $TOP" -bb "$TOP/SPECS/kinosal.spec"
cp "$TOP"/RPMS/noarch/*.rpm dist/
echo "✓ Hotovo: $(ls dist/*.rpm)"
echo "  Instalace: sudo dnf install ./dist/kinosal-$VER-1.noarch.rpm"
