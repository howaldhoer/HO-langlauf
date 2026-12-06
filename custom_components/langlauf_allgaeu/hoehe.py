"""Höhenprofil der Loipenverläufe (nur zur Info und zum Filtern, nicht für die Empfehlung).

Höhen kommen aus dem europäischen Geländemodell EU-DEM (25 m, Copernicus)
über die kostenlose öffentliche API von OpenTopoData (max. 100 Punkte je
Abfrage, 1 Abfrage pro Sekunde, 1000 pro Tag). Pro Strecke werden Stützpunkte im Abstand von etwa
100 m abgefragt; daraus entstehen Aufstieg, steilstes Stück und eine
Einstufung für Skater.
"""
from __future__ import annotations

import math

URL = "https://api.opentopodata.org/v1/eudem25m"
TAGESBUDGET = 900  # Abfragen pro Tag, mit Luft unter dem Limit von 1000
PRO_ABFRAGE = 100
NAMENSNENNUNG = "Höhen: EU-DEM v1.1 (Copernicus) über OpenTopoData"

STUFEN = ("flach", "wellig", "hügelig", "anspruchsvoll")


def _m(a, b) -> float:
    dy = (b[0] - a[0]) * 111_320
    dx = (b[1] - a[1]) * 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


def stuetzpunkte(c: list, abstand_m: float = 100, max_n: int = 60) -> tuple[list, float]:
    """Linie gleichmäßig abtasten. Liefert (Punkte, Abstand zwischen ihnen in m)."""
    if not c or len(c) < 2:
        return [], 0.0
    stuecke = [_m(c[i], c[i + 1]) for i in range(len(c) - 1)]
    laenge = sum(stuecke)
    if laenge < 1:
        return [], 0.0
    n = max(2, min(max_n, int(laenge / abstand_m) + 1))
    schritt = laenge / (n - 1)
    pkt, ziel, lauf, i = [], 0.0, 0.0, 0
    while len(pkt) < n:
        while i < len(stuecke) - 1 and lauf + stuecke[i] < ziel:
            lauf += stuecke[i]
            i += 1
        t = 0.0 if stuecke[i] == 0 else min(1.0, max(0.0, (ziel - lauf) / stuecke[i]))
        a, b = c[i], c[i + 1]
        pkt.append((round(a[0] + (b[0] - a[0]) * t, 5), round(a[1] + (b[1] - a[1]) * t, 5)))
        ziel += schritt
    return pkt, schritt


def profil(hoehen: list[float], abstand_m: float) -> dict | None:
    """Aufstieg/Abstieg mit 3-m-Schwelle gegen Rauschen, steilstes Stück über ~200 m."""
    h = [x for x in hoehen if x is not None]
    if len(h) < 2 or abstand_m <= 0:
        return None
    auf = ab = 0.0
    bezug = h[0]
    for x in h[1:]:
        d = x - bezug
        if abs(d) >= 3:
            if d > 0:
                auf += d
            else:
                ab -= d
            bezug = x
    fenster = max(1, round(200 / abstand_m))
    steil = 0.0
    for i in range(len(h) - fenster):
        steil = max(steil, abs(h[i + fenster] - h[i]) / (fenster * abstand_m) * 100)
    return {"auf": round(auf), "ab": round(ab), "km": round((len(h) - 1) * abstand_m / 1000, 2),
            "steil": round(steil, 1), "min": round(min(h)), "max": round(max(h))}


def zusammenfassen(profile: list[dict]) -> dict | None:
    """Mehrere Abschnitte einer Loipe (z. B. OSM-Teilstücke) zusammenzählen."""
    profile = [p for p in profile if p]
    if not profile:
        return None
    km = sum(p["km"] for p in profile)
    auf = sum(p["auf"] for p in profile)
    erg = {"auf": auf, "ab": sum(p["ab"] for p in profile), "km": round(km, 1),
           "steil": max(p["steil"] for p in profile),
           "min": min(p["min"] for p in profile), "max": max(p["max"] for p in profile)}
    erg["auf_pro_km"] = round(auf / km, 1) if km >= 0.3 else None
    erg["stufe"] = stufe(erg["auf_pro_km"], erg["steil"])
    return erg


def stufe(auf_pro_km: float | None, steil: float) -> str | None:
    """Einstufung fürs Skaten: Höhenmeter je km und steilstes Stück."""
    if auf_pro_km is None:
        return None
    if auf_pro_km < 8 and steil < 5:
        return "flach"
    if auf_pro_km < 18 and steil < 9:
        return "wellig"
    if auf_pro_km < 30 and steil < 14:
        return "hügelig"
    return "anspruchsvoll"


def abfragen(punkte: list) -> list[dict]:
    """Punkte in Abfragen zu je 100 Koordinaten aufteilen (Parameter für die API)."""
    return [{"locations": "|".join(f"{p[0]},{p[1]}" for p in punkte[i:i + PRO_ABFRAGE])}
            for i in range(0, len(punkte), PRO_ABFRAGE)]


def hoehen_aus(antwort: dict) -> list:
    """Höhenwerte aus der Antwort (None außerhalb des Modells)."""
    if not isinstance(antwort, dict) or antwort.get("status") != "OK":
        raise ValueError(str((antwort or {}).get("error") or "unerwartete Antwort")[:200])
    return [r.get("elevation") for r in antwort.get("results") or []]
