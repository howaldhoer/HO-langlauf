"""Status- und Frische-Bewertung einer Meldung (ohne Home-Assistant-Abhängigkeit)."""

from __future__ import annotations

from datetime import datetime

from .const import (
    AELTER_STUNDEN,
    FRISCH_STUNDEN,
    ST_KEINE,
    ST_KLASSISCH,
    ST_NICHT,
    ST_SKATING,
    ST_UNBEKANNT,
)


def frische(gemeldet_am: str | None, jetzt: datetime) -> tuple[str, float | None]:
    """('aktuell'|'aelter'|'veraltet'|'keine', Alter in Stunden)."""
    if not gemeldet_am:
        return "keine", None
    try:
        zeit = datetime.fromisoformat(gemeldet_am)
    except ValueError:
        return "keine", None
    alter_h = (jetzt - zeit).total_seconds() / 3600
    if alter_h <= FRISCH_STUNDEN:
        return "aktuell", alter_h
    if alter_h <= AELTER_STUNDEN:
        return "aelter", alter_h
    return "veraltet", alter_h


def status(meldung: dict | None, jetzt: datetime) -> dict:
    """Offiziellen Status eines Gebiets aus der Meldung ableiten.

    Regeln:
    - Keine Meldung bedeutet nie 'geschlossen', sondern 'keine_meldung'.
    - 0 km gespurt bei veralteter Meldung gilt als 'unbekannt'.
    """
    if not meldung:
        return {"status": ST_KEINE, "frische": "keine", "alter_h": None}
    stufe, alter_h = frische(meldung.get("gemeldet_am"), jetzt)
    skating = meldung.get("km_skating_gespurt") or 0
    klassisch = meldung.get("km_klassisch_gespurt") or 0
    if stufe == "keine":
        st = ST_KEINE
    elif skating > 0:
        st = ST_SKATING
    elif klassisch > 0:
        st = ST_KLASSISCH
    elif stufe == "veraltet":
        st = ST_UNBEKANNT
    else:
        st = ST_NICHT
    return {"status": st, "frische": stufe, "alter_h": alter_h}


def loipen_status(loipe: dict, gebiet_status: dict) -> str:
    """Status einer einzelnen Loipe aus Loipen-Flags und Frische der Gebietsmeldung."""
    if gebiet_status["frische"] == "keine":
        return ST_KEINE
    if gebiet_status["frische"] == "veraltet":
        # alte "gespurt"-Angaben sind nicht mehr belastbar
        return ST_UNBEKANNT
    sk, kl = loipe.get("skating_gespurt"), loipe.get("klassisch_gespurt")
    if sk is True:
        return ST_SKATING
    if kl is True:
        return ST_KLASSISCH
    if sk is False or kl is False:
        return ST_NICHT
    return ST_UNBEKANNT
