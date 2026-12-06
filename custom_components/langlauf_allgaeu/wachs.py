"""Wachstipp je Gebiet aus dem Wetter (Open-Meteo).

Bewusst herstellerneutral: Wachsfarben unterscheiden sich je Marke, deshalb
nennen wir Temperaturbereiche. Grundlage ist die Lufttemperatur zur Laufzeit
(tagsüber), die Schneetemperatur liegt nie über 0 °C. Dazu Schneeart
(Neuschnee, Altschnee, nass/vereist) und Luftfeuchte als Feinkorrektur.
"""

from __future__ import annotations

# (obergrenze °C, schlüssel, titel, gleitwachs, haftwachs klassisch)
STUFEN = [
    (-15, "sehr_kalt", "sehr kalt", "Hartes Kaltwachs für unter −12 °C, sehr feine Struktur", "Hartes Haftwachs für unter −10 °C (dünn, mehrere Schichten)"),
    (-8, "kalt", "kalt", "Kaltwachs für ca. −8 bis −15 °C, feine Struktur", "Haftwachs für ca. −7 bis −15 °C"),
    (-3, "mittel", "mittelkalt", "Gleitwachs für ca. −3 bis −10 °C, feine bis mittlere Struktur", "Haftwachs für ca. −2 bis −8 °C"),
    (0, "um_null", "um 0 °C", "Gleitwachs für ca. +1 bis −4 °C, mittlere Struktur", "Haftwachs für ca. 0 bis −3 °C – bei Altschnee lieber Klister"),
    (99, "warm", "warm/nass", "Warmwachs für 0 bis +10 °C, grobe Struktur gegen Saugeffekt", "Klister für nassen Schnee (oder Skin-/Fellski)"),
]


def _stufe(t: float):
    for grenze, *rest in STUFEN:
        if t <= grenze:
            return rest
    return STUFEN[-1][1:]


def tipp(w: dict | None) -> dict | None:
    """Wetter eines Gebiets -> Wachstipp oder None (kein Schnee / keine Daten)."""
    if not w or w.get("temperatur") is None:
        return None
    if w.get("schneehoehe_cm") is not None and w["schneehoehe_cm"] < 5:
        return None
    heute = next((p for p in w.get("prognose") or [] if p.get("tag") == "heute"), None)
    tmin = heute.get("tmin") if heute else None
    tmax = heute.get("tmax") if heute else None
    if tmin is not None and tmax is not None:
        # Laufzeit tagsüber: näher am Tageshöchstwert
        basis = tmax - (tmax - tmin) * 0.3
    else:
        basis = w["temperatur"]
    basis = round(basis, 1)
    schluessel, titel, gleit, haft = _stufe(basis)
    neu24 = w.get("neuschnee_24h_cm") or 0
    neu72 = w.get("neuschnee_72h_cm") or 0
    regen = w.get("regen_48h_mm") or 0
    getaut = (w.get("tmax_24h") or -99) > 0
    hinweise: list[str] = []
    schnee = "normal"
    if neu24 >= 3 and basis <= 0:
        schnee = "Neuschnee"
        hinweise.append("Neuschnee hat scharfe Kristalle – eher eine Stufe kälter/härter wachsen")
    elif neu72 < 1 and (regen >= 2 or getaut) and basis < 0:
        schnee = "Altschnee, eisig"
        hinweise.append("Umgewandelter, harter Schnee – abriebfestes Wachs; klassisch meist Eisklister")
        if schluessel in ("um_null", "mittel"):
            haft = "Eisklister bzw. Grundklister mit dünnem Haftwachs darüber"
    elif basis > 0 and (regen >= 2 or neu24 >= 3):
        schnee = "nass"
        hinweise.append("Nasser Schnee – grobe Struktur, ggf. Nassschnee-Flüssigwachs als Abschluss")
    elif neu72 < 1:
        schnee = "Altschnee"
    feuchte = w.get("feuchte")
    if feuchte is not None and feuchte >= 85 and basis > -5:
        hinweise.append(f"Hohe Luftfeuchte ({round(feuchte)} %) – im Zweifel die wärmere Variante")
    if tmin is not None and tmax is not None and tmax - tmin >= 8:
        hinweise.append(f"Heute große Spanne ({round(tmin)} bis {round(tmax)} °C) – Wachs nach der Uhrzeit wählen, morgens kälter")
    return {
        "stufe": schluessel,
        "titel": titel,
        "temperatur": basis,
        "schnee": schnee,
        "skating": gleit,
        "klassisch": haft,
        "hinweise": hinweise,
    }
