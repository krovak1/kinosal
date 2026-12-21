"""Chytřejší rozpoznání filmů: čištění názvů, pořadí dílu, tolerance překlepů, překlady (SK/EN/…),
kolekce (Big Man 1–6, Ace Ventura 1–2…). Stejný algoritmus má Android (Recognize.kt)."""
import difflib
import re
import unicodedata

VERSION = 2          # při změně se soubory, které se nepodařilo rozpoznat, zkusí znovu

JUNK_WORDS = (
    "2160p 1080p 1080i 720p 576p 480p 4k uhd bluray blu ray bdrip brrip bdremux webdl web dl webrip web hdtv hdrip "
    "dvdrip dvdscr dvd5 dvd9 dvd tvrip satrip vhsrip vhs camrip cam ts x264 x265 h264 h265 hevc avc xvid divx "
    "aac ac3 eac3 dd51 ddp51 dts truehd atmos hdr10 hdr dv dovi remux proper repack extended unrated limited "
    "internal retail converted convert axxo fxg klaxxon diamond ctu maxspeed yify yts rarbg ettv eztv "
    "cz sk en eng cze czech slovak dabing dab cesky titulky tit subs sub multi dual audio cd1 cd2 cd3 "
    "part1 part2 sample final complete remastered directors cut 25fps 23976 avi mkv mp4"
).split()
_JUNK = set(JUNK_WORDS)
_ROMAN = {"i": 1, "ii": 2, "iii": 3, "iv": 4, "v": 5, "vi": 6, "vii": 7, "viii": 8, "ix": 9, "x": 10}
_ROMAN_OUT = {v: k.upper() for k, v in _ROMAN.items()}
_PART = re.compile(r"^(?:part|cast|dil|díl|část|diel|pt|vol|chapter|kapitola)$", re.I)


def norm(s):
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    s = s.replace("&", " and ")
    return re.sub(r"[^a-z0-9]+", " ", s).strip()


def _tokens(s):
    s = re.sub(r"[\[{][^\]}]*[\]}]", " ", s or "")
    s = re.sub(r"(?<=[a-zA-Z])(?=\d{1,2}(?:\D|$))", " ", s)       # „ventura1“ → „ventura 1“, „bigman3“
    return norm(s).split()


def clean(title):
    """Název bez technických slov (DVDRip, aXXo, _converted, CZ dabing…). Za prvním technickým slovem se usekne."""
    toks = _tokens(title)
    out = []
    for i, t in enumerate(toks):
        if t in _JUNK and i > 0:
            break
        if t in _JUNK:
            continue
        out.append(t)
    return " ".join(out).strip()


def analyze(title):
    """→ {'full', 'base', 'num', 'sub'}: „Ace Ventura 2 Volani divociny“ → base „ace ventura“, num 2, sub „volani divociny“."""
    toks = clean(title).split()
    num, base, sub = None, toks, []
    for i, t in enumerate(toks):
        if i == 0:
            continue
        n = None
        if t.isdigit() and 1 <= int(t) <= 20 and len(t) <= 2:
            n = int(t)
        elif t in _ROMAN and t != "i" and (t != "x" or i == len(toks) - 1) and (t != "v" or i == len(toks) - 1):
            n = _ROMAN[t]
        if n is not None:
            b = toks[:i]
            if b and _PART.match(b[-1]) and len(b) > 1:
                b = b[:-1]
            num, base, sub = n, b, toks[i + 1:]
            break
    return {"full": " ".join(toks), "base": " ".join(base), "num": num, "sub": " ".join(sub)}


def _strip_num(n):
    """Název kandidáta bez čísla dílu a podtitulu („Ace Ventura 2: Volání divočiny“ → „ace ventura“)."""
    s = re.split(r"\s*[:–\-]\s+|\s*:\s*", n or "", maxsplit=1)[0]
    return analyze(s)["base"]


def _ratio(a, b):
    if not a or not b:
        return 0.0
    r = difflib.SequenceMatcher(None, a, b).ratio()
    r2 = difflib.SequenceMatcher(None, a.replace(" ", ""), b.replace(" ", "")).ratio()   # „bigman“ ~ „big man“
    return max(r, r2)


def similarity(info, name):
    """0..1 – jak moc název kandidáta odpovídá rozpoznanému názvu souboru."""
    n = norm(name)
    if not n:
        return 0.0
    full, base = info["full"], info["base"]
    s = max(_ratio(full, n), _ratio(base, _strip_num(name)) * 0.97)
    if info["sub"]:
        s = max(s, _ratio(f"{base} {info['sub']}", n), _ratio(info["sub"], n) * 0.9)
    # začátek sedí („ace ventura“ v „ace ventura zvireci detektiv“)
    if base and len(base) >= 4 and (n.startswith(base + " ") or n == base):
        s = max(s, 0.86)
    return s


def num_in(name):
    """Číslo dílu obsažené v názvu kandidáta (2, II…), jinak None."""
    for t in _tokens(name)[1:]:
        if t.isdigit() and len(t) <= 2 and 1 <= int(t) <= 20:
            return int(t)
        if t in _ROMAN and t not in ("i", "v", "x"):
            return _ROMAN[t]
    return None


def queries(info, max_q=16):
    """Pořadí dotazů do TMDB: od nejpřesnějšího po tolerantní k překlepům a slepeným slovům."""
    full, base, num, sub = info["full"], info["base"], info["num"], info["sub"]
    out = []

    def add(q):
        q = q.strip()
        if q and len(q) >= 2 and q not in out:
            out.append(q)
    add(full)
    if num:
        add(f"{base} {num}")
        add(f"{base} {_ROMAN_OUT.get(num, num)}")
    if sub:
        add(f"{base} {sub}")
        add(sub)
    add(base)
    words = base.split()
    # slepené slovo („bigman“ → „big man“)
    if len(words) == 1 and 5 <= len(words[0]) <= 12:
        w = words[0]
        mid = len(w) // 2
        for k in sorted(range(2, len(w) - 1), key=lambda k: abs(k - mid))[:4]:
            add(f"{w[:k]} {w[k:]}")
    # překlep / chybějící písmeno: slovo zkrácené na začátek (TMDB hledá i podle začátku slov)
    for i, w in enumerate(words):
        if len(w) < 4:
            continue
        for k in (len(w) - 1, 2):
            rest = words[:i] + [w[:k]] + words[i + 1:]
            add(" ".join(rest))
    if len(words) >= 2:
        for i in range(len(words)):
            add(" ".join(words[:i] + words[i + 1:]))
    if len(words) >= 2:          # poslední šance: jednotlivá delší slova (kvůli návrhům)
        for w in sorted((w for w in words if len(w) >= 5), key=len, reverse=True)[:2]:
            add(w)
    return out[:max_q]


GOOD = 0.80        # dost dobrá shoda – dál nehledat
ACCEPT = 0.66      # minimální shoda pro přiřazení


def score(info, hit, year, names_extra=()):
    names = [hit.get("title") or hit.get("name") or "", hit.get("original_title") or hit.get("original_name") or ""]
    names += list(names_extra)
    sim = max(similarity(info, n) for n in names if n) if any(names) else 0.0
    sc = sim
    ry = (hit.get("release_date") or hit.get("first_air_date") or "")[:4]
    if year and ry.isdigit():
        d = abs(int(ry) - int(year))
        sc += 0.15 if d == 0 else (0.05 if d == 1 else -0.12)
    n = num_in(names[0]) or num_in(names[1])
    if info["num"] and info["num"] > 1:
        sc += 0.06 if n == info["num"] else (-0.05 if n else 0)
    elif n and n > 1:
        sc -= 0.05
    sc += min(hit.get("popularity") or 0, 100) / 2000      # max +0.05
    return sim, sc


def best(info, year, search, alt_titles=None, max_q=16, out=None):
    """search(query, year) → výsledky TMDB; alt_titles(hit) → další názvy (překlady SK/EN/…, alternativní).
    Vrací (hit, sim) nebo (None, 0)."""
    best_hit, best_sim, best_sc = None, 0.0, -9
    seen = {}
    for qi, q in enumerate(queries(info, max_q)):
        res = search(q, year) or []
        if not res and year:
            res = search(q, None) or []
        for pos, r in enumerate(res[:12]):
            if r.get("id") in seen:
                continue
            sim, sc = score(info, r, year)
            sc -= pos * 0.004 + qi * 0.003
            seen[r.get("id")] = (r, sim, sc)
            if sc > best_sc:
                best_hit, best_sim, best_sc = r, sim, sc
        if best_sim >= GOOD:
            break
    if best_sim < GOOD and alt_titles and seen:
        # název v jiném jazyce (slovenský, anglický, pracovní…) – porovnat s překlady nejlepších kandidátů
        top = sorted(seen.values(), key=lambda t: -((t[0].get("popularity") or 0) / 100 + t[2]))[:4]
        for r, _sim, _sc in top:
            try:
                extra = alt_titles(r) or []
            except Exception:
                extra = []
            sim, sc = score(info, r, year, extra)
            if sim > best_sim:
                best_hit, best_sim, best_sc = r, sim, sc
            if best_sim >= GOOD:
                break
    if out is not None:
        # nejpravděpodobnější kandidáti – nabídnou se, když si program není jistý
        ranked = sorted(seen.values(), key=lambda t: -t[2])
        if best_hit is not None:
            ranked.sort(key=lambda t: t[0] is not best_hit)
        out.extend(r for r, sim, _sc in ranked[:5] if sim >= 0.35)
    if best_sim < ACCEPT:
        return None, best_sim
    return best_hit, best_sim


def same_series(a, b):
    """Patří dva rozpoznané názvy ke stejné řadě filmů (Bigman 1 / Big Man 3 / bigman4 converted)?"""
    return bool(a["base"]) and bool(b["base"]) and _ratio(a["base"], b["base"]) >= 0.86
