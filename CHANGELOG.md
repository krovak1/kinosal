# Změny

## 2.7.5
- **Jedna volba pro všechna data** (Nastavení → Mimo domov nebo Metadata → Data Kinosálu → Změnit): vyberete cloud, přihlásíte se
  a vyberete složku, třeba `Databáze/Kinosál`. Je v ní databáze, metadata, nastavení i videa na cestu, v kořeni nic nevzniká
- Složku jde vybrat **i na OneDrivu** (chce to jedno nové přihlášení), dřív jen ve složce aplikace
- Nastavení ukazuje skutečnou cestu k databázi (dřív u cloudu vždy „složka Kinosal“)

## 2.7.4
- **Výběr složky v pCloudu**: po připojení si složku vyberete klikáním, později ji změníte v Nastavení → Mimo domov →
  **Změnit složku…**. Přesune se i s obsahem a ostatní zařízení si ji najdou sama (mobil od verze 2.6.2)
- Nově se nabízí `Databáze/Kinosál`, ne složka v kořeni pCloudu

## 2.7.3
- **OneDrive**: oprava čtení souborů – po přihlášení Kinosál hlásil „Přihlášení k OneDrivu neplatí“ a server přes něj
  nevyřizoval požadavky. Případné další chyby OneDrivu teď ukáže i s důvodem

## 2.7.2
- Nastavení → Mimo domov: **Výchozí cloud** (vždy se zeptat / pCloud / OneDrive / kde je víc místa). S vybraným cloudem se
  video mimo domov začne nahrávat hned po stisku Přehrát, bez potvrzování
- **Přihlášení k OneDrivu na čerstvých Windows**: chyběl kořenový certifikát Microsoftu, teď je součástí Kinosálu
- Když se přihlášení ke cloudu nepovede, Kinosál ukáže důvod (dřív okno jen zmizelo)
- Windows: oprava občasného pádu při spuštění videa

## 2.7.1
- Windows: přehrávač se načte i na počítači bez ovladače grafické karty s Vulkanem (server, virtuální stroj) – dřív hlásil
  „Chybí libmpv“. Potřebná knihovna je teď součástí instalace

## 2.7.0
- **Přehrávání mimo domov přes pCloud nebo OneDrive** (notebook i mobil): doma se hraje přímo ze serveru jako dosud. Když
  server není vidět, Kinosál nabídne nahrání do cloudu – počítač doma video nahraje a odtud se přehraje jako stream
- Nastavení → **Mimo domov**: „Tento počítač je Klient / Server“. Pořád jeden program; server jen navíc vyřizuje požadavky,
  jinak je to běžný přehrávač. Serverem je vždy jen jeden počítač, při označení jiného se původní přepne na klienta
- pCloud a OneDrive jsou přímo v Kinosálu, na server není potřeba nic dalšího instalovat
- **☁ Do cloudu** v detailu a v menu: připravit film předem na cestu; u seriálů se další díl chystá sám
- Výpadek signálu nebo změna sítě: přehrávání počká a naváže od stejného místa
- Videa v cloudu se mažou po **14 dnech** (nastavitelné), ručně z PC i mobilu; volitelné zmenšení přes grafickou kartu
- **Databáze i v pCloudu nebo na OneDrivu**, takže se rozkoukané slaďuje i mimo domov
- Server běží v oznamovací oblasti, může se spouštět po přihlášení a nenechá počítač usnout. Na Linuxu i bez okna:
  `kinosal --server` a služba `systemctl --user enable --now kinosal-server`
- Oprava vzácného pádu při úlohách na pozadí

## 2.6.0
- **Společná databáze knihovny na NASu** (PC ↔ Android ↔ další zařízení), ve složce zvolené pro databázi sledování:
  - **rozpoznané filmy a seriály** včetně ručních oprav – co se rozpoznalo na jednom zařízení, druhé převezme bez hledání
  - **metadata z TMDB** (popisy, herci, díly, kolekce) a **plakáty a fotky** – stahují se jen jednou, pro všechna zařízení
  - **společné nastavení**: zdroje (Samba), TMDB klíč, jazyk, karta Domů – změna na jednom zařízení se převezme na ostatních
  - záloha ostatního nastavení (motiv, přehrávání, titulky…) zvlášť pro PC a pro Android
- **Čistá instalace**: na úvodní obrazovce „⟲ Obnovit z databáze na NASu“ → vyberete složku → převezme se vše
  (nastavení, zdroje, knihovna, metadata, obrázky, rozkoukané) bez stahování z TMDB
- Když NAS neodpovídá, na 5 minut se nepoužívá a vše jde postaru přímo z TMDB

## 2.5.1
- Databáze sledování: **při prvním spuštění (nebo po přidání prvního zdroje) se zeptá, do které složky na NASu ji
  ukládat** – na všech zařízeních vyberte stejnou (soubory jsou v její podsložce `kinosal-sync`);
  změna kdykoli v Nastavení → Metadata → „Vybrat složku…“

## 2.5.0
- **Databáze sledování na NASu** společná pro PC i Android (a další počítače): složka `.kinosal/sync`
  na sdílení NASu, každé zařízení má svůj soubor (žádné kolize při současném zápisu)
- Sdílí se **pokračovat od** a **zhlédnuté / nezhlédnuté**; vyhrává novější změna
- Párování podle TMDB (funguje i pro jinou verzi souboru nebo jinak nastavený zdroj) a podle cesty ve sdílení
- Synchronizace při spuštění, po přehrávání, při návratu do aplikace (Android) a každé 3 minuty (PC)
- Nastavení: výběr sdílení s databází, „Sladit teď“, přehled ostatních zařízení a času jejich poslední změny
- Nahrazuje starý soubor `.kinosal-sync.json` v kořeni zdroje

## 2.4.1
- Oprava: chyba „wrapped C/C++ object of type QComboBox has been deleted“ v detailu filmu s více soubory
  (výběr verze souboru se při překreslení tlačítek mazal)

## 2.4.0
- **Chytřejší rozpoznávání filmů** (stejně na PC i v Androidu):
  - ignoruje technické přípony v názvu (DVDRip, XviD, aXXo, _converted, CZ dabing, CD1…)
  - rozdělí slepená čísla („ventura1“, „bigman3“) a pozná pořadí dílu (2, II, Part 2…)
  - snese překlep nebo chybějící písmeno („ace vtura“, „Tianic“) i slepená slova („bigman“ → Big Man)
  - porovnává i se **slovenskými, anglickými a dalšími názvy** a alternativními názvy z TMDB
  - díly řad podle **kolekcí TMDB**: „Bigman 3“ = třetí film řady, „Ace Ventura 1“ = Zvířecí detektiv
- **Oprava shody platí pro celou řadu**: opravíte „Bigman 1“ a Bigman 2–6 se přiřadí samy (podle kolekce,
  nebo jako díly seriálu); ručně opravené soubory se nemění
- **Když si není jistý, nabídne nejpravděpodobnější možnosti**: u nerozpoznaných „Možná: …“ a okno **Návrhy shod**
  (zaškrtnout / vybrat jinou možnost / použít vše jedním klikem); v „Opravit shodu“ jsou nahoře ★ nejpravděpodobnější
- Návrhy shod: tlačítko „✨ Návrhy shod“ v sekci Nerozpoznané
- Soubory, které se dřív nepodařilo rozpoznat, se při příštím skenování zkusí znovu

## 2.3.0
- **Najít v síti** (jako v Androidu): automatické vyhledání Samba/Windows serverů a NAS v místní síti
  (porty 445/139, jména přes NetBIOS, DNS a mDNS), případně ruční zadání adresy.
- **Uložené přihlašovací údaje** pro každý server – příště se doplní a připojí samo (🔑 v seznamu),
  doplňují se i v ručním formuláři. Možnost přihlášení jako host.
- **Výběr více složek najednou**: strom sdílení a podsložek se zaškrtávátky, „Přidat označené (N)“ –
  každá složka = samostatný zdroj, už přidané se přeskočí, pak jedno skenování.
- Tlačítko „🔍 Najít v síti“ v Nastavení → Zdroje i na úvodní obrazovce; ruční přidání zůstává.
- Nová závislost: pysmb (výpis sdílení), záloha přes smbclient / net view.

## 2.2.0
- **Zobrazení knihovny jako v Androidu**: Velké plakáty, Malé plakáty, **Seznam** (malý plakát, rok, hodnocení,
  délka, žánry, průběh) a **Kompaktní seznam** (jen text) – přepínač vpravo nahoře ve Filmech, Seriálech,
  Nerozpoznaných, hledání i na Domů (řady se zobrazí pod sebou se „Zobrazit vše“); volba se pamatuje

## 2.1.0
- **Nastavitelná karta Domů** (✎ Upravit Domů): pořadí řad přetažením nebo šipkami, skrytí řad, vlastní řady
  podle žánru, nové řady Naposledy sledované, Nejlépe hodnocené filmy / seriály, Nezhlédnuté filmy,
  Náhodný výběr, Nerozpoznané; „Výchozí rozvržení“. Pravým tlačítkem na název řady: posunout / skrýt
- **Nerozpoznané soubory jen v sekci Nerozpoznané** – Filmy, Seriály i Domů ukazují jen rozpoznané
  (z TMDB nebo s ručně upraveným názvem); počet nerozpoznaných je dole v navigaci

## 2.0.0
- **Nový vzhled podle TV Watch 4.0** (stejný jako Stahovač, Strážce a Čistič): levá navigace s ikonami
  a akcentovým proužkem, sekce Nástroje, karty se zaoblenými rohy, přechodová tlačítka, zaoblené hledání
- **Tři motivy – Tmavý, Světlý, Mušle** (perleťový přechod); přepínač dole v navigaci nebo Nastavení → Vzhled
- **Barva zvýraznění** podle motivu nebo vlastní (tyrkysová, modrá, fialová, zelená, oranžová, růžová, červená)
- Vektorové ikony místo emoji

## 1.7.0
- **Další díl s odpočtem** („Další díl za 10 s“ – Přehrát hned / Zrušit), délka v Nastavení → Přehrávání
- **Přeskočit úvod**: tlačítko podle kapitoly „Intro/Opening/Úvod“, nebo úvod označený ručně u seriálu
  (⚙ Možnosti → Úvod seriálu: Začátek = teď / Konec = teď) – platí pro všechny díly; klávesa I
- **Paměť zvuku a titulků u seriálu**: zvolená stopa / vypnuté titulky platí i pro další díly
- **⚙ Možnosti přehrávání** (klávesa O): rychlost, časovač vypnutí (i „po tomto dílu“), posun titulků
  a zvuku, velikost, výška a styl titulků
- **📺 Přehrát v televizi**: DLNA (chytré TV) a Chromecast (s balíčkem pychromecast), čas a pauza z Kinosálu
- **Titulky z OpenSubtitles** (💬 Titulky → Hledat titulky na internetu) – vlastní API klíč v Nastavení → Titulky
- **Kolekce** (Matrix 1–3, Rocky…) a řady podle žánrů na Domů; kolekce otevře filmy seřazené podle roku
- **Aktualizace knihovny na pozadí** (každou hodinu … jednou denně) s oznámením „nové v knihovně“
- **Kontrola nové verze** na GitHubu při spuštění (jednou denně) a tlačítkem v Nastavení → Ostatní
- **Režim TV**: vše 1,6× větší, celá obrazovka, ovládání šipkami a Enterem (Nastavení → Ostatní); F11 = celá obrazovka

## 1.6.1
- Oprava: v balíčcích 1.6.0 chyběl modul společného průběhu (chyba „No module named 'kinosal.sync'“)

## 1.6.0
- Společný průběh sledování s Android verzí: rozkoukané a zhlédnuté se sdílí přes soubor
  `.kinosal-sync.json` v kořeni zdroje (Nastavení → Sdílet průběh sledování). Sladí se po spuštění,
  po aktualizaci knihovny a po zavření přehrávače.

## 1.5.2
- Oprava chyby „'NoneType' object has no attribute 'data'“ při dvojkliku na složku v sekci Složky
  (akce se spouštěla dvakrát); epizoda se po dvojkliku už nespouští dvakrát

## 1.5.1
- Přehrávání po výpadku spojení se serverem (server zavřel nečinné spojení, změna sítě): streamer zahodí
  staré spojení a připojí se znovu, místo chyby

## 1.5.0
- Nová sekce **📁 Složky** v levém panelu: procházení sdílených složek na serverech (zdroje → složky → videa)
  s velikostí a průběhem sledování; dvojklik na video ho přehraje, i když ještě není v knihovně;
  Backspace / „Nahoru“ o složku výš

## 1.4.1
- Oprava úniku připojení k databázi při přehrávání (každé přetočení otevřelo nové a po delším sledování
  docházely systémové prostředky – „too many open files“)
- Vlákna skenu a metadat po sobě zavírají připojení
- Nastavení → Metadata: „Aktualizovat knihovnu při každém spuštění“ (u velké knihovny lze vypnout)

## 1.4.0
- Velké knihovny (20 000 souborů): paměť na plakáty omezená (dřív mohla přesáhnout 1 GB a shodit aplikaci),
  sken bez kvadratického zpomalení, rychlejší překreslování seznamů a dílů
- Názvy a náhledy dílů z TMDB se stahují hned při rozpoznání, ne až na konci skenu
- Název dílu z názvu souboru („S01E02 - Angláni jsou tady“), když TMDB název nemá; doplní se i do už
  naskenované knihovny
- Oprava pádu při zavírání aplikace během stahování plakátů
- GitHub: každé nahrání spustí kontrolní sestavení, vydání jde vytvořit i na webu (Releases → Publish)

## 1.3.2
- Oprava náhodných pádů: chyba při kliknutí už neshodí celou aplikaci (zapíše se do logu a zobrazí upozornění)
- Vlákna na pozadí (herec, hledání v TMDB, test připojení) se už nezničí za běhu
- Stahování plakátů: úlohy se nemohou uvolnit předčasně
- Záznam pádů: ~/.cache/kinosal/kinosal.log a crash.log (log max. 2 MB)

## 1.3.1
- Oprava: videa s čárkou v názvu („Haló, haló!“) hlásila „Invalid value for mpv parameter“ a nešla přehrát
- Vydání na GitHubu: vytvoří se i když část sestavení selže; skript „nahraj na git.sh“ umí --znovu, --stav,
  sloučí změny z webu, sám přiloží RPM/DEB sestavené na PC a počká na výsledek GitHub Actions
- Windows sestavení: spolehlivější rozbalení libmpv (7-Zip)

## 1.3.0
- Stránka herce / režiséra / tvůrce: fotka, životopis, všechny tituly z knihovny i další tvorba z TMDB
- Klikací herci, režiséři, tvůrci a žánry v detailu
- Řazení A–Z / Z–A (česká abeceda), podle roku, hodnocení, délky, naposledy přidaného a sledovaného
- Filtr „Rozkoukané“, řazení a filtr se pamatují
- Klik na vybranou položku menu vrátí na seznam

## 1.2.1
- Mini přehrávač: viditelná lišta s ✕ (zavřít), ⤢ (zvětšit) a pauzou

## 1.2.0
- Mini přehrávač – Zpět/Esc zmenší video do rohu, hraje dál při procházení knihovny
- „Najít v databázi“ v úpravě metadat
- Oprava shody se uloží hned, i během skenování; plakáty naskakují průběžně

## 1.1.0
- Přehrávač přímo v okně aplikace (libmpv přes OpenGL), vlastní ovládací lišta, celá obrazovka

## 1.0.0
- První verze: knihovna ze Samby, metadata z TMDB, ruční úpravy metadat, tmavý a světlý režim
