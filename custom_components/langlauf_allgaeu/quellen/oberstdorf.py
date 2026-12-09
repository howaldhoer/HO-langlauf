"""Parser für den Oberstdorfer Wintersportbericht (Tourismus Oberstdorf, Tramino-CMS).

Je Loipe: Status-Symbol (offen / teilweise / zu / achtung / keine), Name mit
Kennbuchstabe (A–K), Länge und optional ein INFO-Text („2,0km Loipe (FT/KT) im
Stadionbereich präpariert“). Zeitstempel gibt es nur für den ganzen Bericht
(„Infrastruktur Stand: …“). Nutzung für den privaten Gebrauch ist mit dem
Betreiber abgeklärt.
"""

from __future__ import annotations

import html as _html
import re
from datetime import datetime

SEITE = "https://www.oberstdorf.de/sommer/alpininfo/wintersportbericht/"
NAME = "Oberstdorf Tourismus (Wintersportbericht)"

SYMBOL = {"offen": "offen", "teilweise": "teilweise", "zu": "geschlossen", "achtung": "achtung", "keine": "keine_angabe"}

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _text(f: str) -> str:
    return _WS.sub(" ", _html.unescape(_TAG.sub(" ", f))).strip()


def _km(t: str | None) -> float | None:
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*km", t or "")
    return float(m.group(1).replace(",", ".")) if m else None


def _stand(seite: str) -> str | None:
    t = _text(seite)
    m = re.search(r"Infrastruktur\s+Stand:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})", t) or re.search(
        r"Stand:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s+(\d{1,2}):(\d{2})", t
    )
    if not m:
        return None
    tag, monat, jahr, std, minute = (int(x) for x in m.groups())
    try:
        return datetime(jahr, monat, tag, std, minute).isoformat()
    except ValueError:
        return None


def technik_aus_info(info: str | None) -> tuple[bool | None, bool | None]:
    """(skating, klassisch) laut INFO-Text; None = keine Angabe. FT = freie Technik, KT = klassisch."""
    if not info:
        return None, None
    t = info.upper()
    sk = bool(re.search(r"\bFT\b|SKATING|FREI", t))
    kl = bool(re.search(r"\bKT\b|KLASS", t))
    if not sk and not kl:
        return None, None
    return sk, kl


def parse_seite(seite: str) -> dict:
    """{'seitenstand': iso|None, 'loipen': [{fid, name, buchstabe, km, status, info, url, km_praepariert}]}"""
    loipen = []
    # Die Seite hat gleich gebaute Tabellen für Winterwandern, Rodeln, Parkplätze …
    # – nur den Abschnitt unter der Überschrift „Loipen“ lesen.
    abschnitt = re.search(r"<h4>\s*Loipen\s*</h4>(.*?)(?=<h4>|$)", seite, re.S)
    if not abschnitt:
        return {"seitenstand": _stand(seite), "loipen": [], "hinweis": None}
    teil = abschnitt.group(1)
    hinweis_m = re.search(r'<div class="infotext2">(.*?)</div>', teil, re.S)
    for zeile in re.finditer(r'<tr[^>]*data-fid="(\d+)"[^>]*>(.*?)</tr>', teil, re.S):
        fid, inhalt = zeile.groups()
        sym = re.search(r"/gfx/wsb/([a-z]+)\.png", inhalt)
        zellen = re.findall(r"<td[^>]*>(.*?)</td>", inhalt, re.S)
        if len(zellen) < 3:
            continue
        name_teil = zellen[1]
        info_m = re.search(r"<span[^>]*>(.*?)</span>", name_teil, re.S)
        info = _text(info_m.group(1)) if info_m else None
        if info:
            info = re.sub(r"^INFO:\s*", "", info).strip() or None
        name = _text(re.sub(r"<span[^>]*>.*?</span>", "", name_teil, flags=re.S))
        if not name:
            continue
        url_m = re.search(r'href="\s*([^"]+?)\s*"', name_teil)
        b = re.search(r"\(([A-K])\)\s*$", name)
        verb = re.search(r"\(([A-K])\s*-\s*([A-K])\)\s*$", name)
        loipen.append(
            {
                "fid": fid,
                "name": name,
                "buchstabe": b.group(1) if b else None,
                "verbindung": f"{verb.group(1)}-{verb.group(2)}" if verb else None,
                "km": _km(_text(zellen[2])),
                "status": SYMBOL.get(sym.group(1) if sym else "", "unbekannt"),
                "info": info,
                "km_praepariert": _km(info) if info else None,
                "url": url_m.group(1) if url_m else None,
            }
        )
    return {"seitenstand": _stand(seite), "loipen": loipen, "hinweis": _text(hinweis_m.group(1)) if hinweis_m else None}
