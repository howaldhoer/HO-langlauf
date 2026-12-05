"""Parser für loipen-allgaeu.de (reine Funktionen, ohne Home-Assistant-Abhängigkeit).

Die Seite ist schlichtes HTML 4. Gelesen werden:
- regionen.php: Liste aller Langlauf-Gebiete
- loipen.php?name=<Gebiet>: Gebietsdaten, Loipenbericht und alle Loipen
"""

from __future__ import annotations

import codecs
import html
import re
from datetime import datetime
from urllib.parse import unquote

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _latin_ersatz(fehler: UnicodeDecodeError) -> tuple[str, int]:
    stueck = fehler.object[fehler.start : fehler.end]
    return stueck.decode("cp1252", errors="replace"), fehler.end


codecs.register_error("langlauf_latin", _latin_ersatz)


def dekodiere(roh: bytes) -> str:
    """Bytes robust in Text umwandeln.

    Die Seiten mischen UTF-8, einzelne Latin-1-Bytes und HTML-Entities.
    Gültiges UTF-8 wird als UTF-8 gelesen, einzelne ungültige Bytes als cp1252.
    """
    return roh.decode("utf-8", errors="langlauf_latin")


def repariere(text: str) -> str:
    """Doppelt kodiertes UTF-8 ('JÃ¤gerwinkel') reparieren."""
    if "Ã" not in text and "Â" not in text:
        return text
    try:
        return text.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return re.sub(
            r"Ã[\x80-\xbf¡-¿]",
            lambda m: _sicher(m.group(0)),
            text,
        )


def _sicher(stueck: str) -> str:
    try:
        return stueck.encode("cp1252").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return stueck


def nur_text(fragment: str) -> str:
    """HTML-Fragment in einfachen Text umwandeln."""
    fragment = re.sub(r"<br\s*/?>", " ", fragment, flags=re.I)
    return repariere(_WS.sub(" ", html.unescape(_TAG.sub(" ", fragment))).strip())


def zahl(wert: str | None) -> float | None:
    """'31,20' oder '10.00' oder '1.234,5' in float umwandeln."""
    if wert is None:
        return None
    wert = wert.strip()
    if not wert:
        return None
    if "," in wert:
        wert = wert.replace(".", "").replace(",", ".")
    try:
        return float(wert)
    except ValueError:
        return None


def slug(name: str) -> str:
    """Stabiler Schlüssel aus einem Gebietsnamen."""
    s = name.lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_")
    return s


def parse_regionen(seite: str) -> list[str]:
    """Alle Gebietsnamen (wie in der URL verwendet) in Seitenreihenfolge."""
    namen: list[str] = []
    for treffer in re.finditer(r'href="loipen\.php\?name=([^"#]+)"', seite):
        name = html.unescape(unquote(treffer.group(1))).strip()
        if name and name not in namen:
            namen.append(name)
    return namen


_RE_INFO = re.compile(
    r"(\d+)\s*m\s*(?:[–\-]\s*(\d+)\s*m\s*)?Me+resh[öo]he.*?(\d+)\s*Loipen.*?([\d.,]+)\s*Langlauf-km",
    re.S,
)
_RE_BERICHT_KM = re.compile(
    r"von insgesamt\s*([\d.,]+)\s*Loipen-km sind aktuell\s*([\d.,]+)\s*km gespurt", re.S
)
_RE_BERICHT_TECHNIK = re.compile(
    r"davon\s*([\d.,]+)\s*km f[üu]r die klassische Technik und\s*([\d.,]+)\s*km f[üu]r Skating",
    re.S,
)
_RE_SCHNEE = re.compile(r"Schneeh[öo]he:\s*(\d+)\s*cm")
_RE_STAND = re.compile(
    r"zuletzt aktualisiert am\s*(\d{1,2})\.(\d{1,2})\.(\d{4}),?\s*um\s*(\d{1,2}):(\d{2})"
)
_RE_TECHNIK_ZEILE = re.compile(
    r"<b>\s*(klassisch|skating)\s*:\s*</b>\s*</td>\s*<td[^>]*>\s*([\d.,]+)\s*km\s*</td>(.*?)</tr>",
    re.S | re.I,
)


def _feld(segment: str, label: str) -> str | None:
    """Wert der Tabellenzelle rechts neben einem fett gedruckten Label."""
    m = re.search(
        r"<b>\s*" + label + r"\s*:?\s*</b>\s*</td>\s*<td[^>]*>(.*?)</td>",
        segment,
        re.S | re.I,
    )
    return nur_text(m.group(1)) if m else None


def _link(seite: str, beschriftung: str) -> str | None:
    m = re.search(
        r'<a\s+href="([^"]+)"[^>]*>\s*<b>\s*' + beschriftung, seite, re.S | re.I
    )
    return html.unescape(m.group(1)) if m else None


def parse_gebiet(seite: str, quell_name: str) -> dict:
    """Eine Gebietsseite auslesen.

    Rückgabe: {"stamm": {...}, "meldung": {...}, "loipen": [...]}.
    Werte, die auf der Seite fehlen, bleiben None (nicht 0).
    """
    titel = re.search(r"<h1>\s*Langlauf-Gebiet\s*(.*?)</h1>", seite, re.S | re.I)
    anzeigename = nur_text(titel.group(1)) if titel else quell_name

    stamm: dict = {
        "name": anzeigename,
        "quell_name": quell_name,
        "hoehe_min": None,
        "hoehe_max": None,
        "anzahl_loipen": None,
        "km_gesamt": None,
        "beschreibung": None,
        "tourist_info": _link(seite, "Tourist-Info"),
        "loipen_info": _link(seite, "Loipen-Info"),
        "nachbarn": [],
    }

    info = re.search(r'<p class=info>(.*?)</p>\s*(<p>(.*?)</p>)?', seite, re.S | re.I)
    if info:
        infotext = nur_text(info.group(1))
        m = _RE_INFO.search(infotext)
        if m:
            stamm["hoehe_min"] = int(m.group(1))
            stamm["hoehe_max"] = int(m.group(2)) if m.group(2) else int(m.group(1))
            stamm["anzahl_loipen"] = int(m.group(3))
            stamm["km_gesamt"] = zahl(m.group(4))
        if info.group(3):
            stamm["beschreibung"] = nur_text(info.group(3)) or None
            stamm["nachbarn"] = parse_regionen(info.group(3))

    # Loipenbericht
    meldung: dict = {
        "km_gesamt": None,
        "km_gespurt": None,
        "km_klassisch_gespurt": None,
        "km_skating_gespurt": None,
        "schneehoehe_cm": None,
        "gemeldet_am": None,
    }
    b_start = seite.find("Loipenbericht")
    b_ende = seite.find("Die Langlauf-Loipen")
    if b_start != -1:
        bericht = nur_text(seite[b_start : b_ende if b_ende != -1 else None])
        if m := _RE_BERICHT_KM.search(bericht):
            meldung["km_gesamt"] = zahl(m.group(1))
            meldung["km_gespurt"] = zahl(m.group(2))
        if m := _RE_BERICHT_TECHNIK.search(bericht):
            meldung["km_klassisch_gespurt"] = zahl(m.group(1))
            meldung["km_skating_gespurt"] = zahl(m.group(2))
        if m := _RE_SCHNEE.search(bericht):
            meldung["schneehoehe_cm"] = int(m.group(1))
        if m := _RE_STAND.search(bericht):
            tag, monat, jahr, std, minute = (int(x) for x in m.groups())
            try:
                meldung["gemeldet_am"] = datetime(jahr, monat, tag, std, minute).isoformat()
            except ValueError:
                meldung["gemeldet_am"] = None

    # Einzelne Loipen
    loipen: list[dict] = []
    teil = seite[b_ende:] if b_ende != -1 else ""
    segmente = re.split(r"<tr\s+class=\"?rh\"?\s*>", teil, flags=re.I)[1:]
    for segment in segmente:
        kopf = re.search(r"<th[^>]*>(.*?)</th>", segment, re.S | re.I)
        if not kopf:
            continue
        name = nur_text(kopf.group(1))
        loipe = {
            "name": name,
            "beschreibung": _feld(segment, "Beschreibung"),
            "schwierigkeit": _feld(segment, "Charakter"),
            "max_hoehendiff_m": None,
            "starthoehe_m": None,
            "startpunkt": _feld(segment, "Startpunkt"),
            "klassisch_km": None,
            "skating_km": None,
            "klassisch_gespurt": None,
            "skating_gespurt": None,
        }
        if (wert := _feld(segment, r"max\. H(?:&ouml;|ö)hendifferenz")) and (
            m := re.search(r"(\d+)", wert)
        ):
            loipe["max_hoehendiff_m"] = int(m.group(1))
        if (wert := _feld(segment, r"Starth(?:&ouml;|ö)he")) and (
            m := re.search(r"(\d+)", wert)
        ):
            loipe["starthoehe_m"] = int(m.group(1))
        for t in _RE_TECHNIK_ZEILE.finditer(segment):
            technik = t.group(1).lower()
            km = zahl(t.group(2))
            rest = nur_text(t.group(3)).lower()
            gespurt = None
            if "gespurt" in rest:
                gespurt = "nicht" not in rest
            loipe[f"{technik}_km"] = km
            loipe[f"{technik}_gespurt"] = gespurt
        loipen.append(loipe)

    return {"stamm": stamm, "meldung": meldung, "loipen": loipen}


_RE_KUERZEL = re.compile(
    r"^(?:Nr\.?\s*\d+[a-z]?|[A-Z]{1,2}\d{0,2}(?:\.\d+)?|\d+(?:\.\d+)?[a-z]?)\s*[|:.\-]?\s+(?=\S)"
)
_UNSPEZIFISCH = ("ortsmitte", "ortszentrum", "dorfmitte", "zentrum", "ortskern", "siehe")


def loipen_name(roh: str) -> str:
    """Kürzel wie 'N2 ', 'A ', 'Nr. 1 ', '3.1 | ', '7 ' vorne entfernen."""
    roh = repariere((roh or "").strip()).rstrip(":").strip()
    ohne = _RE_KUERZEL.sub("", roh).strip(" |")
    # Nur ein Kürzel ohne weiteren Namen -> Original behalten
    return ohne if len(ohne) >= 3 else roh


_TYPWOERTER = re.compile(
    r"\b(Kapelle|Sporthalle|Turnhalle|Mehrzweckhalle|Halle|Skilift|Skilifte|Lift|Sportplatz|Sportheim|"
    r"Schulzentrum|Grundschule|Schule|Schulhaus|Gasthof|Gasthaus|GH|Feuerwehrhaus|Feuwerwehrhaus|"
    r"Sch[üu]tzenheim|Vereinsheim|TSV-Heim|Kirche|Rathaus|Bahnhof|Bhf|Talstation|Bergstation|"
    r"Wanderparkplatz|Haus|Cafe|Café|Hotel|Freibad|Hallenbad|Loipenpavillon|Ortseingang|Ortsausgang|"
    r"alter|alte|altes|westlichen|östlichen|südlich|nördlich|zw\.)\b\.?",
    re.I,
)


def ortsteil_begriff(begriff: str) -> str | None:
    """'Kapelle Mariaberg' -> 'Mariaberg'; None, wenn nichts Ortsartiges übrig bleibt."""
    rest = _WS.sub(" ", _TYPWOERTER.sub(" ", begriff)).strip(" .,-&")
    if len(rest) < 4 or rest.lower() == begriff.lower():
        return None
    return rest


def startpunkt_suchbegriffe(startpunkt: str | None) -> list[str]:
    """Aus 'P Alpspitzbahn, P Reichenbachstr' brauchbare Suchbegriffe machen.

    Unspezifische Angaben ('P Ortsmitte') liefern eine leere Liste.
    """
    if not startpunkt:
        return []
    begriffe = []
    for teil in startpunkt.split(","):
        t = re.sub(r"^\s*(P\.?|Parkplatz|Parkpl\.|PP)\s+", "", teil.strip(), flags=re.I).strip(" .-")
        if len(t) < 3 or any(u in t.lower() for u in _UNSPEZIFISCH):
            continue
        begriffe.append(t)
    return begriffe[:2]
