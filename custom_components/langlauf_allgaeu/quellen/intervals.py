"""intervals.icu: Langlauf-Aktivitäten der verbundenen Uhren (Suunto, Garmin) abholen.

Nur Aktivitäten vom Typ Langlauf (NordicSki) – alles andere wird ignoriert.
Anmeldung: Basic-Auth mit Benutzer „API_KEY“ und dem persönlichen Schlüssel.
"""
from __future__ import annotations

BASIS = "https://intervals.icu/api/v1"
LANGLAUF_TYPEN = {"NordicSki"}


def ist_langlauf(a: dict) -> bool:
    return a.get("type") in LANGLAUF_TYPEN


def liste_url(athlet: str) -> str:
    return f"{BASIS}/athlete/{athlet or '0'}/activities"


def gpx_url(aid: str) -> str:
    return f"{BASIS}/activity/{aid}/gpx-file"


def zusammenfassung(a: dict) -> dict:
    """Eckdaten ohne GPS-Spur (falls die Datei nicht abrufbar ist, z. B. aus Strava übernommen)."""
    start = a.get("start_date") or a.get("start_date_local")
    if start and start.endswith("Z"):
        start = start[:-1] + "+00:00"
    return {
        "start": start,
        "datum": (a.get("start_date_local") or start or "")[:10] or None,
        "dauer_min": round((a.get("elapsed_time") or a.get("moving_time") or 0) / 60) or None,
        "km": round((a.get("distance") or 0) / 1000, 2),
        "hm_auf": round(a["total_elevation_gain"]) if a.get("total_elevation_gain") is not None else None,
        "name": a.get("name"),
        "c": [],
    }
