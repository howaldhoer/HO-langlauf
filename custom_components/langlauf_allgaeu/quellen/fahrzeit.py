"""Fahrzeit mit dem Auto ab Zuhause (OSRM-Demodienst auf OpenStreetMap-Basis).

Wird nur selten abgefragt (einmal pro Saison bzw. bei geändertem Startpunkt),
in Paketen zu höchstens 90 Zielen und mit Pause zwischen den Anfragen.
"""
from __future__ import annotations

URL = "https://router.project-osrm.org/table/v1/driving/{koord}"
PAKET = 90
NAMENSNENNUNG = "Fahrzeiten: OSRM, Daten © OpenStreetMap-Mitwirkende"


def anfrage(heim: tuple[float, float], ziele: list[tuple[float, float]]) -> tuple[str, dict]:
    koord = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in [heim, *ziele])
    return URL.format(koord=koord), {"sources": "0", "annotations": "duration,distance"}


def auswerten(antwort: dict, anzahl: int) -> list[tuple[int | None, float | None]]:
    """[(minuten, km)] je Ziel; None, wenn keine Route gefunden."""
    if antwort.get("code") != "Ok":
        raise ValueError(antwort.get("message") or antwort.get("code") or "unbekannte Antwort")
    dauer = (antwort.get("durations") or [[]])[0][1:]
    weg = (antwort.get("distances") or [[]])[0][1:]
    erg = []
    for i in range(anzahl):
        d = dauer[i] if i < len(dauer) else None
        w = weg[i] if i < len(weg) else None
        erg.append((round(d / 60) if d is not None else None, round(w / 1000, 1) if w is not None else None))
    return erg
