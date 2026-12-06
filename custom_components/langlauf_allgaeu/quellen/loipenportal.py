"""Parser für loipenportal.de/allgaeu (Stiftung Sicherheit im Skisport, Betreiberdaten).

Die Seite liefert je Loipe ein Element mit Datenattributen (Technik, Status-Code,
Zeitpunkt der letzten Meldung, Länge, Höhenmeter) und einen Statusblock mit
Freitext, „Zuletzt gespurt“ und „Stand“. Die Streckenverläufe stehen als
kodierte Polylinien in /data/alg/loipen_data.js.
"""

from __future__ import annotations

import html
import re
from datetime import datetime

BASIS = "https://www.loipenportal.de"
SEITE = BASIS + "/allgaeu"
GEOMETRIE = BASIS + "/data/alg/loipen_data.js"

# data-status: 1 = offen/gespurt, -1 = geschlossen, 0 = unbekannt, 2 = Hinweise beachten
STATUS = {1: "offen", -1: "geschlossen", 0: "unbekannt", 2: "hinweis"}

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _text(fragment: str | None) -> str:
    if not fragment:
        return ""
    fragment = re.sub(r"<!--.*?-->", " ", fragment, flags=re.S)
    return _WS.sub(" ", html.unescape(_TAG.sub(" ", fragment))).strip()


def _attr(block: str, name: str) -> str | None:
    m = re.search(rf'data-{name}="([^"]*)"', block)
    return html.unescape(m.group(1)) if m else None


def _zeit(text: str | None) -> str | None:
    """'01.12.2026 17:19:36' oder '1.12.26 17:19' -> ISO (lokale Zeit, ohne Zone)."""
    if not text:
        return None
    m = re.search(r"(\d{1,2})\.(\d{1,2})\.(\d{2,4})(?:\D+(\d{1,2}):(\d{2})(?::(\d{2}))?)?", text)
    if not m:
        return None
    tag, monat, jahr = int(m.group(1)), int(m.group(2)), int(m.group(3))
    if jahr < 100:
        jahr += 2000
    std, minute, sek = (int(x) if x else 0 for x in m.group(4, 5, 6))
    try:
        return datetime(jahr, monat, tag, std, minute, sek).isoformat()
    except ValueError:
        return None


def technik_aus_text(text: str) -> dict[str, bool]:
    """Hinweise im Freitext auf eine einzelne Technik erkennen."""
    t = text.lower()
    nur_skating = bool(re.search(r"(nur|ausschlie\w*)\s+(in\s+)?(freie[rn]?\s+technik|skating)", t)) or (
        ("freier technik" in t or "skating" in t) and "klassisch" not in t
    )
    nur_klassisch = bool(re.search(r"(nur|ausschlie\w*)\s+(f[üu]r\s+)?klassisch", t)) or (
        "klassisch" in t and "skating" not in t and "freie" not in t
    )
    return {"nur_skating": nur_skating and not nur_klassisch, "nur_klassisch": nur_klassisch and not nur_skating}


def parse_seite(seite: str) -> list[dict]:
    """Alle Loipen der Allgäu-Seite."""
    loipen = []
    bloecke = seite.split('<div class="track container-fluid filter-track"')[1:]
    for block in bloecke:
        block = block.split('<div class="greyDistance"></div>')[0]
        sid = _attr(block, "sid")
        if not sid:
            continue
        titel = re.search(r'class="track-title">\s*<a[^>]*>(.*?)</a>', block, re.S)
        zentrum = re.search(r'<h5 class="th5">(.*?)</h5>', block, re.S)
        status_html = re.search(r'id="nav-status\d+"[^>]*>(.*?)</div>\s*</div>', block, re.S)
        bemerkung = re.search(r'class="status_remarks">(.*?)</span>', block, re.S)
        spur = re.search(r'class="status_date_spur">(.*?)</span>', block, re.S)
        stand = re.search(r'class="status_date">(.*?)</span>', block, re.S)
        schwierigkeit = re.search(r'title="Technik \w+ - (\w+)"', block)
        try:
            code = int(_attr(block, "status") or 0)
        except ValueError:
            code = 0
        try:
            laenge_m = float(_attr(block, "laenge") or 0)
        except ValueError:
            laenge_m = 0
        bem = _text(bemerkung.group(1)) if bemerkung else ""
        loipen.append(
            {
                "sid": sid,
                "zid": _attr(block, "zid"),
                "name": _text(titel.group(1)) if titel else sid,
                "zentrum": _text(zentrum.group(1)) if zentrum else None,
                "klassisch": _attr(block, "klassisch") == "1",
                "skating": _attr(block, "skating") == "1",
                "status": STATUS.get(code, "unbekannt"),
                "status_code": code,
                "status_text": _text(status_html.group(1)) if status_html else "",
                "bemerkung": bem or None,
                "technik_hinweis": technik_aus_text(bem) if bem else None,
                "zuletzt_gespurt": _zeit(_text(spur.group(1))) if spur else None,
                "gemeldet_am": _zeit(_text(stand.group(1))) if stand else _zeit(_attr(block, "lastset")),
                "laenge_km": round(laenge_m / 1000, 2) if laenge_m else None,
                "anstieg_m": int(_attr(block, "tc") or 0) or None,
                "hoehendiff_m": int(_attr(block, "hd") or 0) or None,
                "schwierigkeit": schwierigkeit.group(1) if schwierigkeit else None,
            }
        )
    return loipen


def _dekodiere_polylinie(kodiert: str) -> list[list[float]]:
    """Google-Polylinien-Format -> [[lat, lon], ...]."""
    punkte, index, lat, lon = [], 0, 0, 0
    while index < len(kodiert):
        for achse in (0, 1):
            ergebnis, verschiebung = 0, 0
            while True:
                b = ord(kodiert[index]) - 63
                index += 1
                ergebnis |= (b & 0x1F) << verschiebung
                verschiebung += 5
                if b < 0x20:
                    break
            delta = ~(ergebnis >> 1) if ergebnis & 1 else ergebnis >> 1
            if achse == 0:
                lat += delta
            else:
                lon += delta
        punkte.append([round(lat / 1e5, 5), round(lon / 1e5, 5)])
    return punkte


def parse_geometrie(js: str) -> dict[str, list[list[float]]]:
    """loipen_data.js -> {sid: [[lat, lon], ...]}."""
    ergebnis = {}
    for m in re.finditer(r'sid:"(\d+)",points:"((?:[^"\\]|\\.)*)"', js):
        kodiert = m.group(2).encode("utf-8").decode("unicode_escape")
        try:
            ergebnis[m.group(1)] = _dekodiere_polylinie(kodiert)
        except IndexError:
            continue
    return ergebnis
