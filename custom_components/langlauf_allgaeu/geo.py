"""Geo-Hilfsfunktionen (ohne Home-Assistant-Abhängigkeit)."""

from __future__ import annotations

import math


def entfernung_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Luftlinie (Haversine) in km."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = p2 - p1
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def _punkt_abstand(p, a, b) -> float:
    """Abstand von p zur Strecke a-b in Grad (lokal ausreichend genau)."""
    (py, px), (ay, ax), (by, bx) = p, a, b
    k = math.cos(math.radians(ay))
    px, ax, bx = px * k, ax * k, bx * k
    dx, dy = bx - ax, by - ay
    if dx == 0 and dy == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def vereinfache(punkte: list[list[float]], toleranz: float = 0.00004) -> list[list[float]]:
    """Douglas-Peucker (ca. 4 m Toleranz), iterativ."""
    if len(punkte) < 3:
        return punkte
    behalten = [False] * len(punkte)
    behalten[0] = behalten[-1] = True
    stapel = [(0, len(punkte) - 1)]
    while stapel:
        s, e = stapel.pop()
        max_d, idx = 0.0, -1
        for i in range(s + 1, e):
            d = _punkt_abstand(punkte[i], punkte[s], punkte[e])
            if d > max_d:
                max_d, idx = d, i
        if idx != -1 and max_d > toleranz:
            behalten[idx] = True
            stapel.append((s, idx))
            stapel.append((idx, e))
    return [p for p, k in zip(punkte, behalten) if k]


def overpass_abfrage(bbox: tuple[float, float, float, float]) -> str:
    s, w, n, e = bbox
    return (
        f'[out:json][timeout:240];'
        f'(way["piste:type"="nordic"]({s},{w},{n},{e}););'
        f'out geom qt;'
    )


def wege_aus_overpass(daten: dict) -> list[dict]:
    """Overpass-Antwort in kompakte Loipenabschnitte umwandeln."""
    wege = []
    for el in daten.get("elements", []):
        if el.get("type") != "way" or "geometry" not in el:
            continue
        tags = el.get("tags", {})
        if tags.get("piste:grooming") in ("backcountry", "scooter"):
            continue  # keine gespurten Langlaufloipen
        punkte = [[round(p["lat"], 5), round(p["lon"], 5)] for p in el["geometry"]]
        punkte = vereinfache(punkte)
        grooming = (tags.get("piste:grooming") or "").replace(";", "+")
        wege.append(
            {
                "id": el["id"],
                "n": tags.get("piste:name") or tags.get("name"),
                "g": grooming or None,  # classic, skating, classic+skating
                "d": tags.get("piste:difficulty"),
                "l": tags.get("piste:lit") == "yes" or tags.get("lit") == "yes",
                "c": punkte,
            }
        )
    return wege


def ordne_wege_zu(
    wege: list[dict], gebiete: dict[str, dict], max_km: float = 12.0
) -> None:
    """Jeden Abschnitt dem nächstgelegenen Gebiet zuordnen (automatisch, ungefähr).

    Maßgeblich ist die Mitte des Abschnitts. Liegt kein Gebiet innerhalb von
    max_km, bleibt der Abschnitt ohne Gebiet.
    """
    orte = [
        (k, g["lat"], g["lon"])
        for k, g in gebiete.items()
        if g.get("lat") is not None and g.get("lon") is not None
    ]
    for weg in wege:
        mitte = weg["c"][len(weg["c"]) // 2]
        bestes, best_d = None, max_km
        for k, lat, lon in orte:
            d = entfernung_km(mitte[0], mitte[1], lat, lon)
            if d < best_d:
                bestes, best_d = k, d
        weg["gb"] = bestes
