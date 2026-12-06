"""Bewertung je Loipe (0–100) und Begründung – Grundlage für „Heute empfohlen“.

Grundsätze:
- Gespurt laut frischer Meldung ist die Voraussetzung für eine echte Empfehlung.
  Ohne Meldung gibt es höchstens eine „vielleicht“-Einschätzung über das Wetter.
- Skating hat Vorrang, klassisch zählt weniger.
- Nähe zu Zuhause: Fokus bis ca. 60 Minuten Fahrt (vorerst Luftlinie als Näherung,
  ca. 45 km); weiter entfernte Loipen bleiben sichtbar, werden aber abgewertet.
- Wetter verändert die Punktzahl nur leicht; es ersetzt nie eine Meldung.
"""

from __future__ import annotations

STUFEN = ((70, "top", "Top"), (50, "gut", "gut"), (30, "moeglich", "möglich"), (0, "eher_nicht", "eher nicht"))


def _stufe(punkte: int) -> tuple[str, str]:
    for grenze, key, text in STUFEN:
        if punkte >= grenze:
            return key, text
    return "eher_nicht", "eher nicht"


def bewerten(l: dict, wetter: dict | None) -> dict:
    """l: ausgewertete Loipe (status, alter_h, vertrauen, entfernung_km, skating_km …)."""
    gruende: list[str] = []
    st = l.get("status")
    alter = l.get("alter_h")
    vertrauen = l.get("vertrauen") or 0.0

    # 1. Spur (max. 60)
    if st == "skating_gespurt":
        basis = 60 if alter is not None and alter <= 24 else 50 if alter is not None and alter <= 48 else 30
        gruende.append(
            "Skating gespurt " + ("heute/gestern" if alter is not None and alter <= 24 else "vor 1–2 Tagen" if alter is not None and alter <= 48 else "laut älterer Meldung")
        )
    elif st == "nur_klassisch":
        basis = 25 if alter is not None and alter <= 48 else 15
        gruende.append("nur klassisch gespurt")
    elif st == "nicht_gespurt":
        return {"punkte": 0, "stufe": "eher_nicht", "stufe_text": "eher nicht", "gruende": ["laut Meldung nicht gespurt"]}
    else:
        basis = 0
        gruende.append("keine aktuelle Meldung")
    punkte = basis * (0.5 + 0.5 * vertrauen) if basis else 0.0
    if l.get("widerspruch"):
        punkte -= 10
        gruende.append("Quellen widersprechen sich")

    # 2. Wetter (−15 … +15, ohne Meldung höchstens +15 als „vielleicht“)
    if wetter:
        hoehe = wetter.get("schneehoehe_cm")
        if hoehe is not None:
            if hoehe >= 30:
                punkte += 10
                gruende.append(f"gute Schneelage (~{hoehe} cm laut Modell)")
            elif hoehe >= 15:
                punkte += 5
            elif hoehe < 5 and basis == 0:
                punkte -= 5
        if (wetter.get("regen_48h_mm") or 0) >= 2 and (hoehe or 0) > 0:
            punkte -= 10
            gruende.append("Regen auf Schnee")
        if (wetter.get("tmax_24h") or -99) > 3 and (hoehe or 0) > 0:
            punkte -= 5
            gruende.append("Tauwetter")
        if (wetter.get("neuschnee_24h_cm") or 0) >= 5:
            if basis:
                punkte -= 5
                gruende.append("Neuschnee seit der Meldung möglich")
            else:
                punkte += 5
                gruende.append("frischer Neuschnee – Spuren wahrscheinlich bald")

    # 3. Entfernung: echte Fahrzeit, sonst Luftlinie als Näherung
    f = l.get("fahrzeit_min")
    d = l.get("entfernung_km")
    if f is not None:
        if f <= 25:
            punkte += 20
            gruende.append(f"nah ({f} min Fahrt)")
        elif f <= 40:
            punkte += 12
        elif f <= 55:
            punkte += 5
        elif f > 75:
            punkte -= 10
            gruende.append(f"weit ({f} min Fahrt)")
    elif d is not None:
        if d <= 20:
            punkte += 20
            gruende.append(f"nah ({d:.0f} km Luftlinie)")
        elif d <= 35:
            punkte += 12
        elif d <= 45:
            punkte += 5
        elif d > 60:
            punkte -= 10
            gruende.append(f"weit ({d:.0f} km Luftlinie)")

    # 4. Länge (Skating bevorzugt)
    km = l.get("skating_km") if st != "nur_klassisch" else l.get("klassisch_km")
    if km:
        if km >= 10:
            punkte += 10
            gruende.append(f"{km:g} km")
        elif km >= 5:
            punkte += 5
        elif km < 2:
            punkte -= 5

    # 5. Favorit
    if l.get("favorit"):
        punkte += 5
        gruende.append("Favorit")

    # ohne Meldung: höchstens „möglich“ – und nur, wenn laut Modell genug Schnee liegt
    if basis == 0:
        genug_schnee = ((wetter or {}).get("schneehoehe_cm") or 0) >= 15
        punkte = min(punkte, 35 if genug_schnee else 15)

    p = max(0, min(100, round(punkte)))
    key, text = _stufe(p)
    return {"punkte": p, "stufe": key, "stufe_text": text, "gruende": gruende}
