"""Langlauf-Tagebuch: Aktivitäten auswerten, Loipen zuordnen, Statistik.

Aktivitäten ändern nie eine Loipe. Sie zählen nur für das Tagebuch; die
Zuordnung zu einer Loipe ist eine Einschätzung (sicher / vermutlich / unbekannt).
"""
from __future__ import annotations

import math
from datetime import datetime

try:
    from . import spur as sp
except ImportError:  # Tests ohne Paket
    import spur as sp  # type: ignore[no-redef]

NAH_M = 40  # Abstand, ab dem ein Spurpunkt als „auf der Loipe“ gilt


def _m(a, b) -> float:
    dy = (b[0] - a[0]) * 111_320
    dx = (b[1] - a[1]) * 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


def _abtasten(c: list, abstand_m: float) -> list:
    """Punkte entlang einer Linie im festen Abstand (inkl. Stützpunkte)."""
    erg = [tuple(c[0][:2])]
    for a, b in zip(c, c[1:]):
        d = _m(a, b)
        n = int(d // abstand_m)
        for i in range(1, n + 1):
            t = i * abstand_m / d
            erg.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
        erg.append(tuple(b[:2]))
    return erg


def auswerten(text: str) -> dict:
    """GPX einer Aktivität: komplette Strecke (keine Rundenkürzung)."""
    daten = sp.lesen(text)
    roh = daten["punkte"]
    pkt = sp._ausduennen(roh)
    kum = sp._kum(pkt)
    zeiten = [p[3] for p in roh if p[3]]
    start = dauer = None
    if len(zeiten) >= 2:
        try:
            t0 = datetime.fromisoformat(zeiten[0].replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(zeiten[-1].replace("Z", "+00:00"))
            start, dauer = t0.isoformat(), round((t1 - t0).total_seconds() / 60)
        except ValueError:
            pass
    hoehe = sp._profil_aus_gpx(pkt)
    c = [(round(p[0], 5), round(p[1], 5)) for p in sp._vereinfachen([(p[0], p[1]) for p in pkt], 8)]
    return {
        "start": start,
        "datum": start[:10] if start else None,
        "dauer_min": dauer,
        "km": round(kum[-1] / 1000, 2),
        "hm_auf": hoehe["auf"] if hoehe else None,
        "name": daten["name"],
        "c": c[:600],
    }


def zuordnen(c: list, loipen_linien: dict[str, list], startpunkte: dict[str, tuple]) -> dict:
    """Aktivität gegen alle Loipenverläufe abgleichen.

    loipen_linien: {loipen_id: [linie, …]}, startpunkte: {loipen_id: (lat, lon)}.
    Ergebnis: {"loipe": id|None, "sicherheit": "sicher"|"vermutlich"|"unbekannt", "anteil": 0..1}
    """
    if not c:
        return {"loipe": None, "sicherheit": "unbekannt", "anteil": 0}
    spur = _abtasten(c, 25)
    la0, la1 = min(p[0] for p in spur) - 0.01, max(p[0] for p in spur) + 0.01
    lo0, lo1 = min(p[1] for p in spur) - 0.015, max(p[1] for p in spur) + 0.015
    # Raster der Loipenpunkte im Umfeld der Aktivität
    raster: dict[tuple, set] = {}
    for lid, linien in loipen_linien.items():
        for linie in linien:
            if not any(la0 <= p[0] <= la1 and lo0 <= p[1] <= lo1 for p in linie):
                continue
            for p in _abtasten(linie, 20):
                raster.setdefault((round(p[0] / 0.0005), round(p[1] / 0.0005)), set()).add((lid, p))
    treffer: dict[str, int] = {}
    for p in spur:
        k0, k1 = round(p[0] / 0.0005), round(p[1] / 0.0005)
        nah = set()
        for dk0 in (-1, 0, 1):
            for dk1 in (-1, 0, 1):
                for lid, q in raster.get((k0 + dk0, k1 + dk1), ()):
                    if lid not in nah and _m(p, q) < NAH_M:
                        nah.add(lid)
        for lid in nah:
            treffer[lid] = treffer.get(lid, 0) + 1
    if treffer:
        lid, n = max(treffer.items(), key=lambda x: x[1])
        anteil = n / len(spur)
        if anteil >= 0.6:
            return {"loipe": lid, "sicherheit": "sicher", "anteil": round(anteil, 2)}
        if anteil >= 0.3:
            return {"loipe": lid, "sicherheit": "vermutlich", "anteil": round(anteil, 2)}
    # ohne passenden Verlauf: nächster bekannter Startpunkt in 1,5 km
    best = min(((lid, _m(spur[0], s)) for lid, s in startpunkte.items() if s and s[0] is not None),
               key=lambda x: x[1], default=(None, 1e9))
    if best[1] < 1500:
        return {"loipe": best[0], "sicherheit": "vermutlich", "anteil": 0}
    return {"loipe": None, "sicherheit": "unbekannt", "anteil": 0}


def saison(datum: str | None) -> str | None:
    """Saison Juli–Juni, z. B. 2026-12-06 -> '2026/27'."""
    if not datum:
        return None
    j, m = int(datum[:4]), int(datum[5:7])
    a = j if m >= 7 else j - 1
    return f"{a}/{str(a + 1)[-2:]}"


def statistik(eintraege: list[dict]) -> dict:
    """Summen je Saison und Person (eine Aktivität zählt für jede beteiligte Person)."""
    erg: dict = {}
    for e in eintraege:
        s = saison(e.get("datum")) or "ohne Datum"
        for person in e.get("laeufer") or ["ohne Namen"]:
            z = erg.setdefault(s, {}).setdefault(person, {"anzahl": 0, "km": 0.0, "minuten": 0, "hm": 0, "loipen": {}})
            z["anzahl"] += 1
            z["km"] += e.get("km") or 0
            z["minuten"] += e.get("dauer_min") or 0
            z["hm"] += e.get("hm_auf") or 0
            if e.get("loipe"):
                z["loipen"][e["loipe"]] = z["loipen"].get(e["loipe"], 0) + 1
    for s in erg.values():
        for z in s.values():
            z["km"] = round(z["km"], 1)
            z["verschiedene_loipen"] = len(z["loipen"])
            z["top"] = sorted(z["loipen"].items(), key=lambda x: -x[1])[:3]
            del z["loipen"]
    return erg


def doppelt(neu: dict, eintraege: list[dict]) -> bool:
    """Gleiche Aktivität schon eingetragen? (Startzeit ±3 min und ähnliche Länge)"""
    if not neu.get("start"):
        return False
    t = datetime.fromisoformat(neu["start"])
    for e in eintraege:
        if not e.get("start"):
            continue
        if abs((datetime.fromisoformat(e["start"]) - t).total_seconds()) < 180 and abs((e.get("km") or 0) - (neu.get("km") or 0)) < 0.5:
            if set(e.get("laeufer") or []) & set(neu.get("laeufer") or []) or not (e.get("laeufer") or neu.get("laeufer")):
                return True
    return False
