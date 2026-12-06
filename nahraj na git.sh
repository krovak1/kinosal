#!/usr/bin/env bash
# =====================================================================================
#  Kinosál – nahrání na GitHub (krovak1/kinosal) a vydání nové verze
# =====================================================================================
#  ./"nahraj na git.sh"                  nahraje změny (commit + push)
#  ./"nahraj na git.sh" "popis změn"     totéž s vlastní zprávou commitu
#  ./"nahraj na git.sh" --vydani         nahraje + vytvoří vydání vX.Y.Z:
#                                          • sestaví RPM (a DEB, je-li dpkg-deb) tady na PC
#                                            a hned je přiloží k vydání
#                                          • GitHub Actions doplní Windows instalátor (NSIS),
#                                            přenosnou verzi a DEB/RPM z čistého prostředí
#                                          • počká na Actions a ukáže výsledek / chybu
#  ./"nahraj na git.sh" --vydani --znovu stejná verze znovu (smaže starý tag i vydání)
#  ./"nahraj na git.sh" --stav           stav posledního sestavení na GitHubu (+ chybový výpis)
#  ./"nahraj na git.sh" --bez-cekani     nečekat na dokončení Actions
# =====================================================================================
set -euo pipefail
cd "$(dirname "$0")"
REPO="krovak1/kinosal"
VER=$(python3 tools/version.py)
TAG="v$VER"
RELEASE=0; AGAIN=0; STATUS=0; WAIT=1; MSG=""
for a in "$@"; do
    case "$a" in
        --vydani|--release) RELEASE=1 ;;
        --znovu)            AGAIN=1; RELEASE=1 ;;
        --stav)             STATUS=1 ;;
        --bez-cekani)       WAIT=0 ;;
        -h|--help)          sed -n '2,19p' "$0"; exit 0 ;;
        *)                  MSG="$a" ;;
    esac
done

ok()   { printf '\e[32m✓ %s\e[0m\n' "$*"; }
info() { printf '\e[36m→ %s\e[0m\n' "$*"; }
warn() { printf '\e[33m⚠ %s\e[0m\n' "$*"; }
die()  { printf '\e[31m✗ %s\e[0m\n' "$*"; exit 1; }

have_gh() { command -v gh >/dev/null && gh auth status >/dev/null 2>&1; }

show_status() {
    have_gh || die "Pro --stav je potřeba gh (sudo dnf install gh && gh auth login)."
    local id
    id=$(gh run list -R "$REPO" -w release.yml -L 1 --json databaseId -q '.[0].databaseId' 2>/dev/null || true)
    [ -n "$id" ] || die "Na GitHubu zatím neproběhlo žádné sestavení."
    gh run view "$id" -R "$REPO"
    if gh run view "$id" -R "$REPO" --json conclusion -q .conclusion | grep -q failure; then
        warn "Chybový výpis (posledních 60 řádků):"
        gh run view "$id" -R "$REPO" --log-failed 2>/dev/null | tail -60 || true
    fi
}

if [ "$STATUS" = 1 ]; then show_status; exit 0; fi

# ---------- 1) git a repozitář ----------
command -v git >/dev/null || die "Chybí git (sudo dnf install git)."
git config user.name >/dev/null || git config user.name "Marek Chromý"
git config user.email >/dev/null || git config user.email "marekchromy@seznam.cz"
if [ ! -d .git ]; then git init -q; git branch -M main; fi

if have_gh; then
    if ! gh repo view "$REPO" >/dev/null 2>&1; then
        info "Zakládám repozitář $REPO"
        gh repo create "$REPO" --public \
            --description "Přehrávač filmů a seriálů ze Samba serveru ve stylu Infuse (PyQt6 + libmpv + TMDB)"
    fi
    gh auth setup-git >/dev/null 2>&1 || true
else
    warn "gh není přihlášené – nahrávám přes git. Vydání a kontrola Actions vyžadují: sudo dnf install gh && gh auth login"
fi
git remote get-url origin >/dev/null 2>&1 || git remote add origin "https://github.com/$REPO.git"

# ---------- 2) commit + push ----------
[ -n "$MSG" ] || MSG="Kinosál $VER – aktualizace $(date '+%Y-%m-%d %H:%M')"
git add -A
if git diff --cached --quiet; then info "Žádné nové změny ke commitu."; else git commit -qm "$MSG"; ok "Commit: $MSG"; fi

if ! git push -u origin main 2>/tmp/kinosal-push.log; then
    if grep -qiE "rejected|fetch first|non-fast-forward" /tmp/kinosal-push.log; then
        info "Na GitHubu jsou změny, které tu nemáte (např. README z webu) – slučuji…"
        git pull --rebase --allow-unrelated-histories -X theirs origin main \
            || die "Sloučení se nepovedlo – vyřešte konflikty (git status) a spusťte skript znovu."
        git push -u origin main || die "Push selhal."
    else
        cat /tmp/kinosal-push.log; die "Push selhal (přihlášení? síť?)."
    fi
fi
ok "Kód nahrán: https://github.com/$REPO"
[ "$RELEASE" = 1 ] || exit 0

# ---------- 3) tag ----------
if git ls-remote --exit-code --tags origin "refs/tags/$TAG" >/dev/null 2>&1 || git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
    if [ "$AGAIN" = 1 ]; then
        info "Mažu staré vydání a tag $TAG"
        have_gh && gh release delete "$TAG" -R "$REPO" -y >/dev/null 2>&1 || true
        git push origin ":refs/tags/$TAG" >/dev/null 2>&1 || true
        git tag -d "$TAG" >/dev/null 2>&1 || true
    else
        die "Verze $TAG už existuje. Zvyšte VERSION v kinosal/config.py (+ CHANGELOG.md), nebo použijte --znovu."
    fi
fi

# ---------- 4) balíčky sestavené tady ----------
rm -rf dist; mkdir -p dist
if command -v rpmbuild >/dev/null || command -v dnf >/dev/null; then
    info "Sestavuji RPM…"; bash build-rpm.sh >/tmp/kinosal-rpm.log 2>&1 && ok "RPM hotové" || warn "RPM se nepovedlo (viz /tmp/kinosal-rpm.log)"
fi
if command -v dpkg-deb >/dev/null; then
    info "Sestavuji DEB…"; bash build-deb.sh >/tmp/kinosal-deb.log 2>&1 && ok "DEB hotové" || warn "DEB se nepovedlo (viz /tmp/kinosal-deb.log)"
else
    info "dpkg-deb tu není – DEB doplní GitHub Actions."
fi

git tag -a "$TAG" -m "Kinosál $VER"
git push origin "$TAG"
ok "Tag $TAG nahrán – GitHub Actions začíná sestavovat."

# ---------- 5) vydání + nahrání místních balíčků ----------
if have_gh; then
    notes=$(awk -v v="## $VER" '$0==v{f=1;next} /^## /{f=0} f' CHANGELOG.md 2>/dev/null || true)
    [ -n "$notes" ] || notes="Kinosál $VER"
    gh release view "$TAG" -R "$REPO" >/dev/null 2>&1 || \
        gh release create "$TAG" -R "$REPO" --title "Kinosál $VER" --notes "$notes" --verify-tag
    files=(dist/*.rpm dist/*.deb)
    up=()
    for f in "${files[@]}"; do [ -f "$f" ] && up+=("$f"); done
    if [ ${#up[@]} -gt 0 ]; then
        gh release upload "$TAG" -R "$REPO" "${up[@]}" --clobber && ok "Přiloženo: ${up[*]##*/}"
    fi

    if [ "$WAIT" = 1 ]; then
        info "Čekám na GitHub Actions (Windows instalátor ~10 min, Ctrl+C = nečekat)…"
        sleep 15
        id=$(gh run list -R "$REPO" -w release.yml -L 1 --json databaseId -q '.[0].databaseId' 2>/dev/null || true)
        if [ -n "$id" ]; then
            if gh run watch "$id" -R "$REPO" --exit-status; then
                ok "Sestavení na GitHubu dokončeno."
            else
                warn "Část sestavení selhala. Chybový výpis:"
                gh run view "$id" -R "$REPO" --log-failed 2>/dev/null | tail -60 || true
                warn "Co se povedlo, je ve vydání i tak. Výpis znovu: ./\"nahraj na git.sh\" --stav"
            fi
        else
            warn "Actions se nespustily – zkontrolujte, že jsou povolené: https://github.com/$REPO/actions"
        fi
    fi
    echo
    gh release view "$TAG" -R "$REPO" --json assets -q '.assets[].name' 2>/dev/null | sed 's/^/   📦 /' || true
    ok "Vydání: https://github.com/$REPO/releases/tag/$TAG"
else
    warn "Bez gh nelze vytvořit vydání ani přiložit místní balíčky – vše udělají GitHub Actions."
    echo "   Průběh: https://github.com/$REPO/actions"
fi
