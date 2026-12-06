"""Praktische Infos je Gebiet: Loipengebühr, Gästekarte, Parken, Wellpass.

Geprüfte Angaben stehen in daten/praktisch.json (mit Quelle). Für alle
anderen Gebiete werden passende Sätze aus der Gebietsbeschreibung von
loipen-allgaeu.de übernommen.
"""
from __future__ import annotations

import re

_GEBUEHR = re.compile(r"geb(ü|ue)hr|ticket|beitrag|\beuro\b|€|kostenlos|kostenfrei|gratis|spende|g(ä|ae)stecard|g(ä|ae)stekarte|preise", re.I)
_PARKEN = re.compile(r"\bP\b|park", re.I)


_ABK = re.compile(r"(?:\b(?:bzw|u|ca|z\.B|evtl|inkl|ggf|Nr|St|max|min|usw|vgl|bspw|Std)|\d)\.$", re.I)
_NICHT_GEBUEHR = re.compile(r"loipenplan|loipenkarte|karte\s+.*erh(ä|ae)ltlich|prospekt", re.I)


def saetze(text: str | None, muster: re.Pattern) -> list[str]:
    """Text in Sätze teilen (Abkürzungen wie „bzw.“, „u.“ oder „2.“ beenden keinen Satz)."""
    if not text:
        return []
    roh = re.split(r"(?<=[.!])\s+", text.strip())
    teile: list[str] = []
    for t in roh:
        if teile and _ABK.search(teile[-1]):
            teile[-1] += " " + t
        else:
            teile.append(t)
    return [t.strip() for t in teile if muster.search(t) and not _NICHT_GEBUEHR.search(t)]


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
        "wellpass_url": k.get("wellpass_url"),
    }
    return erg
