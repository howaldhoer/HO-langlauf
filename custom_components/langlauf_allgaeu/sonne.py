"""Sonne oder Schatten: Geländehorizont je Loipe gegen den Sonnenstand im Hochwinter.

Für bis zu drei Punkte einer Loipe (Anfang, Mitte, Ende des Verlaufs oder nur
der Startpunkt) wird aus dem Geländemodell der Horizont Richtung Süden
bestimmt. Damit wird für den 15. Januar zwischen 8 und 16 Uhr im 15-Minuten-
Takt geprüft, ob die Sonne über dem Gelände steht. Wald und Gebäude kennt das
Geländemodell nicht – es geht nur um Berg- und Talschatten.
"""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

RICHTUNGEN = list(range(120, 241, 15))  # Azimut Grad, Sonnenbogen im Januar
ENTFERNUNGEN_KM = (0.3, 0.6, 1, 1.5, 2.2, 3, 4.5, 6.5, 9)
STICHTAG = (1, 15)  # 15. Januar
ERDRADIUS_M = 6_371_000


def _versatz(lat: float, lon: float, az: float, km: float) -> tuple[float, float]:
    d = km / 6371.0
    la1, lo1, a = math.radians(lat), math.radians(lon), math.radians(az)
    la2 = math.asin(math.sin(la1) * math.cos(d) + math.cos(la1) * math.sin(d) * math.cos(a))
    lo2 = lo1 + math.atan2(math.sin(a) * math.sin(d) * math.cos(la1), math.cos(d) - math.sin(la1) * math.sin(la2))
    return round(math.degrees(la2), 5), round(math.degrees(lo2), 5)


def messpunkte(lat: float, lon: float) -> list[tuple[float, float]]:
    """Eigener Punkt zuerst, dann je Richtung die Entfernungen von nah nach fern."""
    pkt = [(round(lat, 5), round(lon, 5))]
    for az in RICHTUNGEN:
        for km in ENTFERNUNGEN_KM:
            pkt.append(_versatz(lat, lon, az, km))
    return pkt


def horizont(hoehen: list[float]) -> dict[int, float] | None:
    """Höhenwinkel des Horizonts je Richtung (Grad), mit Erdkrümmung und Refraktion."""
    if not hoehen or hoehen[0] is None:
        return None
    h0 = hoehen[0] + 2  # Augenhöhe
    erg, i = {}, 1
    for az in RICHTUNGEN:
        best = 0.0
        for km in ENTFERNUNGEN_KM:
            h = hoehen[i] if i < len(hoehen) else None
            i += 1
            if h is None:
                continue
            d = km * 1000
            senkung = d * d / (2 * ERDRADIUS_M) * 0.87
            best = max(best, math.degrees(math.atan((h - senkung - h0) / d)))
        erg[az] = round(best, 1)
    return erg


def sonnenstand(lat: float, lon: float, zeit_utc: datetime) -> tuple[float, float]:
    """(Azimut, Höhe) in Grad – NOAA-Näherung, für diesen Zweck auf ~0,5° genau."""
    tag = zeit_utc.timetuple().tm_yday
    stunde = zeit_utc.hour + zeit_utc.minute / 60
    g = 2 * math.pi / 365 * (tag - 1 + (stunde - 12) / 24)
    zgl = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g)
                    - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dekl = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g)
            + 0.000907 * math.sin(2 * g) - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    wahre_zeit = stunde * 60 + zgl + 4 * lon
    stundenwinkel = math.radians(wahre_zeit / 4 - 180)
    la = math.radians(lat)
    cos_z = math.sin(la) * math.sin(dekl) + math.cos(la) * math.cos(dekl) * math.cos(stundenwinkel)
    zenit = math.acos(max(-1.0, min(1.0, cos_z)))
    hoehe = 90 - math.degrees(zenit)
    az = math.degrees(math.atan2(math.sin(stundenwinkel),
                                 math.cos(stundenwinkel) * math.sin(la) - math.tan(dekl) * math.cos(la))) + 180
    return az % 360, hoehe


def _horizont_bei(hz: dict[int, float], az: float) -> float | None:
    if az < RICHTUNGEN[0] or az > RICHTUNGEN[-1]:
        return None
    for a, b in zip(RICHTUNGEN, RICHTUNGEN[1:]):
        if a <= az <= b:
            t = (az - a) / (b - a)
            return hz[a] + (hz[b] - hz[a]) * t
    return hz[RICHTUNGEN[-1]]


def bewerten(punkte: list[tuple[float, float, dict[int, float]]], jahr: int = 2027) -> dict | None:
    """Mittlere Sonnenstunden am Stichtag über alle Messpunkte einer Loipe."""
    punkte = [p for p in punkte if p[2]]
    if not punkte:
        return None
    stunden, moeglich = [], 0.0
    for lat, lon, hz in punkte:
        sonnig = frei = 0
        t = datetime(jahr, *STICHTAG, 7, 0, tzinfo=timezone.utc)  # 8 Uhr MEZ
        while t <= datetime(jahr, *STICHTAG, 15, 0, tzinfo=timezone.utc):
            az, hoehe = sonnenstand(lat, lon, t)
            if hoehe > 0.5:
                frei += 1
                grenze = _horizont_bei(hz, az)
                if grenze is not None and hoehe > grenze:
                    sonnig += 1
            t += timedelta(minutes=15)
        stunden.append(sonnig / 4)
        moeglich = max(moeglich, frei / 4)
    mittel = sum(stunden) / len(stunden)
    anteil = mittel / moeglich if moeglich else 0
    return {"stunden": round(mittel, 1), "moeglich": round(moeglich, 1), "anteil": round(anteil, 2),
            "stufe": "sonnig" if anteil >= 0.75 else "teils sonnig" if anteil >= 0.4 else "schattig"}


def punkte_der_loipe(lat: float | None, lon: float | None, linien: list[list]) -> list[tuple[float, float]]:
    """Anfang, Mitte und Ende des Verlaufs; ohne Verlauf nur der Startpunkt."""
    alle = [p for c in linien for p in c]
    if len(alle) >= 3:
        return [tuple(alle[0]), tuple(alle[len(alle) // 2]), tuple(alle[-1])]
    if lat is not None and lon is not None:
        return [(lat, lon)]
    return []
