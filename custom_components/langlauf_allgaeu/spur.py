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


_ZELLE = 15.0  # m


def _zelle(p) -> tuple[int, int]:
    return (round(p[0] * 111_320 / _ZELLE), round(p[1] * 111_320 * math.cos(math.radians(p[0])) / _ZELLE))


def _zellen(pkt: list) -> set:
    """Zellen einer Linie inkl. Nachbarn (≈ 20–30 m Korridor)."""
    erg = set()
    for p in pkt:
        r, c = _zelle(p)
        for dr in (-1, 0, 1):
            for dc in (-1, 0, 1):
                erg.add((r + dr, c + dc))
    return erg


def kernrunde(pkt: list, kum: list) -> dict | None:
    """Die „sauberste“ Runde aus einer Aufzeichnung mit mehreren Runden.

    1. An mehreren Ankerpunkten Runden zwischen gleichgerichteten Durchgängen bilden.
    2. Je Ankerwahl: Konsens = Stellen, die mindestens die Hälfte der Runden befahren.
       Wertung der Ankerwahl = Runden × typische Rundenlänge × Übereinstimmung – also wie viel
       der Aufzeichnung sich durch wiederholtes Rundenlaufen erklärt. Kleine Übungskringel
       oder Teilstücke erklären wenig und verlieren gegen die eigentliche Runde.
    3. In der besten Ankerwahl die Runde mit der größten Übereinstimmung zum Konsens
       (Einlaufen, Zusatzschleifen, Abkürzungen und Hin-und-her liegen außerhalb des Konsens).
    Ergebnis: {"s", "e", "runden", "laenge", "deckung"} oder None.
    """
    n = len(pkt)
    if n < 20:
        return None
    gesamt = kum[-1]
    beste_wahl = None
    anker_liste = sorted({next(i for i, k in enumerate(kum) if k >= gesamt * t)
                          for t in (0.06, 0.12, 0.18, 0.24, 0.3, 0.36, 0.42, 0.48, 0.54, 0.6, 0.66, 0.72, 0.78)})
    for anker in anker_liste:
        d = _durchgaenge(pkt, kum, anker)
        if len(d) < 3:  # mindestens zwei vollständige Runden
            continue
        runden = [(d[i], d[i + 1]) for i in range(len(d) - 1)]
        laengen = [kum[e] - kum[s] for s, e in runden]
        zellen = [_zellen(pkt[s:e + 1]) for s, e in runden]
        zaehl: dict = {}
        for z in zellen:
            for c in z:
                zaehl[c] = zaehl.get(c, 0) + 1
        schwelle = max(2, math.ceil(len(runden) / 2))
        konsens = {c for c, k in zaehl.items() if k >= schwelle}
        if not konsens:
            continue
        guete = []
        for (s, e), z in zip(runden, zellen):
            drin = tot = 0.0
            for k in range(s, e):
                L = kum[k + 1] - kum[k]
                tot += L
                if _zelle(pkt[k]) in konsens:
                    drin += L
            praezision = drin / tot if tot else 0
            vollst = len(z & konsens) / len(konsens)
            f1 = 2 * praezision * vollst / (praezision + vollst) if praezision + vollst else 0
            guete.append((f1, praezision))
        typisch = sorted(laengen)[len(laengen) // 2]
        mittel = sum(g[0] for g in guete) / len(guete)
        wertung = len(runden) * typisch * mittel
        nr = max(range(len(runden)), key=lambda i: (round(guete[i][0], 3), -abs(laengen[i] - typisch)))
        kandidat = (wertung, runden[nr], len(runden), laengen[nr], guete[nr][0])
        if beste_wahl is None or kandidat[0] > beste_wahl[0]:
            beste_wahl = kandidat
    if not beste_wahl or beste_wahl[4] < 0.6:
        return None
    _, (s, e), anzahl, laenge, f1 = beste_wahl
    return {"s": s, "e": e, "runden": anzahl, "laenge": laenge, "deckung": f1}


def _zacken_weg(runde: list, max_umweg_m: float = 200, nah_m: float = 12) -> list:
    """Kurze Abstecher/Kringel entfernen: Kommt die Spur nach höchstens max_umweg_m wieder
    auf nah_m an eine frühere Stelle zurück, wird das Stück dazwischen gestrichen."""
    if len(runde) < 10:
        return runde
    kum = _kum(runde)
    gesamt = kum[-1]
    erg, i = [], 0
    while i < len(runde):
        erg.append(runde[i])
        sprung = None
        j = i + 2
        while j < len(runde) and kum[j] - kum[i] <= min(max_umweg_m, gesamt * 0.3):
            if _m(runde[i], runde[j]) < nah_m and kum[j] - kum[i] > 3 * nah_m:
                sprung = j
            j += 1
        i = sprung if sprung else i + 1
    return erg


def _drehen(runde: list, ziel) -> list:
    """Geschlossene Runde so drehen, dass sie am Punkt nächst `ziel` beginnt."""
    if len(runde) < 3 or _m(runde[0], runde[-1]) > 60:
        return runde
    i = min(range(len(runde)), key=lambda k: _m(runde[k], ziel))
    kern = runde[:-1]
    return kern[i:] + kern[:i] + [kern[i]]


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


def aufzeichnung_linie(text: str, max_punkte: int = 4000) -> list:
    """Ganze Aufzeichnung als Linie (3 m vereinfacht) – Vorlage zum Nachzeichnen im Editor."""
    pkt = _ausduennen(lesen(text)["punkte"])
    c = _vereinfachen([(p[0], p[1]) for p in pkt], 3)
    if len(c) > max_punkte:
        c = _vereinfachen(c, 6)
    return [(round(p[0], 6), round(p[1], 6)) for p in c[:max_punkte]]


def gpx_aus_linie(c: list, vorlage_text: str | None = None) -> str:
    """GPX aus einer (bearbeiteten) Linie; Höhen vom nächstgelegenen Punkt der Original-Aufzeichnung."""
    vorlage = []
    if vorlage_text:
        try:
            vorlage = [p for p in lesen(vorlage_text)["punkte"] if p[2] is not None]
        except ValueError:
            vorlage = []
    raster: dict = {}
    for p in vorlage:
        raster.setdefault(_zelle(p), []).append(p)

    def hoehe(p):
        r, c_ = _zelle(p)
        kand = [q for dr in (-2, -1, 0, 1, 2) for dc in (-2, -1, 0, 1, 2) for q in raster.get((r + dr, c_ + dc), [])]
        return min(kand, key=lambda q: _m(q, p))[2] if kand else None

    teile = []
    for la, lo in c:
        h = hoehe((la, lo)) if raster else None
        teile.append(f'<trkpt lat="{la}" lon="{lo}">' + (f"<ele>{h:.1f}</ele>" if h is not None else "") + "</trkpt>")
    return "<gpx><trk><name>Bearbeitete Spur</name><trkseg>" + "".join(teile) + "</trkseg></trk></gpx>"


def auswerten(text: str, ganz: bool = False) -> dict:
    """Komplette Auswertung: Runden erkennen, eine übernehmen, Kennzahlen.

    ganz=True: keine Rundenerkennung – die Linie gilt so, wie sie ist (z. B. von Hand bearbeitet).
    """
    daten = lesen(text)
    roh = daten["punkte"]
    pkt = _ausduennen(roh)
    kum = _kum(pkt)
    gesamt = kum[-1]
    if gesamt < 300:
        raise ValueError("Spur ist kürzer als 300 m")
    if ganz:
        return _ergebnis(daten, roh, pkt, gesamt, 1, ["Von Hand bearbeitete Spur – so übernommen"])

    hinweise = []
    kr = kernrunde(pkt, kum)
    if kr:
        runde = pkt[kr["s"]:kr["e"] + 1]
        weit = max(runde, key=lambda q: _m(q, pkt[0]))  # Naht erst weit weg vom Einstieg legen …
        runde = _zacken_weg(_drehen(runde, weit))  # … dann Zacken entfernen (auch die am Einstieg)
        auswahl = _drehen(runde, pkt[0])  # Start dort, wo die Aufzeichnung auf die Runde trifft
        runden_anzahl = kr["runden"]
        hinweise.append(f"{kr['runden']} Runden erkannt – sauberste Runde übernommen ({_kum(auswahl)[-1] / 1000:.2f} km, "
                        f"{round(kr['deckung'] * 100)} % Übereinstimmung mit allen Runden)")
        weg = gesamt - kr["laenge"] * kr["runden"]
        if weg > 150:
            hinweise.append(f"Etwa {weg / 1000:.1f} km Zustieg, Einlaufen, Abkürzungen, Zusatzschleifen oder Hin-und-her nicht übernommen".replace(".", ","))
        return _ergebnis(daten, roh, auswahl, gesamt, runden_anzahl, hinweise)

    # Runden suchen: Anker an mehreren Stellen probieren (Zustieg am Anfang umgehen)
    beste: list[int] = []
    for anteil in (0.1, 0.25, 0.4):
        anker = next(i for i, k in enumerate(kum) if k >= gesamt * anteil)
        d = _durchgaenge(pkt, kum, anker)
        if len(d) > len(beste):
            beste = d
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

    return _ergebnis(daten, roh, auswahl, gesamt, runden_anzahl, hinweise)


def _ergebnis(daten: dict, roh: list, auswahl: list, gesamt: float, runden_anzahl: int, hinweise: list) -> dict:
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
