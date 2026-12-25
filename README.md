# Kinosál

[![Vydání](https://img.shields.io/github/v/release/krovak1/kinosal?label=sta%C5%BEen%C3%AD)](https://github.com/krovak1/kinosal/releases/latest)
[![Sestavení](https://github.com/krovak1/kinosal/actions/workflows/release.yml/badge.svg)](https://github.com/krovak1/kinosal/actions)

**Ke stažení:** [Releases](https://github.com/krovak1/kinosal/releases/latest) – RPM (Fedora), DEB (Ubuntu/Debian),
instalátor pro Windows (NSIS) a přenosná verze pro Windows.

Přehrávač filmů a seriálů pro Linux a Windows ve stylu **Infuse**: vezme videa ze **Samba serveru**
(NAS, sdílená složka ve Windows), sám rozpozná filmy a seriály, stáhne plakáty, popisy, herce
a názvy dílů z **TMDB** a přehrává přes **libmpv** (MKV, HEVC, 4K, HDR, DTS… s HW akcelerací)
**přímo v okně aplikace** (OpenGL render API – funguje na Waylandu i X11 i ve Windows).

## Funkce
- Knihovna **Filmy / Seriály** s plakáty, filtrem podle žánru, řazením a hledáním
- **Domů**: Pokračovat ve sledování, Další díly, Nově přidané
- Detail filmu: pozadí, popis, hodnocení, režie, herci, více verzí jednoho filmu
- Detail seriálu: řady, díly s náhledy a popisy, „Přehrát další díl“
- **Stránka herce / režiséra** – klik na herce (nebo režiséra, tvůrce) ukáže fotku, životopis,
  všechny filmy a seriály z vaší knihovny, kde hraje, a jeho další tvorbu z TMDB
- **Složky** – procházení sdílených složek a přehrání videa přímo ze složky
- Klik na **žánr** v detailu otevře knihovnu vyfiltrovanou na ten žánr
- **Řazení**: A–Z / Z–A (česká abeceda), rok nejnovější/nejstarší, hodnocení, délka, naposledy
  přidané, naposledy sledované; filtr Nezhlédnuté / Rozkoukané / Zhlédnuté (pamatuje si se)
- Pamatuje si pozici, označí zhlédnuté, automaticky pustí další díl
- Titulky ze stejné složky (`.srt`, `.ass`…) se načtou samy, preferuje češtinu/slovenštinu
- **Opravit shodu** – vybrat jiný titul z TMDB (u dílu platí pro celý seriál); uloží se hned,
  i když zrovna běží skenování knihovny
- **Mini přehrávač** – Zpět / Esc video nezastaví, ale zmenší do rohu; dál hraje při procházení
  knihovny. Klik na video ho zvětší, ✕ ho vypne (pozice se uloží)
- **Upravit metadata** – název, rok, žánry, popis, hodnocení, vlastní plakát a pozadí,
  tlačítko **Najít v databázi** vyplní vše z TMDB a přepojí titul; u dílu
  „Celý seriál → Upravit metadata seriálu“ změní celý seriál. Ruční úpravy přežijí nové stažení z TMDB.
- **Upravit díl** – číslo řady/dílu, název, popis; **Přesunout díl** do jiného seriálu
- **Tmavý i světlý režim** (nebo podle systému), přepínání za běhu

## Vydání nové verze (pro vývojáře)
1. Zvýšit `VERSION` v `kinosal/config.py` a doplnit `CHANGELOG.md`
2. `./"nahraj na git.sh" --vydani` – nahraje kód a vytvoří tag `vX.Y.Z`
   (nebo nahrát kód a na webu *Releases → Draft a new release → tag vX.Y.Z → Publish*)
3. GitHub Actions (`.github/workflows/release.yml`) sestaví RPM (Fedora), DEB, Windows instalátor (NSIS)
   a přenosnou verzi a přiloží je k vydání. Lze spustit i ručně v záložce *Actions*.

## Instalace
**Linux** (Fedora, Ubuntu/KDE Neon, Arch/Manjaro):
```bash
./install.sh        # nainstaluje závislosti a přidá Kinosál do nabídky aplikací
./spustit.sh        # nebo spustit rovnou ze složky
./build-rpm.sh      # RPM balíček → dist/
./build-deb.sh      # DEB balíček → dist/
```
**Windows**: `install.bat` (nainstaluje Python moduly, stáhne `libmpv-2.dll`, vytvoří zástupce),
`spustit.bat`, `build-windows.bat` (PyInstaller + NSIS instalátor).

## První spuštění
1. **Přidat Samba zdroj** – server, sdílení, (složka), jméno a heslo. Lze vložit i cestu
   `\\server\sdileni\Filmy` nebo `smb://server/sdileni/Filmy`. Tlačítko *Otestovat připojení*.
2. **TMDB klíč** (zdarma): účet na themoviedb.org → Nastavení → API → vytvořit klíč.
   Vložit do *Nastavení → Metadata*. Funguje „API Key“ i „Read Access Token“.
3. **Aktualizovat knihovnu** (F5).

Tip k pojmenování: `Filmy/Název (Rok)/soubor.mkv`, `Seriály/Název/Season 01/Název.S01E02.mkv`.

## Přehrávání mimo domov

1. Na počítači, který je doma pořád zapnutý: Nastavení → **Mimo domov** → **Server**, přihlásit k pCloudu nebo OneDrivu
   a zaškrtnout spouštění po přihlášení do počítače.
2. Na notebooku (nechat **Klient**) a v mobilu se přihlásit ke stejnému účtu.
3. Venku stačí dát Přehrát. Server doma video nahraje do cloudu, Kinosál ukáže průběh a pak ho přehraje.
   Tlačítkem **☁ Do cloudu** jde film připravit předem.

Původní soubor se nepřevádí; zmenšování je volitelné a potřebuje program ffmpeg. Videa se z cloudu mažou po 14 dnech.

## Ovládání přehrávače
Video hraje přímo v okně, ovládací lišta se po 3 s nečinnosti skryje (pohyb myší ji vrátí).
Mezerník / klik pauza · ← −10 s · → +30 s (Shift ±1 min) · ↑/↓ nebo kolečko hlasitost ·
F / dvojklik celá obrazovka · A zvuková stopa · S titulky · M ztlumit · N další díl ·
Esc opustit celou obrazovku / zmenšit do rohu · Q zavřít (pozice se uloží). V menu Titulky je i velikost a posun titulků.

## Kde jsou data
Linux: nastavení `~/.config/kinosal`, knihovna `~/.local/share/kinosal`, cache `~/.cache/kinosal`.
Windows: `%APPDATA%\Kinosal`, `%LOCALAPPDATA%\Kinosal`.
Hesla k Sambě jsou v `settings.json` (práva jen pro vlastníka).

## Licence
GPL-2.0-or-later. Přibalený `vendor/mpv.py` (python-mpv) je pod GPLv2+/LGPLv2.1+.
Data o filmech poskytuje TMDB – tento produkt používá TMDB API, ale není jím podporován ani certifikován.
