"""Loipenbericht von allgaeu.de (Allgäu GmbH).

Die Seite bindet den Schneebericht als Widget des Dienstleisters eberl-online ein.
Das Widget liest seine Daten aus einer JSON-Schnittstelle; Adresse und
clientseitiger Schlüssel stehen als data-Attribute im HTML der Seite. Wir lesen
beides bei jedem Abruf frisch von der Seite (nichts fest im Code), stellen dieselbe
Anfrage wie das Widget und laden GPX-Strecken nur von download.eberl-online.net.

Nutzung mit den Seitenbetreibern abgestimmt (private Nutzung, Quelle wird genannt).
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET

SEITE = "https://www.allgaeu.de/draussen/schneebericht-pois?mappingField=6347b084e1f76b6f39293feb"
MAPPING_FELD = "6347b084e1f76b6f39293feb"  # Kategorie „Langlaufen“ im Widget
DETAIL_URL = "https://www.allgaeu.de/draussen/schneebericht-detail/#{slug}?mappingField=" + MAPPING_FELD
SEITENGROESSE = 100
# eberl-online: Teil der allgaeu.de-Freigabe; Outdooractive: Freigabe per Mail vom 06.12.2026
# (private Nutzung über die bestehenden Download-Links, ohne eigenen Zugang)
GPX_ERLAUBT = ("https://download.eberl-online.net/", "https://www.outdooractive.com/download.tour.gpx")
OUTDOORACTIVE = "https://www.outdooractive.com/"


def outdooractive_tour(gpx_url: str | None) -> str | None:
    """Tourseite zu einem Outdooractive-Downloadlink (für die Quellenangabe)."""
    m = re.search(r"outdooractive\.com/download\.tour\.gpx\?i=(\d+)", gpx_url or "")
    return f"https://www.outdooractive.com/de/r/{m.group(1)}" if m else None
HEADER = {"Origin": "https://www.allgaeu.de", "Referer": SEITE, "Accept": "application/json"}

_KEY = re.compile(r'data-api-key="([^"]+)"')
_URL = re.compile(r'data-api-url="([^"]+)"')
_TAG = re.compile(r"<[^>]+>")


def parse_konfig(html: str) -> tuple[str, str] | None:
    """(api_url, schluessel) aus dem Seiten-HTML, sonst None."""
    k, u = _KEY.search(html), _URL.search(html)
    if not k or not u:
        return None
    url = u.group(1)
    return (url if url.endswith("/") else url + "/"), k.group(1)


def abfrage_parameter(schluessel: str, skip: int) -> dict[str, str]:
    """Dieselben Parameter, die das Widget beim Laden der Liste verwendet."""
    return {
        "extended": "1",
        "$sort": "-x-open-close",
        "direction": "asc",
        "selectedMappingField": MAPPING_FELD,
        "apiKey": schluessel,
        "$skip": str(skip),
        "$limit": str(SEITENGROESSE),
    }


def ohne_schluessel(text: str, schluessel: str | None) -> str:
    """Fehlermeldungen dürfen den Schlüssel nicht enthalten (Logs, Attribute)."""
    if schluessel:
        text = text.replace(schluessel, "***")
    return re.sub(r"apiKey=[^&\s'\"]+", "apiKey=***", text)


_TECHNIK = {
    "classicAndSkating": (True, True),
    "classic": (False, True),
    "skating": (True, False),
}
_SCHWIERIG = {"easy": "leicht", "intermediate": "mittel", "hard": "schwer"}
_STATUS = {"open": "offen", "closed": "geschlossen"}


def _gespurt_am(state: dict) -> str | None:
    """lastDateGroomed ist Mitternacht Ortszeit als UTC (z. B. 2026-02-19T23:00Z)."""
    datum = state.get("lastDateGroomed")
    if not datum:
        return None
    zeit = (state.get("lastTimeGroomed") or "").strip()
    return f"{datum}|{zeit}" if zeit and zeit != "00:00:00" else datum


def parse_pois(daten: list[dict]) -> list[dict]:
    """Rohdaten -> vereinfachte Loipenliste (Zeiten noch in UTC, ISO)."""
    loipen = []
    for p in daten:
        if p.get("deleted") or p.get("hidden") or p.get("active") is False:
            continue
        if p.get("categoryURIPart") not in (None, "", "loipe"):
            continue
        state = p.get("state") or {}
        sk, kl = _TECHNIK.get(state.get("trackType") or "", (None, None))
        geo = p.get("geo") or {}
        lat, lon = geo.get("lat"), geo.get("lng")
        gpx = ((p.get("route") or {}).get("gpx") or {}).get("url") or ""
        info = _TAG.sub(" ", state.get("stateInfo") or "").strip() or None
        laenge = state.get("length")
        adresse = p.get("address") or {}
        loipen.append(
            {
                "id": p["_id"],
                "name": (p.get("title") or "").strip(),
                "slug": p.get("slug"),
                "ort": adresse.get("city") or None,
                "land": adresse.get("country") or None,
                "website": adresse.get("website") or None,
                "lat": float(lat) if lat is not None else None,
                "lon": float(lon) if lon is not None else None,
                "status": _STATUS.get(state.get("state") or "", "unbekannt"),
                "hinweis": info,
                "skating": sk,
                "klassisch": kl,
                "laenge_km": round(laenge / 1000, 1) if laenge else None,
                "schwierigkeit": _SCHWIERIG.get(state.get("difficulty") or ""),
                "hoehendiff_m": state.get("heightDifference") or None,
                "gespurt_am_utc": _gespurt_am(state),
                "aktualisiert_utc": p.get("updatedAt"),
                "gpx": gpx or None,
                "gpx_ladbar": bool(gpx) and gpx.startswith(GPX_ERLAUBT),
                "gpx_quelle": "outdooractive" if gpx.startswith(OUTDOORACTIVE) else "allgaeu_de" if gpx else None,
                "datenquelle": p.get("dataSource") or None,
                "parkgebuehr": {"withFee": True, "withoutFee": False}.get(state.get("withWithoutParkingFee") or ""),
            }
        )
    return loipen


def parse_gpx(text: str | bytes) -> list[list[float]]:
    """Track- oder Routenpunkte als [[lat, lon], ...]."""
    try:
        wurzel = ET.fromstring(text)
    except ET.ParseError:
        return []
    punkte = []
    for el in wurzel.iter():
        tag = el.tag.rsplit("}", 1)[-1]
        if tag in ("trkpt", "rtept"):
            try:
                punkte.append([round(float(el.get("lat")), 5), round(float(el.get("lon")), 5)])
            except (TypeError, ValueError):
                continue
    return punkte
