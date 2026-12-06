"""Praktische Infos je Gebiet: Loipengebühr, Gästekarte, Parken, Wellpass.

Geprüfte Angaben stehen in daten/praktisch.json (mit Quelle). Für alle
anderen Gebiete werden passende Sätze aus der Gebietsbeschreibung von
loipen-allgaeu.de übernommen.
"""
from __future__ import annotations

import re

_GEBUEHR = re.compile(r"geb(ü|ue)hr|ticket|beitrag|\beuro\b|€|kostenlos|kostenfrei|gratis|spende|g(ä|ae)stecard|g(ä|ae)stekarte|preise", re.I)
_PARKEN = re.compile(r"\bP\b|park", re.I)


def saetze(text: str | None, muster: re.Pattern) -> list[str]:
    if not text:
        return []
    teile = re.split(r"(?<=[.!])\s+", text.strip())
    return [t.strip() for t in teile if muster.search(t)]


def fuer_gebiet(gebiet: dict, kuratiert: dict | None) -> dict:
    """Ergebnis: {gebuehr, gebuehr_quelle, gebuehr_url, parken, wellpass, wellpass_hinweis}"""
    k = kuratiert or {}
    besch = gebiet.get("beschreibung") or ""
    geb_saetze = [s for s in saetze(besch, _GEBUEHR) if not re.search(r"\bP\b.*geb", s)]
    park_saetze = [s for s in saetze(besch, _PARKEN) if re.search(r"geb(ü|ue)hr|kostenfrei|kostenlos", s, re.I)]
    erg = {
        "gebuehr": k.get("gebuehr") or (" ".join(geb_saetze) if geb_saetze else None),
        "gebuehr_quelle": k.get("quelle") or ("loipen-allgaeu.de" if geb_saetze else None),
        "gebuehr_url": k.get("url") or (gebiet.get("url") if geb_saetze else None),
        "kostenlos": k.get("kostenlos"),
        "parken": k.get("parken") or (" ".join(park_saetze) if park_saetze else None),
        "wellpass": k.get("wellpass"),
        "wellpass_hinweis": k.get("wellpass_hinweis"),
    }
    return erg
