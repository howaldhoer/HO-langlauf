"""Parser für den Intermaps-Schneebericht der Hörnerdörfer (verlinkt von hoernerdoerfer.de).

Je Loipe gibt es nur Name, Länge und ein Status-Symbol. Die Seite hat einen
einzigen Zeitstempel („Letzte Aktualisierung“), der eher den Erzeugungszeitpunkt
der Seite als den Meldezeitpunkt der einzelnen Loipe angibt.
"""

from __future__ import annotations

import html
import re
from datetime import datetime

SEITE = "https://sdds4.intermaps.com/hoernerdoerfer_srm/hoernerdoerfer.aspx"

# Symbol-IDs laut Legende der Seite
SYMBOL = {"169": "offen", "94": "geschlossen"}

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _text(f: str) -> str:
    return _WS.sub(" ", html.unescape(_TAG.sub(" ", f))).strip()


def _zahl(t: str | None) -> float | None:
    if not t:
        return None
    m = re.search(r"([\d.,]+)", t)
    if not m:
        return None
    try:
        return float(m.group(1).replace(".", "").replace(",", "."))
    except ValueError:
        return None


def parse_seite(seite: str) -> dict:
    """{'seitenstand': iso|None, 'loipen': [...], 'skigebiete': [...]}."""
    stand = None
    if m := re.search(r"Letzte Aktualisierung:\s*(\d{1,2})\.(\d{1,2})\.(\d{4})\s*-\s*(\d{1,2}):(\d{2})", _text(seite)):
        tag, monat, jahr, std, minute = (int(x) for x in m.groups())
        try:
            stand = datetime(jahr, monat, tag, std, minute).isoformat()
        except ValueError:
            stand = None

    loipen = []
    abschnitt = re.search(r"<h2>\s*Loipen[^<]*</h2>(.*?)(?=<h2>|$)", seite, re.S)
    if abschnitt:
        teil = abschnitt.group(1)
        # nach Ortsüberschriften (h3) aufteilen
        for ort_m in re.finditer(r"<h3>(.*?)</h3>(.*?)(?=<h3>|$)", teil, re.S):
            ort = _text(ort_m.group(1))
            for item in re.finditer(r'<div class="list-item">(.*?)</div>', ort_m.group(2), re.S):
                inhalt = item.group(1)
                sym = re.search(r'icon_set/(\d+)\.png', inhalt)
                spans = re.findall(r"<span[^>]*>(.*?)</span>", inhalt, re.S)
                if not spans:
                    continue
                name = _text(spans[0])
                km = _zahl(_text(spans[1])) if len(spans) > 1 else None
                code = sym.group(1) if sym else None
                loipen.append(
                    {
                        "ort": ort,
                        "name": name,
                        "km": km,
                        "symbol": code,
                        "status": SYMBOL.get(code, "unbekannt"),
                    }
                )

    skigebiete = []
    for zeile in re.finditer(r"<tr[^>]*>(.*?)</tr>", seite, re.S):
        zellen = [_text(z) for z in re.findall(r"<td[^>]*>(.*?)</td>", zeile.group(1), re.S)]
        if len(zellen) >= 7 and re.search(r"cm", zellen[2] if len(zellen) > 2 else ""):
            hoehen = [int(x) for x in re.findall(r"\d+", zellen[2])]
            skigebiete.append(
                {
                    "name": zellen[0],
                    "schnee_min_cm": min(hoehen) if hoehen else None,
                    "schnee_max_cm": max(hoehen) if hoehen else None,
                    "langlauf": zellen[6] if len(zellen) > 6 else None,
                }
            )
    return {"seitenstand": stand, "loipen": loipen, "skigebiete": skigebiete}
