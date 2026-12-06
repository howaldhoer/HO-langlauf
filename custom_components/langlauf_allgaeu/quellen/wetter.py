"""Wetter und Schnee je Gebiet von Open-Meteo (kostenlos, ohne Schlüssel, CC BY 4.0).

Eine Anfrage für alle Gebiete. Die Höhe wird auf die typische Starthöhe der
Loipen im Gebiet gesetzt, damit Temperatur und Schnee zur Loipe passen.
Schneehöhe ist ein Modellwert (keine Messung) und wird so gekennzeichnet.
"""

from __future__ import annotations

from datetime import datetime, timedelta

URL = "https://api.open-meteo.com/v1/forecast"
NAMENSNENNUNG = "Wetterdaten: Open-Meteo.com (CC BY 4.0)"
STUENDLICH = "temperature_2m,snowfall,rain,snow_depth"
TAEGLICH = "temperature_2m_max,temperature_2m_min,snowfall_sum,rain_sum,weather_code"

WETTER_TEXT = {
    0: "klar", 1: "überwiegend klar", 2: "teils bewölkt", 3: "bedeckt", 45: "Nebel", 48: "Reifnebel",
    51: "leichter Niesel", 53: "Niesel", 55: "starker Niesel", 56: "gefrierender Niesel", 57: "gefrierender Niesel",
    61: "leichter Regen", 63: "Regen", 65: "starker Regen", 66: "gefrierender Regen", 67: "gefrierender Regen",
    71: "leichter Schneefall", 73: "Schneefall", 75: "starker Schneefall", 77: "Schneegriesel",
    80: "Regenschauer", 81: "Regenschauer", 82: "starke Regenschauer", 85: "Schneeschauer", 86: "starke Schneeschauer",
    95: "Gewitter", 96: "Gewitter mit Hagel", 99: "Gewitter mit Hagel",
}
_TAGE = ("Mo", "Di", "Mi", "Do", "Fr", "Sa", "So")


def parameter(orte: list[tuple[float, float, float | None]]) -> dict[str, str]:
    """orte: [(lat, lon, hoehe_m | None)] in fester Reihenfolge."""
    return {
        "latitude": ",".join(f"{o[0]:.4f}" for o in orte),
        "longitude": ",".join(f"{o[1]:.4f}" for o in orte),
        "elevation": ",".join(str(round(o[2])) if o[2] else "nan" for o in orte),
        "current": "temperature_2m,weather_code,snow_depth,relative_humidity_2m",
        "hourly": STUENDLICH,
        "daily": TAEGLICH,
        "past_days": "3",
        "forecast_days": "4",
        "timezone": "Europe/Berlin",
    }


def _summe(werte, ab: int, bis: int) -> float:
    return round(sum(v or 0 for v in werte[max(0, ab):max(0, bis)]), 1)


def auswerten(antwort: dict, jetzt: datetime) -> dict:
    """Eine Ortsantwort -> kompakte Kennzahlen + Hinweise. jetzt: naive Ortszeit."""
    st = antwort.get("hourly") or {}
    zeiten = [datetime.fromisoformat(t) for t in st.get("time", [])]
    i = max((k for k, t in enumerate(zeiten) if t <= jetzt), default=0) + 1  # Stunden bis einschl. jetzt
    schnee = st.get("snowfall") or []
    regen = st.get("rain") or []
    temp = st.get("temperature_2m") or []
    tiefe = st.get("snow_depth") or []
    cur = antwort.get("current") or {}
    hoehe_cm = cur.get("snow_depth")
    hoehe_cm = round(hoehe_cm * 100) if hoehe_cm is not None else None
    t24 = [t for t in temp[max(0, i - 24):i] if t is not None]
    erg = {
        "temperatur": cur.get("temperature_2m"),
        "wetter": WETTER_TEXT.get(cur.get("weather_code"), None),
        "hoehe_m": antwort.get("elevation"),
        "feuchte": cur.get("relative_humidity_2m"),
        "schneehoehe_cm": hoehe_cm,
        "neuschnee_24h_cm": _summe(schnee, i - 24, i),
        "neuschnee_72h_cm": _summe(schnee, i - 72, i),
        "regen_48h_mm": _summe(regen, i - 48, i),
        "tmax_24h": max(t24) if t24 else None,
        "tmin_24h": min(t24) if t24 else None,
        "schnee_vor_48h_cm": round((tiefe[i - 49] or 0) * 100) if i - 49 >= 0 and i - 49 < len(tiefe) else None,
        "prognose": [],
    }
    tg = antwort.get("daily") or {}
    heute = jetzt.date()
    for k, tag in enumerate(tg.get("time", [])):
        d = datetime.fromisoformat(tag).date()
        if d < heute or d > heute + timedelta(days=3):
            continue
        erg["prognose"].append(
            {
                "tag": "heute" if d == heute else "morgen" if d == heute + timedelta(days=1) else _TAGE[d.weekday()],
                "datum": tag,
                "tmin": tg["temperature_2m_min"][k],
                "tmax": tg["temperature_2m_max"][k],
                "schnee_cm": tg["snowfall_sum"][k],
                "regen_mm": tg["rain_sum"][k],
                "wetter": WETTER_TEXT.get(tg["weather_code"][k]),
            }
        )
    erg["hinweise"] = hinweise(erg)
    return erg


def hinweise(w: dict) -> list[str]:
    """Kurze, vorsichtige Einschätzung (kein Ersatz für eine Loipenmeldung)."""
    h: list[str] = []
    hoehe = w.get("schneehoehe_cm")
    if hoehe is not None:
        if hoehe < 5:
            h.append("Kaum Schnee laut Modell – Spuren unwahrscheinlich")
        elif hoehe < 15:
            h.append(f"Wenig Schnee laut Modell ({hoehe} cm) – Spuren nur auf gut präparierten Loipen")
    if (w.get("neuschnee_24h_cm") or 0) >= 5:
        h.append(f"Neuschnee {w['neuschnee_24h_cm']:.0f} cm in 24 h – gespurt wird oft erst danach")
    elif (w.get("neuschnee_72h_cm") or 0) >= 10:
        h.append(f"Neuschnee {w['neuschnee_72h_cm']:.0f} cm in 3 Tagen")
    if (w.get("regen_48h_mm") or 0) >= 2 and (hoehe or 0) > 0:
        h.append(f"Regen auf Schnee ({w['regen_48h_mm']:.0f} mm in 48 h) – Spur nass, bei Frost vereist")
    if (w.get("tmax_24h") or -99) > 3 and (hoehe or 0) > 0:
        h.append("Tauwetter – weicher, nasser Schnee")
    elif (w.get("tmax_24h") or -99) > 0 and (w.get("temperatur") or 0) < -2 and (hoehe or 0) > 0:
        h.append("Nach Antauen wieder Frost – harte, eisige Spur möglich")
    kommend = [p for p in w.get("prognose", []) if p["tag"] != "heute" and (p.get("schnee_cm") or 0) >= 5]
    if kommend:
        p = max(kommend, key=lambda x: x["schnee_cm"])
        h.append(f"Schneefall erwartet: {p['tag']} ca. {p['schnee_cm']:.0f} cm")
    return h
