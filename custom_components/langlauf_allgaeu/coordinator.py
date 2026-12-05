"""Zentrale Datenhaltung und Abrufe für Langlauf Allgäu."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import quote

import aiohttp

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import bewertung, geo
from .const import (
    BBOX,
    DOMAIN,
    GEO_ABFRAGE,
    GEOMETRIE_MAX_ALTER_TAGE,
    LA_BASE,
    LA_GEBIET,
    LA_PAUSE_S,
    LA_REGIONEN,
    NOMINATIM_URL,
    NOMINATIM_VIEWBOX,
    OVERPASS_RUNDEN,
    OVERPASS_URLS,
    OVERPASS_WARTEN_S,
    STATUS_TEXT,
    USER_AGENT,
)
from .quellen import loipen_allgaeu as la

_LOGGER = logging.getLogger(__name__)

QUELLE_LA = "loipen_allgaeu"
QUELLEN_INFO = {
    QUELLE_LA: {"name": "loipen-allgaeu.de", "url": LA_BASE},
}


def _leer() -> dict[str, Any]:
    return {"gebiete": {}, "loipen": {}, "meldungen": {}, "favoriten": [], "quellen": {}}


class LanglaufCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Hält Stammdaten, Meldungen, Geometrie und Verlauf."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=None, config_entry=entry)
        self._store = Store(hass, 1, f"{DOMAIN}.daten")
        self._geo_store = Store(hass, 1, f"{DOMAIN}.geometrie")
        self._verlauf_store = Store(hass, 1, f"{DOMAIN}.verlauf")
        self.daten: dict[str, Any] = _leer()
        self.geometrie: dict[str, Any] = {"abgerufen_am": None, "wege": []}
        self.verlauf: dict[str, Any] = {"tage": {}}
        self._lock = asyncio.Lock()
        self._geo_lock = asyncio.Lock()
        self.laeuft = False

    # ------------------------------------------------------------------ Laden
    async def async_laden(self) -> None:
        self.daten = (await self._store.async_load()) or _leer()
        for key, wert in _leer().items():
            self.daten.setdefault(key, wert)
        self.geometrie = (await self._geo_store.async_load()) or self.geometrie
        self.verlauf = (await self._verlauf_store.async_load()) or self.verlauf
        self.async_set_updated_data(self.daten)

    def _jetzt_lokal(self) -> datetime:
        return dt_util.now().replace(tzinfo=None)

    @property
    def _session(self) -> aiohttp.ClientSession:
        return async_get_clientsession(self.hass)

    async def _hole(self, url: str, **kwargs) -> bytes:
        async with self._session.get(
            url,
            headers={"User-Agent": USER_AGENT},
            timeout=aiohttp.ClientTimeout(total=40),
            **kwargs,
        ) as antwort:
            antwort.raise_for_status()
            return await antwort.read()

    # Wird von DataUpdateCoordinator.async_refresh() aufgerufen
    async def _async_update_data(self) -> dict[str, Any]:
        await self.async_status_aktualisieren()
        return self.daten

    # ------------------------------------------------------- Status (Quelle 1)
    async def async_status_aktualisieren(self) -> None:
        """Alle Gebiete von loipen-allgaeu.de abrufen.

        Fällt die Quelle oder ein Gebiet aus, bleiben die letzten Daten erhalten.
        """
        if self._lock.locked():
            _LOGGER.debug("Aktualisierung läuft bereits")
            return
        async with self._lock:
            self.laeuft = True
            self.async_update_listeners()
            quelle = self.daten["quellen"].setdefault(QUELLE_LA, {})
            quelle["letzter_versuch"] = dt_util.utcnow().isoformat()
            fehler: list[str] = []
            try:
                namen = la.parse_regionen(la.dekodiere(await self._hole(LA_REGIONEN)))
                if not namen:
                    raise ValueError("Keine Gebiete auf regionen.php gefunden")
                for name in namen:
                    try:
                        await self._gebiet_abrufen(name)
                    except Exception as err:  # noqa: BLE001 – ein Gebiet darf nicht alles stoppen
                        _LOGGER.warning("Gebiet %s: %s", name, err)
                        fehler.append(name)
                    await asyncio.sleep(LA_PAUSE_S)
                quelle["letzter_erfolg"] = dt_util.utcnow().isoformat()
                quelle["fehler"] = (
                    f"{len(fehler)} Gebiet(e) nicht abrufbar: {', '.join(fehler)}" if fehler else None
                )
                quelle["anzahl_gebiete"] = len(namen)
            except Exception as err:  # noqa: BLE001
                _LOGGER.error("loipen-allgaeu.de nicht abrufbar: %s", err)
                quelle["fehler"] = str(err)
            finally:
                self.laeuft = False

            neu_verortet = await self._geocode_fehlende()
            self._entfernungen_berechnen()
            if neu_verortet and self.geometrie.get("wege"):
                self.zuordnung_aktualisieren()
                await self._geo_store.async_save(self.geometrie)
            self._verlauf_schreiben()
            await self._store.async_save(self.daten)
            await self._verlauf_store.async_save(self.verlauf)
            self.async_set_updated_data(self.daten)

    async def _gebiet_abrufen(self, name: str) -> None:
        url = LA_GEBIET.format(name=quote(name))
        ergebnis = la.parse_gebiet(la.dekodiere(await self._hole(url)), name)
        key = la.slug(name)
        alt = self.daten["gebiete"].get(key, {})
        stamm = ergebnis["stamm"]
        stamm["url"] = url
        stamm["nachbarn"] = [la.slug(n) for n in stamm.get("nachbarn", [])]
        # Geokoordinaten und manuelle Ergänzungen bleiben erhalten
        for feld in ("lat", "lon", "geo_quelle", "entfernung_km"):
            if feld in alt:
                stamm[feld] = alt[feld]
        stamm["stamm_abgerufen_am"] = dt_util.utcnow().isoformat()
        self.daten["gebiete"][key] = stamm
        self.daten["loipen"][key] = ergebnis["loipen"]
        meldung = ergebnis["meldung"]
        meldung["abgerufen_am"] = dt_util.utcnow().isoformat()
        meldung["loipen"] = [
            {
                "name": l["name"],
                "klassisch_gespurt": l["klassisch_gespurt"],
                "skating_gespurt": l["skating_gespurt"],
            }
            for l in ergebnis["loipen"]
        ]
        self.daten["meldungen"].setdefault(key, {})[QUELLE_LA] = meldung

    # ------------------------------------------------------------ Geocoding
    async def _geocode_fehlende(self) -> int:
        """Gebiete ohne Koordinaten einmalig über Nominatim verorten (1 Abfrage/s)."""
        neu = 0
        for key, gebiet in self.daten["gebiete"].items():
            if gebiet.get("lat") is not None or gebiet.get("geo_versuche", 0) >= 3:
                continue
            abfrage = GEO_ABFRAGE.get(gebiet["quell_name"], gebiet["quell_name"])
            try:
                roh = await self._hole(
                    NOMINATIM_URL,
                    params={
                        "q": abfrage,
                        "format": "jsonv2",
                        "limit": "1",
                        "countrycodes": "de,at",
                        "viewbox": NOMINATIM_VIEWBOX,
                        "bounded": "1",
                    },
                )
                treffer = json.loads(roh)
                if treffer:
                    gebiet["lat"] = round(float(treffer[0]["lat"]), 5)
                    gebiet["lon"] = round(float(treffer[0]["lon"]), 5)
                    gebiet["geo_quelle"] = f"Nominatim/OSM: „{abfrage}“ (Ortsmitte, ungefähr)"
                    neu += 1
                else:
                    gebiet["geo_versuche"] = gebiet.get("geo_versuche", 0) + 1
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Geocoding %s fehlgeschlagen: %s", key, err)
                gebiet["geo_versuche"] = gebiet.get("geo_versuche", 0) + 1
            await asyncio.sleep(1.1)
        return neu

    def _entfernungen_berechnen(self) -> None:
        heim_lat, heim_lon = self.hass.config.latitude, self.hass.config.longitude
        for gebiet in self.daten["gebiete"].values():
            if gebiet.get("lat") is not None:
                gebiet["entfernung_km"] = round(
                    geo.entfernung_km(heim_lat, heim_lon, gebiet["lat"], gebiet["lon"]), 1
                )

    # ------------------------------------------------------------- Geometrie
    def geometrie_faellig(self) -> bool:
        stand = self.geometrie.get("abgerufen_am")
        if not stand or not self.geometrie.get("wege"):
            return True
        return dt_util.utcnow() - dt_util.parse_datetime(stand) > timedelta(
            days=GEOMETRIE_MAX_ALTER_TAGE
        )

    async def async_geometrie_aktualisieren(self) -> None:
        """Loipenverläufe aus OpenStreetMap (Overpass) laden. Selten nötig."""
        if self._geo_lock.locked():
            return
        async with self._geo_lock:
            abfrage = geo.overpass_abfrage(BBOX)
            letzter_fehler = None
            osm = self.daten["quellen"].setdefault("osm", {})
            osm["letzter_versuch"] = dt_util.utcnow().isoformat()
            for runde in range(OVERPASS_RUNDEN):
                if runde:
                    await asyncio.sleep(OVERPASS_WARTEN_S[min(runde - 1, len(OVERPASS_WARTEN_S) - 1)])
                for url in OVERPASS_URLS:
                    try:
                        async with self._session.post(
                            url,
                            data={"data": abfrage},
                            headers={"User-Agent": USER_AGENT},
                            timeout=aiohttp.ClientTimeout(total=300),
                        ) as antwort:
                            antwort.raise_for_status()
                            text = await antwort.text()
                        if not text.lstrip().startswith("{"):
                            raise ValueError("Server ausgelastet oder Fehlerseite")
                        daten = json.loads(text)
                        wege = await self.hass.async_add_executor_job(geo.wege_aus_overpass, daten)
                        if not wege:
                            raise ValueError("Overpass lieferte keine Loipen")
                        self.geometrie = {
                            "abgerufen_am": dt_util.utcnow().isoformat(),
                            "quelle": url,
                            "wege": wege,
                        }
                        self.zuordnung_aktualisieren()
                        await self._geo_store.async_save(self.geometrie)
                        osm.update(
                            {
                                "letzter_erfolg": self.geometrie["abgerufen_am"],
                                "anzahl_wege": len(wege),
                                "fehler": None,
                            }
                        )
                        await self._store.async_save(self.daten)
                        self.async_set_updated_data(self.daten)
                        _LOGGER.info("OSM: %s Loipenabschnitte geladen (%s)", len(wege), url)
                        return
                    except Exception as err:  # noqa: BLE001
                        letzter_fehler = err
                        _LOGGER.info("Overpass %s nicht verfügbar: %s", url, err)
            osm["fehler"] = f"OSM-Server nicht erreichbar, neuer Versuch beim nächsten Abruf ({letzter_fehler})"
            await self._store.async_save(self.daten)

    def zuordnung_aktualisieren(self) -> None:
        geo.ordne_wege_zu(self.geometrie.get("wege", []), self.daten["gebiete"])

    # ------------------------------------------------------------- Favoriten
    async def async_favorit_setzen(self, key: str, favorit: bool) -> None:
        favs: list[str] = self.daten["favoriten"]
        if favorit and key not in favs:
            favs.append(key)
        elif not favorit and key in favs:
            favs.remove(key)
        await self._store.async_save(self.daten)
        self.async_set_updated_data(self.daten)

    # --------------------------------------------------------------- Verlauf
    def _verlauf_schreiben(self) -> None:
        heute = self._jetzt_lokal().date().isoformat()
        tag: dict[str, list] = {}
        for key, meldungen in self.daten["meldungen"].items():
            m = meldungen.get(QUELLE_LA)
            if not m:
                continue
            tag[key] = [
                m.get("km_skating_gespurt"),
                m.get("km_klassisch_gespurt"),
                m.get("schneehoehe_cm"),
                m.get("gemeldet_am"),
            ]
        if tag:
            self.verlauf.setdefault("tage", {})[heute] = tag

    # ------------------------------------------------------------ Auswertung
    def gebiet_status(self, key: str) -> dict[str, Any]:
        m = self.daten["meldungen"].get(key, {}).get(QUELLE_LA)
        st = bewertung.status(m, self._jetzt_lokal())
        st["status_text"] = STATUS_TEXT[st["status"]]
        st["meldung"] = m
        st["quelle"] = QUELLE_LA if m else None
        return st

    def api_daten(self) -> dict[str, Any]:
        """Alle Daten für die Kartenansicht (ohne Geometrie)."""
        gebiete = {}
        for key, g in self.daten["gebiete"].items():
            st = self.gebiet_status(key)
            m = st["meldung"] or {}
            gebiete[key] = {
                **{k: v for k, v in g.items() if k != "geo_versuche"},
                "status": st["status"],
                "status_text": st["status_text"],
                "frische": st["frische"],
                "alter_h": round(st["alter_h"], 1) if st["alter_h"] is not None else None,
                "meldung": {k: v for k, v in m.items()},
                "quelle": QUELLEN_INFO.get(st["quelle"]) if st["quelle"] else None,
                "loipen": self.daten["loipen"].get(key, []),
                "favorit": key in self.daten["favoriten"],
                "skating_km_gesamt": round(
                    sum((l.get("skating_km") or 0) for l in self.daten["loipen"].get(key, [])), 2
                ),
                "klassisch_km_gesamt": round(
                    sum((l.get("klassisch_km") or 0) for l in self.daten["loipen"].get(key, [])), 2
                ),
            }
        return {
            "stand": dt_util.utcnow().isoformat(),
            "laeuft": self.laeuft,
            "heim": {"lat": self.hass.config.latitude, "lon": self.hass.config.longitude},
            "gebiete": gebiete,
            "quellen": self.daten["quellen"],
            "geometrie_stand": self.geometrie.get("abgerufen_am"),
        }
