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
        # Loipen-Routen (Relationen mit piste:type=nordic): Name + Mitgliedswege,
        # auch wenn die Wege selbst nicht als Loipe markiert sind
        f'(rel["piste:type"="nordic"]({s},{w},{n},{e});'
        # Ski-Routen ohne piste:type nur, wenn der Name eindeutig eine Loipe ist (keine Skitouren/Abfahrten)
        f'rel["route"="ski"][!"piste:type"]["name"~"loipe|langlauf|skating|skate|rundkurs",i]({s},{w},{n},{e});)->.r;'
        f'.r out body qt;'
        f'way(r.r)["piste:type"!="nordic"];'
        f'out geom qt;'
    )


def wege_aus_overpass(daten: dict) -> list[dict]:
    """Overpass-Antwort in kompakte Loipenabschnitte umwandeln."""
    wege = []
    # Way-ID -> Loipen-Routen (Relationen), zu denen der Weg gehört
    routen: dict[int, list[dict]] = {}
    for el in daten.get("elements", []):
        if el.get("type") != "relation":
            continue
        rt = el.get("tags", {})
        if rt.get("piste:grooming") in ("backcountry", "scooter"):
            continue
        for m in el.get("members", []):
            if m.get("type") == "way":
                routen.setdefault(m["ref"], []).append(rt)
    gesehen = set()
    for el in daten.get("elements", []):
        if el.get("type") != "way" or "geometry" not in el or el["id"] in gesehen:
            continue
        gesehen.add(el["id"])
        tags = dict(el.get("tags", {}))
        rels = routen.get(el["id"], [])
        if tags.get("piste:type") != "nordic":
            if not rels:
                continue  # nur Wege, die ausdrücklich Loipe sind oder zu einer Loipen-Route gehören
            tags = {**{k: v for k, v in rels[0].items() if k.startswith("piste:")}, "lit": tags.get("lit")}
        if tags.get("piste:grooming") in ("backcountry", "scooter"):
            continue  # keine gespurten Langlaufloipen
        punkte = [[round(p["lat"], 5), round(p["lon"], 5)] for p in el["geometry"]]
        punkte = vereinfache(punkte)
        grooming = (tags.get("piste:grooming") or "").replace(";", "+")
        wege.append(
            {
                "id": el["id"],
                "n": tags.get("piste:name") or (tags.get("name") if tags.get("piste:type") == "nordic" and el.get("tags", {}).get("piste:type") == "nordic" else None)
                or next((r.get("piste:name") or r.get("name") for r in rels if r.get("piste:name") or r.get("name")), None),
                "rn": [r.get("piste:name") or r.get("name") for r in rels if r.get("piste:name") or r.get("name")] or None,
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


# ---------------------------------------------------------------- Loipen-Abgleich
_UMLAUTE = (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss"))
_STOPP = {
    "loipe", "loipen", "runde", "rundkurs", "rundloipe", "verbindungsloipe", "verbindung",
    "dorfloipe", "nach", "und", "ueber", "von", "vom", "zum", "zur", "der", "die", "das",
    "dem", "den", "am", "im", "an", "bei", "grosse", "kleine", "gross", "klein", "skating",
    "klassisch", "classic", "rund", "um", "mit", "st", "sankt", "ab", "bis",
}


def normiere(text: str | None) -> str:
    import re as _re

    t = (text or "").lower()
    for a, b in _UMLAUTE:
        t = t.replace(a, b)
    return _re.sub(r"[^a-z0-9]+", " ", t).strip()


def woerter(text: str | None) -> list[str]:
    return [w for w in normiere(text).split() if len(w) >= 3 and w not in _STOPP and not w.isdigit()]


def _passt(a: str, b: str) -> bool:
    if a == b:
        return True
    n = 6 if min(len(a), len(b)) >= 6 else min(len(a), len(b))
    return n >= 5 and a[:n] == b[:n]


def namens_aehnlichkeit(loipen_name: str, osm_name: str | None) -> float:
    """Anteil der Loipen-Wörter, die im OSM-Namen vorkommen (0..1)."""
    lw = woerter(loipen_name)
    ow = woerter(osm_name)
    if not lw or not ow:
        return 0.0
    treffer = sum(1 for w in lw if any(_passt(w, o) for o in ow))
    return treffer / len(lw)


def loipen_abgleichen(loipen: list[dict], wege: list[dict], max_km: float = 12.0) -> dict[str, list[int]]:
    """OSM-Abschnitte per Namensähnlichkeit einer Loipe zuordnen.

    loipen: [{"id", "name", "lat", "lon"}] – lat/lon = Bezugspunkt (Start oder Gebiet).
    Setzt weg["lp"] auf die beste Loipe (Ähnlichkeit >= 0.5) und gibt
    {loipe_id: [indizes der wege]} zurück.
    """
    ergebnis: dict[str, list[int]] = {}
    for i, weg in enumerate(wege):
        weg.pop("lp", None)
        weg.pop("lz", None)
        if not weg.get("n"):
            continue
        mitte = weg["c"][len(weg["c"]) // 2]
        bestes, best_s = None, 0.49
        for lp in loipen:
            if lp.get("lat") is None:
                continue
            if entfernung_km(mitte[0], mitte[1], lp["lat"], lp["lon"]) > max_km:
                continue
            s = max(namens_aehnlichkeit(lp["name"], n) for n in [weg["n"], *(weg.get("rn") or [])])
            if s > best_s:
                bestes, best_s = lp["id"], s
        if bestes:
            weg["lp"] = bestes
            ergebnis.setdefault(bestes, []).append(i)
    return ergebnis


def naechster_endpunkt(wege: list[dict], indizes: list[int], lat: float, lon: float) -> list[float] | None:
    best, best_d = None, 1e9
    for i in indizes:
        for p in (wege[i]["c"][0], wege[i]["c"][-1]):
            d = entfernung_km(lat, lon, p[0], p[1])
            if d < best_d:
                best, best_d = p, d
    return best


# ------------------------------------------------------------- Umlaute in Namen
_RUECK = (("ae", "ä"), ("oe", "ö"), ("ue", "ü"), ("Ae", "Ä"), ("Oe", "Ö"), ("Ue", "Ü"))


_GRUNDWORTSCHATZ = (
    "über Höhe Höhen Mühle Mühlen Mühlbach Brücke Grün Grüner Wäldle Wäldele Schützen Länder "
    "Dreiländer Süd Hütte Hütten Bühl Weißer Große Großer Märchenwald Steinbühl Gründels Schönau "
    "Füssen Günztal Günz Kühberg Mösle Fürst Rößle Röthenbach"
)


def umlaut_vokabular(texte) -> dict[str, str]:
    """Wörter mit Umlaut/ß aus Referenztexten: {umschrift_klein: original}."""
    import re as _re

    texte = list(texte) + [_GRUNDWORTSCHATZ]
    vok: dict[str, str] = {}
    for t in texte:
        for wort in _re.findall(r"[A-Za-zÄÖÜäöüß]+", t or ""):
            if any(c in wort for c in "äöüÄÖÜß"):
                um = wort
                for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("Ä", "Ae"), ("Ö", "Oe"), ("Ü", "Ue"), ("ß", "ss")):
                    um = um.replace(a, b)
                vok.setdefault(um.lower(), wort)
    return vok


def schoener_name(name: str, vok: dict[str, str]) -> str:
    """Umschriften (ue/oe/ae/ss) durch Umlaute ersetzen, wenn das Wort so belegt ist.

    Auch Wortanfänge zusammengesetzter Wörter werden erkannt (Gruentenseeloipe ->
    Grüntenseeloipe, wenn 'Grüntensee' belegt ist).
    """
    import re as _re

    def ersetze(m):
        wort = m.group(0)
        klein = wort.lower()
        if not any(x in klein for x in ("ae", "oe", "ue", "ss")):
            return wort
        if klein in vok:
            treffer = vok[klein]
        else:
            # längster belegter Wortanfang (mind. 5 Zeichen)
            treffer = None
            for n in range(len(klein) - 1, 4, -1):
                if klein[:n] in vok:
                    treffer = vok[klein[:n]] + wort[n:]
                    break
            if treffer is None:
                return wort
        return treffer[0].upper() + treffer[1:] if wort[0].isupper() else treffer[0].lower() + treffer[1:]

    return _re.sub(r"[A-Za-zÄÖÜäöüß]+", ersetze, name)


# ------------------------------------------------- Zuordnung über die Lage (streng)
def _laenge_km(punkte) -> float:
    return sum(entfernung_km(a[0], a[1], b[0], b[1]) for a, b in zip(punkte, punkte[1:]))


def netze_bilden(wege: list[dict], indizes: list[int], toleranz_km: float = 0.03) -> list[list[int]]:
    """Zusammenhängende Loipenstücke: Wege, deren Punkte sich (fast) berühren."""
    zelle = 0.0005  # ca. 40-55 m
    raster: dict[tuple[int, int], set[int]] = {}
    for i in indizes:
        for p in wege[i]["c"]:
            raster.setdefault((int(p[0] / zelle), int(p[1] / zelle)), set()).add(i)
    eltern = {i: i for i in indizes}

    def finde(i):
        while eltern[i] != i:
            eltern[i] = eltern[eltern[i]]
            i = eltern[i]
        return i

    for i in indizes:
        for p in (wege[i]["c"][0], wege[i]["c"][-1]):
            gx, gy = int(p[0] / zelle), int(p[1] / zelle)
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    for j in raster.get((gx + dx, gy + dy), ()):
                        if j == i or finde(j) == finde(i):
                            continue
                        if any(entfernung_km(p[0], p[1], q[0], q[1]) <= toleranz_km for q in wege[j]["c"]):
                            eltern[finde(i)] = finde(j)
    gruppen: dict[int, list[int]] = {}
    for i in indizes:
        gruppen.setdefault(finde(i), []).append(i)
    return list(gruppen.values())


def lage_zuordnen(
    loipen: list[dict], wege: list[dict], max_abstand_km: float = 0.3
) -> dict[str, list[int]]:
    """Noch freie Loipenstücke Loipen ohne Verlauf zuordnen – nur wenn eindeutig.

    loipen: [{"id", "lat", "lon", "km", "hat_verlauf", "genau"}]; nur Loipen mit
    genauem Startpunkt kommen in Frage. Ein Stück wird zugeordnet, wenn
    - es höchstens max_abstand_km vom Startpunkt entfernt beginnt/vorbeiführt,
    - genau eine Loipe (mit oder ohne Verlauf) dort startet,
    - diese Loipe nur dieses eine Stück in Reichweite hat und
    - die Länge passt (0,6- bis 1,7-fach der gemeldeten Länge, falls bekannt).
    """
    frei = [i for i, w in enumerate(wege) if not w.get("lp")]
    # Gebiete mit Loipen ohne bekannten Start: dort könnte jedes Stück auch zu diesen gehören
    unsicher = {l.get("gebiet") for l in loipen if l.get("lat") is None}
    netze = netze_bilden(wege, frei)
    kandidaten: dict[str, list[int]] = {}
    nahe_loipen: dict[int, set[str]] = {}
    for n_idx, netz in enumerate(netze):
        punkte = [p for i in netz for p in wege[i]["c"]]
        box = (min(p[0] for p in punkte) - 0.004, max(p[0] for p in punkte) + 0.004,
               min(p[1] for p in punkte) - 0.006, max(p[1] for p in punkte) + 0.006)
        for l in loipen:
            if l.get("lat") is None or not (box[0] <= l["lat"] <= box[1] and box[2] <= l["lon"] <= box[3]):
                continue
            d = min(entfernung_km(l["lat"], l["lon"], p[0], p[1]) for p in punkte)
            if d <= max_abstand_km:
                nahe_loipen.setdefault(n_idx, set()).add(l["id"])
                if not l.get("hat_verlauf") and l.get("genau") in ("startpunkt", "recherchiert"):
                    kandidaten.setdefault(l["id"], []).append(n_idx)
    ergebnis: dict[str, list[int]] = {}
    km_von = {l["id"]: l.get("km") for l in loipen}
    gebiet_von = {l["id"]: l.get("gebiet") for l in loipen}
    for lid, liste in kandidaten.items():
        if gebiet_von.get(lid) in unsicher:
            continue
        if len(liste) != 1 or len(nahe_loipen.get(liste[0], ())) != 1:
            continue  # mehrdeutig: lieber kein Verlauf als ein falscher
        netz = netze[liste[0]]
        laenge = sum(_laenge_km(wege[i]["c"]) for i in netz)
        km = km_von.get(lid)
        if km and not (0.6 * km <= laenge <= 1.7 * km):
            continue
        if not km and laenge > 15:
            continue
        for i in netz:
            wege[i]["lp"] = lid
            wege[i]["lz"] = "lage"
        ergebnis[lid] = netz
    return ergebnis


# ------------------------------------------- Vorschläge zum Bestätigen (Nutzer entscheidet)
def vorschlaege(
    loipen: list[dict], wege: list[dict], abgelehnt: dict[str, list], max_abstand_km: float = 1.5
) -> dict[str, dict]:
    """Je Loipe ohne Verlauf das nächstgelegene freie OSM-Loipenstück als Vorschlag.

    Nur Wege, die in OSM ausdrücklich Loipe sind (bzw. zu einer Loipen-Route gehören).
    Bei großen Netzen werden nur die Wege im Umkreis der Loipenlänge vorgeschlagen.
    Abgelehnte Wege (je Loipe) werden nicht erneut vorgeschlagen.
    """
    frei = [i for i, w in enumerate(wege) if not w.get("lp")]
    netze = netze_bilden(wege, frei)
    info = []
    for netz in netze:
        punkte = [p for i in netz for p in wege[i]["c"]]
        info.append((netz, punkte, (
            min(p[0] for p in punkte) - 0.015, max(p[0] for p in punkte) + 0.015,
            min(p[1] for p in punkte) - 0.022, max(p[1] for p in punkte) + 0.022,
        )))
    erg: dict[str, dict] = {}
    for l in loipen:
        if l.get("hat_verlauf") or l.get("lat") is None:
            continue
        nein = {str(x) for x in abgelehnt.get(l["id"], [])}
        bester = None
        for netz, punkte, box in info:
            if not (box[0] <= l["lat"] <= box[1] and box[2] <= l["lon"] <= box[3]):
                continue
            kandidaten = [i for i in netz if str(wege[i]["id"]) not in nein]
            if not kandidaten:
                continue
            d = min(entfernung_km(l["lat"], l["lon"], p[0], p[1]) for i in kandidaten for p in wege[i]["c"])
            if d <= max_abstand_km and (bester is None or d < bester[0]):
                bester = (d, kandidaten)
        if not bester:
            continue
        d, kandidaten = bester
        km = l.get("km")
        laenge = sum(_laenge_km(wege[i]["c"]) for i in kandidaten)
        if laenge > (2.5 * km if km else 15):
            # großes Netz: nur Wege im Umkreis der halben Loipenlänge um den Start
            radius = max(1.0, (km or 6) / 2 + 0.3) + d
            kandidaten = [
                i for i in kandidaten
                if min(entfernung_km(l["lat"], l["lon"], p[0], p[1]) for p in wege[i]["c"]) <= radius
            ]
            laenge = sum(_laenge_km(wege[i]["c"]) for i in kandidaten)
        if not kandidaten:
            continue
        namen = sorted({wege[i].get("n") for i in kandidaten if wege[i].get("n")})
        erg[l["id"]] = {
            "wege": [wege[i]["id"] for i in kandidaten],
            "abstand_km": round(d, 2),
            "laenge_km": round(laenge, 1),
            "namen": namen[:3],
        }
    return erg


def bestaetigte_anwenden(wege: list[dict], zuordnung: dict[str, list[int]], bestaetigt: dict[str, list]) -> set[str]:
    """Vom Nutzer bestätigte Zuordnungen haben Vorrang vor jeder Automatik."""
    index = {str(w["id"]): i for i, w in enumerate(wege)}
    erledigt = set()
    for lid, ids in bestaetigt.items():
        idx = [index[str(x)] for x in ids if str(x) in index]
        if not idx:
            continue
        for andere, liste in zuordnung.items():
            if andere != lid:
                zuordnung[andere] = [i for i in liste if i not in idx]
        for i in idx:
            wege[i]["lp"] = lid
            wege[i]["lz"] = "bestaetigt"
        zuordnung[lid] = sorted(set(zuordnung.get(lid, [])) | set(idx))
        erledigt.add(lid)
    for andere in [k for k, v in zuordnung.items() if not v]:
        del zuordnung[andere]
    return erledigt
