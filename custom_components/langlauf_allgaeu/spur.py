"""Eigene GPX-Spur auswerten: eine saubere Runde als verbindlicher Loipenverlauf.

Regeln (vom Nutzer so gewünscht):
- Eine hochgeladene Spur ist die Wahrheit für ihre Loipe – nichts wird gemittelt
  oder mit anderen Quellen gemischt.
- Mehrfach gelaufene Runden werden erkannt; übernommen wird genau eine Runde.
- Was bei nur einer Runde gelaufen wurde, bleibt vollständig erhalten
  (Einstieg an der Straße usw. gehört dazu).
"""
from __future__ import annotations

import math
import re
from datetime import datetime

try:
    from . import hoehe as hh
except ImportError:  # Tests ohne Paket
    import hoehe as hh  # type: ignore[no-redef]

_PKT = re.compile(r"<(?:\w+:)?trkpt\b([^>]*)>(.*?)</(?:\w+:)?trkpt>", re.S)
_ATTR = re.compile(r'(lat|lon)\s*=\s*"([-\d.]+)"')
_ELE = re.compile(r"<(?:\w+:)?ele>\s*([-\d.]+)\s*<")
_ZEIT = re.compile(r"<(?:\w+:)?time>\s*([^<\s]+)\s*<")
_NAME = re.compile(r"<(?:\w+:)?trk>.*?<(?:\w+:)?name>\s*([^<]*?)\s*<", re.S)

MAX_PUNKTE = 50_000


def _m(a, b) -> float:
    dy = (b[0] - a[0]) * 111_320
    dx = (b[1] - a[1]) * 111_320 * math.cos(math.radians((a[0] + b[0]) / 2))
    return math.hypot(dx, dy)


def _richtung(a, b) -> float:
    dy = b[0] - a[0]
    dx = (b[1] - a[1]) * math.cos(math.radians(a[0]))
    return math.degrees(math.atan2(dx, dy)) % 360


def lesen(text: str) -> dict:
    """GPX-Text → Punkte (lat, lon, ele|None, zeit|None) und Name."""
    pkt = []
    for attr, inhalt in _PKT.findall(text):
        werte = dict(_ATTR.findall(attr))
        if "lat" not in werte or "lon" not in werte:
            continue
        e = _ELE.search(inhalt)
        z = _ZEIT.search(inhalt)
        pkt.append((float(werte["lat"]), float(werte["lon"]), float(e.group(1)) if e else None, z.group(1) if z else None))
        if len(pkt) > MAX_PUNKTE:
            raise ValueError("Datei zu groß (mehr als 50 000 Punkte)")
    if len(pkt) < 10:
        raise ValueError("Keine Spur gefunden – ist das eine GPX-Datei mit Track?")
    n = _NAME.search(text)
    return {"punkte": pkt, "name": n.group(1) if n else None}


def _ausduennen(pkt: list, min_m: float = 3) -> list:
    erg = [pkt[0]]
    for p in pkt[1:]:
        if _m(erg[-1], p) >= min_m:
            erg.append(p)
    if erg[-1] is not pkt[-1] and len(pkt) > 1:
        erg.append(pkt[-1])
    return erg


def _kum(pkt: list) -> list[float]:
    k = [0.0]
    for i in range(len(pkt) - 1):
        k.append(k[-1] + _m(pkt[i], pkt[i + 1]))
    return k


def _durchgaenge(pkt: list, kum: list, anker: int, radius: float = 20) -> list[int]:
    """Indizes, an denen die Spur den Ankerpunkt in gleicher Richtung erneut passiert."""
    a = pkt[anker]
    r0 = _richtung(pkt[max(0, anker - 2)], pkt[min(len(pkt) - 1, anker + 2)])
    treffer, i = [anker], anker + 1
    while i < len(pkt):
        if kum[i] - kum[treffer[-1]] > 300 and _m(a, pkt[i]) < radius:
            # nächstgelegenen Punkt dieses Durchgangs suchen
            j = i
            while j + 1 < len(pkt) and _m(a, pkt[j + 1]) < _m(a, pkt[j]):
                j += 1
            r = _richtung(pkt[max(0, j - 2)], pkt[min(len(pkt) - 1, j + 2)])
            if abs((r - r0 + 180) % 360 - 180) < 60:
                treffer.append(j)
            i = j + 1
            continue
        i += 1
    return treffer


def _wiederholt(pkt: list, kum: list, s: int, e: int) -> bool:
    """Liegt die Spur außerhalb der Runde s..e überwiegend auf der Runde (= mehrfach gelaufen)?"""
    runde = pkt[s:e + 1:2] or pkt[s:e + 1]
    drauf = daneben = 0.0
    for i in list(range(0, s)) + list(range(e, len(pkt) - 1)):
        L = kum[i + 1] - kum[i]
        if min(_m(pkt[i], r) for r in runde) < 25:
            drauf += L
        else:
            daneben += L
    return drauf + daneben > 200 and drauf >= 0.6 * (drauf + daneben)


def _vereinfachen(c: list, toleranz_m: float = 3) -> list:
    """Douglas-Peucker in Metern."""
    if len(c) < 3:
        return c

    def abst(p, a, b):
        k = math.cos(math.radians(p[0]))
        ax, ay = (a[1] - p[1]) * 111_320 * k, (a[0] - p[0]) * 111_320
        bx, by = (b[1] - p[1]) * 111_320 * k, (b[0] - p[0]) * 111_320
        dx, dy = bx - ax, by - ay
        t = 0 if dx == dy == 0 else max(0, min(1, -(ax * dx + ay * dy) / (dx * dx + dy * dy)))
        return math.hypot(ax + t * dx, ay + t * dy)

    behalten = [False] * len(c)
    behalten[0] = behalten[-1] = True
    stapel = [(0, len(c) - 1)]
    while stapel:
        s, e = stapel.pop()
        best, idx = 0.0, None
        for i in range(s + 1, e):
            d = abst(c[i], c[s], c[e])
            if d > best:
                best, idx = d, i
        if idx is not None and best > toleranz_m:
            behalten[idx] = True
            stapel += [(s, idx), (idx, e)]
    return [p for p, b in zip(c, behalten) if b]


def _profil_aus_gpx(pkt: list) -> dict | None:
    """Höhenprofil aus den gemessenen Höhen der Uhr (alle 20 m interpoliert)."""
    if sum(p[2] is not None for p in pkt) < len(pkt) * 0.8:
        return None
    kum = _kum(pkt)
    if kum[-1] < 300:
        return None
    hoehen, ziel, i = [], 0.0, 0
    while ziel <= kum[-1]:
        while i < len(pkt) - 2 and kum[i + 1] < ziel:
            i += 1
        a, b = pkt[i], pkt[i + 1]
        if a[2] is None or b[2] is None:
            hoehen.append(a[2] if a[2] is not None else b[2])
        else:
            t = 0 if kum[i + 1] == kum[i] else (ziel - kum[i]) / (kum[i + 1] - kum[i])
            hoehen.append(a[2] + (b[2] - a[2]) * t)
        ziel += 20
    p = hh.profil(hoehen, 20)
    return hh.zusammenfassen([p]) if p else None


def auswerten(text: str) -> dict:
    """Komplette Auswertung: Runden erkennen, eine übernehmen, Kennzahlen."""
    daten = lesen(text)
    roh = daten["punkte"]
    pkt = _ausduennen(roh)
    kum = _kum(pkt)
    gesamt = kum[-1]
    if gesamt < 300:
        raise ValueError("Spur ist kürzer als 300 m")

    # Runden suchen: Anker an mehreren Stellen probieren (Zustieg am Anfang umgehen)
    beste: list[int] = []
    for anteil in (0.1, 0.25, 0.4):
        anker = next(i for i, k in enumerate(kum) if k >= gesamt * anteil)
        d = _durchgaenge(pkt, kum, anker)
        if len(d) > len(beste):
            beste = d
    hinweise = []
    if len(beste) == 2 and not _wiederholt(pkt, kum, beste[0], beste[1]):
        beste = beste[:1]  # nur zufällige Kreuzung in gleicher Richtung, keine zweite Runde
    if len(beste) >= 2:  # mindestens eine vollständige Runde zwischen zwei Durchgängen
        runden = [(beste[i], beste[i + 1]) for i in range(len(beste) - 1)]
        laengen = [kum[e] - kum[s] for s, e in runden]
        median = sorted(laengen)[len(laengen) // 2]
        nr = min(range(len(runden)), key=lambda i: abs(laengen[i] - median))
        s, e = runden[nr]
        auswahl = pkt[s:e + 1]
        abweichend = [i + 1 for i, L in enumerate(laengen) if abs(L - median) > median * 0.1]
        hinweise.append(f"{len(runden)} Runden erkannt, Runde {nr + 1} übernommen ({laengen[nr] / 1000:.2f} km)")
        if abweichend:
            hinweise.append("Abweichende Länge in Runde " + ", ".join(map(str, abweichend))
                            + " – evtl. Zusatzschleife; prüfe die Vorschau")
        rest = gesamt - (kum[beste[-1]] - kum[beste[0]])
        if rest > 50:
            hinweise.append(f"{rest:.0f} m vor der ersten bzw. nach der letzten Runde nicht übernommen")
        runden_anzahl = len(runden)
    else:
        auswahl = pkt
        runden_anzahl = 1
        hinweise.append("Eine Runde – komplette Spur übernommen")

    c = [(round(p[0], 6), round(p[1], 6)) for p in _vereinfachen([(p[0], p[1]) for p in auswahl])]
    zeiten = [p[3] for p in roh if p[3]]
    datum = None
    dauer_min = None
    if len(zeiten) >= 2:
        try:
            t0 = datetime.fromisoformat(zeiten[0].replace("Z", "+00:00"))
            t1 = datetime.fromisoformat(zeiten[-1].replace("Z", "+00:00"))
            datum, dauer_min = t0.date().isoformat(), round((t1 - t0).total_seconds() / 60)
        except ValueError:
            pass
    laenge = _kum(auswahl)[-1]
    start_m = next((round(p[2]) for p in auswahl if p[2] is not None), None)
    return {
        "start_m": start_m,
        "c": c,
        "km": round(laenge / 1000, 2),
        "gesamt_km": round(gesamt / 1000, 2),
        "runden": runden_anzahl,
        "geschlossen": _m(auswahl[0], auswahl[-1]) < 80,
        "hoehe": _profil_aus_gpx(auswahl),
        "hinweise": hinweise,
        "aufgezeichnet": datum,
        "dauer_min": dauer_min,
        "name": daten["name"],
    }
