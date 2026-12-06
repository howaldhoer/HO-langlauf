"""Langlauf-Touren von allgaeu.de (Inhalte in Kooperation mit Outdooractive).

Die Liste https://www.allgaeu.de/draussen/langlauf/loipen?page=N verweist auf
Tourenseiten (/touren/<slug>). Jede Tourenseite nennt Name, Startkoordinate und
die Outdooractive-Tournummer. Den Verlauf laden wir über den normalen
Outdooractive-Downloadlink (Freigabe von Outdooractive für alle veröffentlichten
Touren, private Nutzung) – ohne den Schlüssel, den allgaeu.de dort mitgibt.
Einmal im Monat, mit Pausen zwischen den Abrufen.
"""

from __future__ import annotations

import html as html_lib
import json
import re

LISTE = "https://www.allgaeu.de/draussen/langlauf/loipen?page={seite}"
TOUR = "https://www.allgaeu.de/touren/{slug}"
MAX_SEITEN = 30
GPX = "https://www.outdooractive.com/download.tour.gpx?i={oa}"

_SLUG = re.compile(r'href="(?:https://www\.allgaeu\.de)?/touren/([a-z0-9-]+)"')
_OA = re.compile(r"outdooractive\.com/download\.tour\.gpx\?i=(\d+)")
_LD = re.compile(r'<script type="application/ld\+json">(.*?)</script>', re.S)
_DIST = re.compile(r"Distanz.{0,200}?(\d+(?:[.,]\d+)?)\s*km", re.S)
_TECHNIK = re.compile(r"\((klassisch(?:/skating)?|skating(?:/klassisch)?)\)", re.I)


def parse_liste(seite: str) -> list[str]:
    """Tour-Slugs einer Listenseite in Reihenfolge, ohne Doppelte."""
    return list(dict.fromkeys(_SLUG.findall(seite)))


def parse_tour(seite: str, slug: str) -> dict | None:
    """Tourenseite -> {slug, name, lat, lon, oa_id, laenge_km, skating, klassisch}."""
    oa = _OA.search(seite)
    if not oa:
        return None
    name = lat = lon = beschreibung = None
    for block in _LD.findall(seite):
        try:
            daten = json.loads(block)
        except ValueError:
            continue
        for d in daten if isinstance(daten, list) else [daten]:
            if isinstance(d, dict) and d.get("@type") == "TouristAttraction":
                name = d.get("name")
                geo = d.get("geo") or {}
                lat, lon = geo.get("latitude"), geo.get("longitude")
                beschreibung = d.get("description")
    if not name:
        m = re.search(r"<title>([^<]*?)\s*-\s*Allgäu\s*</title>", seite)
        name = html_lib.unescape(m.group(1)) if m else slug
    dist = _DIST.search(seite)
    technik = _TECHNIK.search(beschreibung or "")
    t = technik.group(1).lower() if technik else ""
    return {
        "slug": slug,
        "name": html_lib.unescape(name).strip(),
        "lat": float(lat) if lat is not None else None,
        "lon": float(lon) if lon is not None else None,
        "oa_id": oa.group(1),
        "laenge_km": float(dist.group(1).replace(",", ".")) if dist else None,
        "skating": ("skating" in t) if t else None,
        "klassisch": ("klassisch" in t) if t else None,
        "url": TOUR.format(slug=slug),
    }


def ort_und_name(titel: str) -> tuple[str | None, str]:
    """'Argenbühl - Eisenharzer Moosloipe' -> ('Argenbühl', 'Eisenharzer Moosloipe')."""
    teile = [t.strip() for t in re.split(r"\s+[-–]\s+", titel, maxsplit=1)]
    if len(teile) == 2 and len(teile[0]) <= 30:
        return teile[0], teile[1]
    return None, titel.strip()
