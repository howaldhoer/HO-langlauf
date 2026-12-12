"""Zentrale Datenhaltung und Abrufe für Langlauf Allgäu."""

from __future__ import annotations

import asyncio
import json
import re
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
from pathlib import Path

from . import bewertung, empfehlung, geo, hoehe as hh, praktisch as pk, sonne as so, spur as sp, tagebuch as tb, zusammenfuehrung as zf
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
from .quellen import allgaeu_de as ad
from .quellen import allgaeu_touren as at
from .quellen import outdooractive_text as oat
from .quellen import intervals as iv
from .quellen import fahrzeit as fz
from .quellen import intermaps as im
from .quellen import oberstdorf as obd
from .quellen import wetter as wt
from . import wachs as wx
from .quellen import loipen_allgaeu as la
from .quellen import loipenportal as lp

_LOGGER = logging.getLogger(__name__)

QUELLE_LA = "loipen_allgaeu"
GENAUIGKEIT_TEXT = {
    "recherchiert": "Startpunkt recherchiert",
    "startpunkt": "Startpunkt aus Loipenbeschreibung verortet (OSM/Nominatim)",
    "ortsteil": "Ortsteil aus der Startpunkt-Angabe verortet (ungefähr)",
    "strecke": "Streckenende aus OpenStreetMap (Namensabgleich)",
    "ortsmitte": "Startpunkt unbekannt – Ortsmitte (ungefähr)",
}
STARTPUNKT_VERSION = 3
STARTPUNKT_NAH_KM = 6     # bis hier immer plausibel
STARTPUNKT_MAX_KM = 15    # bis hier nur, wenn der Treffer in derselben Gemeinde liegt


def _treffer_plausibel(d_km: float, anzeige: str | None, geo_name: str, gebiet_name: str) -> bool:
    if d_km <= STARTPUNKT_NAH_KM:
        return True
    if d_km > STARTPUNKT_MAX_KM:
        return False
    text = geo.normiere(anzeige)
    for name in (geo_name, gebiet_name):
        wort = geo.normiere(name.split(",")[0]).split(" ")[0] if name else ""
        if len(wort) >= 4 and wort in text:
            return True
    return False

QUELLEN_INFO = {
    QUELLE_LA: {"name": "loipen-allgaeu.de", "url": LA_BASE},
}


def _leer() -> dict[str, Any]:
    return {
        "gebiete": {}, "loipen": {}, "meldungen": {}, "favoriten": [], "quellen": {},
        "startpunkte": {},
    }


class _Gebremst(Exception):
    """Anbieter antwortet mit 429 (zu viele Anfragen)."""


class LanglaufCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Hält Stammdaten, Meldungen, Geometrie und Verlauf."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=None, config_entry=entry)
        self._store = Store(hass, 1, f"{DOMAIN}.daten")
        self._geo_store = Store(hass, 1, f"{DOMAIN}.geometrie")
        self._verlauf_store = Store(hass, 1, f"{DOMAIN}.verlauf")
        self._hoehen_store = Store(hass, 1, f"{DOMAIN}.hoehen")
        self.hoehen: dict[str, Any] = {"linien": {}}
        self._sonne_store = Store(hass, 1, f"{DOMAIN}.sonne")
        self.sonne: dict[str, Any] = {"loipen": {}}
        self._spuren_store = Store(hass, 1, f"{DOMAIN}.spuren")
        self.spuren: dict[str, Any] = {"loipen": {}}
        self._tagebuch_store = Store(hass, 1, f"{DOMAIN}.tagebuch")
        self.tagebuch: dict[str, Any] = {"eintraege": []}
        self.daten: dict[str, Any] = _leer()
        self.geometrie: dict[str, Any] = {"abgerufen_am": None, "wege": []}
        self.verlauf: dict[str, Any] = {"tage": {}}
        self._lock = asyncio.Lock()
        self._geo_lock = asyncio.Lock()
        self._sp_lock = asyncio.Lock()
        self.laeuft = False
        self.korrekturen: dict[str, dict] = {}
        self.eigene_loipen: dict[str, dict] = {}
        self.zuordnung_korrekturen: dict[str, str] = {}
        self.auswertung: dict[str, dict] = {}
        self.verortung: dict[str, dict] = {}

    # ------------------------------------------------------------------ Laden
    async def async_laden(self) -> None:
        self.daten = (await self._store.async_load()) or _leer()
        for key, wert in _leer().items():
            self.daten.setdefault(key, wert)
        self.geometrie = (await self._geo_store.async_load()) or self.geometrie
        self.verlauf = (await self._verlauf_store.async_load()) or self.verlauf
        self.hoehen = (await self._hoehen_store.async_load()) or self.hoehen
        self.sonne = (await self._sonne_store.async_load()) or self.sonne
        self.spuren = (await self._spuren_store.async_load()) or self.spuren
        self.tagebuch = (await self._tagebuch_store.async_load()) or self.tagebuch
        for lid, e in list(self.spuren.get("loipen", {}).items()):
            if "c" in e:  # altes Format: eine Spur -> Versionsliste
                self.spuren["loipen"][lid] = {"versionen": [e]}
        self.korrekturen = await self.hass.async_add_executor_job(self._korrekturen_lesen)
        self.eigene_loipen, self.zuordnung_korrekturen, self.webcams, self.oa_zuordnung, self.praktisch = await self.hass.async_add_executor_job(
            self._eigene_lesen
        )
        await self._verorten()
        self._melden()

    @staticmethod
    def _korrekturen_lesen() -> dict[str, dict]:
        datei = Path(__file__).parent / "daten" / "startpunkte.json"
        try:
            roh = json.loads(datei.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            _LOGGER.warning("startpunkte.json nicht lesbar: %s", err)
            return {}
        return {k: v for k, v in roh.items() if not k.startswith("_")}

    def _melden(self) -> None:
        """Alles neu auswerten und Entitäten/Listener informieren."""
        try:
            self._auswerten()
        except Exception:  # noqa: BLE001 – Anzeige darf nicht an einer Auswertung scheitern
            _LOGGER.exception("Auswertung fehlgeschlagen")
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

            await self._quelle_loipenportal()
            await self._quelle_allgaeu_de()
            await self._quelle_intermaps()
            await self._quelle_oberstdorf()

            neu_verortet = await self._geocode_fehlende()
            self._entfernungen_berechnen()
            if neu_verortet and self.geometrie.get("wege"):
                self.zuordnung_aktualisieren()
                await self._geo_store.async_save(self.geometrie)
            self._verlauf_schreiben()
            await self._store.async_save(self.daten)
            await self._verlauf_store.async_save(self.verlauf)
            self._melden()

        self.hass.async_create_background_task(self.async_allgaeu_strecken(), f"{DOMAIN}_allgaeu_gpx")
        await self.async_startpunkte()

    async def async_startpunkte(self) -> None:
        """Einmalig je Loipe: Startpunkt verorten (danach nur bei geänderter Beschreibung)."""
        if self._sp_lock.locked():
            return
        async with self._sp_lock:
            if await self._geocode_fehlende():
                self._entfernungen_berechnen()
                self.zuordnung_aktualisieren()
                await self._store.async_save(self.daten)
            if await self._startpunkte_ermitteln():
                await self._store.async_save(self.daten)
            await self._verorten()
        # erst nach Freigabe der Sperre melden, damit "läuft" korrekt auf aus springt
        self._melden()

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
            abfrage = GEO_ABFRAGE.get(gebiet["quell_name"], gebiet["quell_name"])
            bisher = gebiet.get("geo_abfrage")
            if bisher is None and gebiet.get("geo_quelle"):
                # ältere Einträge: Suchbegriff steht in der Quellenangabe „…“
                m = re.search(r"„(.+?)“", gebiet["geo_quelle"])
                bisher = m.group(1) if m else None
            if gebiet.get("lat") is not None and bisher is not None and bisher != abfrage:
                # Suchbegriff wurde verbessert -> neu verorten
                for feld in ("lat", "lon", "geo_quelle", "entfernung_km", "geo_versuche"):
                    gebiet.pop(feld, None)
                # Startpunkte dieses Gebiets wurden um den falschen Ort gesucht
                for lid in [k for k in self.daten["startpunkte"] if k.startswith(f"{key}__")]:
                    del self.daten["startpunkte"][lid]
            if gebiet.get("lat") is not None or gebiet.get("geo_versuche", 0) >= 3:
                continue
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
                    gebiet["geo_abfrage"] = abfrage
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
                            # andere Quellen (Loipenportal, allgaeu.de) behalten
                            **{k: v for k, v in self.geometrie.items() if k not in ("wege", "abgerufen_am", "quelle")},
                            "abgerufen_am": dt_util.utcnow().isoformat(),
                            "quelle": url,
                            "wege": wege,
                        }
                        self.zuordnung_aktualisieren()
                        await self._verorten()
                        await self._geo_store.async_save(self.geometrie)
                        osm.update(
                            {
                                "letzter_erfolg": self.geometrie["abgerufen_am"],
                                "anzahl_wege": len(wege),
                                "fehler": None,
                            }
                        )
                        await self._store.async_save(self.daten)
                        self._melden()
                        _LOGGER.info("OSM: %s Loipenabschnitte geladen (%s)", len(wege), url)
                        return
                    except Exception as err:  # noqa: BLE001
                        letzter_fehler = err
                        _LOGGER.info("Overpass %s nicht verfügbar: %s", url, err)
            osm["fehler"] = f"OSM-Server nicht erreichbar, neuer Versuch beim nächsten Abruf ({letzter_fehler})"
            await self._store.async_save(self.daten)

    def zuordnung_aktualisieren(self) -> None:
        geo.ordne_wege_zu(self.geometrie.get("wege", []), self.daten["gebiete"])

    # ------------------------------------------------------- Loipen-Startpunkte
    @staticmethod
    def loipen_id(gebiet: str, loipe: dict) -> str:
        return f"{gebiet}__{la.slug(loipe['name'])}"

    async def _nominatim(self, abfrage: str, lat: float, lon: float) -> dict | None:
        roh = await self._hole(
            NOMINATIM_URL,
            params={
                "q": abfrage,
                "format": "jsonv2",
                "limit": "1",
                "addressdetails": "1",
                "countrycodes": "de,at",
                "viewbox": f"{lon - 0.15},{lat + 0.1},{lon + 0.15},{lat - 0.1}",
                "bounded": "1",
            },
        )
        treffer = json.loads(roh)
        return treffer[0] if treffer else None

    @staticmethod
    def _gemeinde_kurz(name: str | None) -> str | None:
        if not name:
            return None
        for zusatz in (" (Allgäu)", " im Allgäu", " (VGem)"):
            name = name.replace(zusatz, "")
        return name.strip() or None

    @classmethod
    def _ort_aus_adresse(cls, adresse: dict) -> str | None:
        """Gemeinde (nicht Weiler/Stadtteil) aus einer Nominatim-Adresse."""
        for feld in ("city", "town", "municipality", "village"):
            if adresse.get(feld):
                return cls._gemeinde_kurz(adresse[feld].split(" (")[0])
        return None

    @classmethod
    def _ort_aus_anzeige(cls, anzeige: str | None) -> str | None:
        """Gemeinde aus einem Nominatim-display_name ('…, Leupolz, Kempten (Allgäu), Bayern, …')."""
        if not anzeige:
            return None
        teile = [t.strip() for t in anzeige.split(",")]
        for i, teil in enumerate(teile):
            if teil.startswith(("Landkreis", "Bezirk", "VVG", "Verwaltungsgemeinschaft")) or teil in (
                "Bayern", "Baden-Württemberg", "Tirol", "Vorarlberg"
            ):
                j = i - 1
                while j >= 0 and ("(VGem)" in teile[j] or teile[j].isdigit() or teile[j].startswith("VVG")):
                    j -= 1
                return cls._gemeinde_kurz(teile[j]) if j >= 0 else None
        return None

    async def _startpunkte_ermitteln(self) -> int:
        """Startpunkt-Texte der Loipen über Nominatim verorten (höchstens 1 Abfrage/s).

        Stufen: genauer Ort der Angabe (z. B. Parkplatz) -> Ortsteil aus der Angabe.
        Bereits gefundene Treffer bleiben, solange Angabe und Gebietsort gleich sind.
        """
        neu = 0
        cache: dict[tuple, dict | None] = {}

        async def suche(abfrage: str, gebiet: dict, geo_name: str) -> dict | None:
            schluessel = (abfrage, gebiet["lat"], gebiet["lon"])
            if schluessel not in cache:
                try:
                    cache[schluessel] = await self._nominatim(abfrage, gebiet["lat"], gebiet["lon"])
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Nominatim %s: %s", abfrage, err)
                    cache[schluessel] = None
                await asyncio.sleep(1.1)
            treffer = cache[schluessel]
            if not treffer:
                return None
            lat, lon = float(treffer["lat"]), float(treffer["lon"])
            d = geo.entfernung_km(lat, lon, gebiet["lat"], gebiet["lon"])
            if not _treffer_plausibel(d, treffer.get("display_name"), geo_name, gebiet["name"]):
                return None
            return treffer

        for nr, (gkey, gebiet) in enumerate(list(self.daten["gebiete"].items())):
            if nr and nr % 8 == 0 and neu:
                # Zwischenstand sichern und anzeigen (erster Lauf dauert länger)
                await self._store.async_save(self.daten)
                await self._verorten()
                self._melden()
            if gebiet.get("lat") is None:
                continue
            geo_name = GEO_ABFRAGE.get(gebiet["quell_name"], gebiet["quell_name"])
            for loipe in self.daten["loipen"].get(gkey, []):
                lid = self.loipen_id(gkey, loipe)
                alt = self.daten["startpunkte"].get(lid)
                gleich = (
                    alt
                    and alt.get("text") == loipe.get("startpunkt")
                    and alt.get("gebiet_geo", geo_name) == geo_name
                )
                zu_weit = (
                    alt is not None
                    and alt.get("lat") is not None
                    and not _treffer_plausibel(
                        geo.entfernung_km(alt["lat"], alt["lon"], gebiet["lat"], gebiet["lon"]),
                        alt.get("treffer"), geo_name, gebiet["name"],
                    )
                )
                if gleich and not zu_weit and (alt.get("v") == STARTPUNKT_VERSION or alt.get("lat") is not None):
                    continue
                eintrag = {
                    "text": loipe.get("startpunkt"),
                    "v": STARTPUNKT_VERSION,
                    "gebiet_geo": geo_name,
                    "lat": None,
                    "lon": None,
                }
                begriffe = la.startpunkt_suchbegriffe(loipe.get("startpunkt"))
                stufen = [(b, "startpunkt") for b in begriffe]
                stufen += [
                    (o, "ortsteil") for b in begriffe if (o := la.ortsteil_begriff(b)) is not None
                ]
                for begriff, genau in stufen:
                    treffer = None
                    for abfrage in (f"{begriff}, {geo_name}", begriff):
                        treffer = await suche(abfrage, gebiet, geo_name)
                        if treffer:
                            break
                    if not treffer:
                        continue
                    eintrag.update(
                        {
                            "lat": round(float(treffer["lat"]), 5),
                            "lon": round(float(treffer["lon"]), 5),
                            "genau": genau,
                            "ort": self._ort_aus_adresse(treffer.get("address", {})),
                            "suchbegriff": abfrage,
                            "treffer": treffer.get("display_name", "")[:120],
                        }
                    )
                    break
                self.daten["startpunkte"][lid] = eintrag
                neu += 1
        if neu:
            _LOGGER.info("%s Loipen-Startpunkte verortet", neu)
        return neu

    async def _verorten(self) -> None:
        """Endgültigen Startpunkt, Ort und Anzeigenamen jeder Loipe bestimmen."""
        bezug = []
        for gkey, gebiet in self.daten["gebiete"].items():
            for loipe in self.daten["loipen"].get(gkey, []):
                lid = self.loipen_id(gkey, loipe)
                sp = self.daten["startpunkte"].get(lid) or {}
                lat = sp.get("lat") if sp.get("lat") is not None else gebiet.get("lat")
                lon = sp.get("lon") if sp.get("lon") is not None else gebiet.get("lon")
                bezug.append({"id": lid, "name": la.loipen_name(loipe["name"]), "lat": lat, "lon": lon})
        wege = self.geometrie.get("wege", [])
        zuordnung = await self.hass.async_add_executor_job(geo.loipen_abgleichen, bezug, wege)
        antworten = self.daten.setdefault("verlauf_antworten", {})
        self.bestaetigt = geo.bestaetigte_anwenden(
            wege, zuordnung, {lid: a["ja"] for lid, a in antworten.items() if a.get("ja")}
        )
        # zweite Stufe (streng): freie Loipenstücke direkt am genauen Startpunkt
        lage_bezug = []
        for gkey, gebiet in self.daten["gebiete"].items():
            for loipe in self.daten["loipen"].get(gkey, []):
                lid = self.loipen_id(gkey, loipe)
                k = self.korrekturen.get(lid, {})
                sp = self.daten["startpunkte"].get(lid) or {}
                quelle = k if k.get("lat") is not None else sp
                lage_bezug.append({
                    "id": lid, "gebiet": gkey, "lat": quelle.get("lat"), "lon": quelle.get("lon"),
                    "genau": "recherchiert" if quelle is k else sp.get("genau", "startpunkt") if sp.get("lat") is not None else None,
                    "km": max(loipe.get("skating_km") or 0, loipe.get("klassisch_km") or 0) or None,
                    "hat_verlauf": lid in zuordnung,
                })
        lage = await self.hass.async_add_executor_job(geo.lage_zuordnen, lage_bezug, wege)
        for lid, idx in lage.items():
            zuordnung[lid] = idx
        self.lage_zugeordnet = set(lage)
        for eintrag in lage_bezug:
            eintrag["hat_verlauf"] = eintrag["id"] in zuordnung
            if eintrag.get("lat") is None:  # ohne Startpunkt: Ortsmitte als Bezug
                g = self.daten["gebiete"].get(eintrag["gebiet"], {})
                eintrag["lat"], eintrag["lon"] = g.get("lat"), g.get("lon")
        self.vorschlaege = await self.hass.async_add_executor_job(
            geo.vorschlaege, lage_bezug, wege, {lid: a.get("nein", []) for lid, a in antworten.items()}
        )
        vok = geo.umlaut_vokabular(
            [w.get("n") for w in wege]
            + [sp.get("treffer") for sp in self.daten["startpunkte"].values()]
            + list(GEO_ABFRAGE.values())
            + [g["name"] for g in self.daten["gebiete"].values()]
        )

        verortung: dict[str, dict] = {}
        for gkey, gebiet in self.daten["gebiete"].items():
            for loipe in self.daten["loipen"].get(gkey, []):
                lid = self.loipen_id(gkey, loipe)
                k = self.korrekturen.get(lid, {})
                sp = self.daten["startpunkte"].get(lid) or {}
                name = k.get("name") or geo.schoener_name(la.loipen_name(loipe["name"]), vok)
                ort = (
                    k.get("ort")
                    or self._ort_aus_anzeige(sp.get("treffer"))
                    or sp.get("ort")
                    or gebiet["name"]
                )
                if k.get("lat") is not None:
                    lat, lon, genau = k["lat"], k["lon"], k.get("genau", "recherchiert")
                elif sp.get("lat") is not None:
                    lat, lon, genau = sp["lat"], sp["lon"], sp.get("genau", "startpunkt")
                elif lid in zuordnung and gebiet.get("lat") is not None:
                    p = geo.naechster_endpunkt(wege, zuordnung[lid], gebiet["lat"], gebiet["lon"])
                    lat, lon, genau = p[0], p[1], "strecke"
                else:
                    lat, lon, genau = gebiet.get("lat"), gebiet.get("lon"), "ortsmitte"
                titel = name if geo.normiere(ort) in geo.normiere(name) else f"{ort} · {name}"
                verortung[lid] = {
                    "lat": lat,
                    "lon": lon,
                    "genau": genau,
                    "ort": ort,
                    "name": name,
                    "titel": titel,
                    "wege": len(zuordnung.get(lid, [])),
                    "lage": lid in self.lage_zugeordnet,
                    "bestaetigt": lid in self.bestaetigt,
                    "vorschlag": self.vorschlaege.get(lid),
                    "quelle": k.get("quelle") or sp.get("treffer"),
                }
        self.verortung = verortung
        await self._geo_store.async_save(self.geometrie)

    @property
    def startpunktsuche_laeuft(self) -> bool:
        return self._sp_lock.locked()

    def genauigkeit_zaehlen(self) -> dict[str, int]:
        zaehler: dict[str, int] = {}
        quelle = (self.auswertung.get("loipen") or {}).values() or self.verortung.values()
        for v in quelle:
            zaehler[v["genau"]] = zaehler.get(v["genau"], 0) + 1
        return zaehler

    # ------------------------------------------------------------- Favoriten
    async def async_verlauf_antwort(self, lid: str, antwort: bool, wege: list) -> None:
        """Antwort auf „Ist das die Loipe?“ dauerhaft speichern und sofort anwenden."""
        a = self.daten.setdefault("verlauf_antworten", {}).setdefault(lid, {"ja": [], "nein": []})
        ids = [str(x) for x in wege]
        if antwort:
            a["ja"] = sorted(set(a.get("ja", [])) | set(ids))
            a["nein"] = [x for x in a.get("nein", []) if x not in ids]
        else:
            a["nein"] = sorted(set(a.get("nein", [])) | set(ids))
        a["am"] = dt_util.utcnow().isoformat()
        await self._verorten()
        await self._store.async_save(self.daten)
        self._melden()

    async def async_favorit_setzen(self, key: str, favorit: bool) -> None:
        favs: list[str] = self.daten["favoriten"]
        if favorit and key not in favs:
            favs.append(key)
        elif not favorit and key in favs:
            favs.remove(key)
        await self._store.async_save(self.daten)
        self._melden()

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
        for key, a in (self.auswertung.get("gebiete") or {}).items():
            if key in tag:
                tag[key] = tag[key] + [a.get("skating_km_gespurt"), a.get("klassisch_km_gespurt"), a.get("status")]
        if tag:
            self.verlauf.setdefault("tage", {})[heute] = tag

    # ------------------------------------------------------- weitere Quellen
    async def _quelle_loipenportal(self) -> None:
        q = self.daten["quellen"].setdefault("loipenportal", {})
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        try:
            seite = (await self._hole(lp.SEITE)).decode("utf-8", errors="replace")
            loipen = lp.parse_seite(seite)
            if not loipen:
                raise ValueError("keine Loipen gefunden")
            self.daten.setdefault("quell_daten", {})["loipenportal"] = {
                "abgerufen_am": dt_util.utcnow().isoformat(),
                "loipen": loipen,
            }
            q.update({"letzter_erfolg": dt_util.utcnow().isoformat(), "fehler": None, "anzahl": len(loipen)})
            # offizielle Streckenverläufe: selten nötig (alle 30 Tage)
            stand = self.geometrie.get("portal_stand")
            if not stand or (dt_util.utcnow() - dt_util.parse_datetime(stand)).days >= 30:
                js = (await self._hole(lp.GEOMETRIE)).decode("utf-8", errors="replace")
                self.geometrie["portal"] = await self.hass.async_add_executor_job(lp.parse_geometrie, js)
                self.geometrie["portal_stand"] = dt_util.utcnow().isoformat()
                await self._geo_store.async_save(self.geometrie)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Loipenportal nicht abrufbar: %s", err)
            q["fehler"] = str(err)

    def _utc_lokal(self, iso: str | None) -> str | None:
        """UTC-Zeitstempel (ISO, ggf. mit 'Z') -> naive Ortszeit (ISO) wie die übrigen Meldungen."""
        if not iso:
            return None
        zeit = None
        if "|" in iso:
            iso, zeit = iso.split("|", 1)
        try:
            dt = dt_util.parse_datetime(iso.replace("Z", "+00:00"))
        except ValueError:
            return None
        if dt is None:
            return None
        lokal = dt_util.as_local(dt).replace(tzinfo=None)
        if zeit:
            try:
                h, m, *_ = (int(x) for x in zeit.split(":"))
                lokal = lokal.replace(hour=h, minute=m, second=0)
            except ValueError:
                pass
        return lokal.isoformat()

    async def _quelle_allgaeu_de(self) -> None:
        """Loipenbericht allgaeu.de: Schlüssel frisch aus der Seite, dann dieselbe Anfrage wie das Widget."""
        q = self.daten["quellen"].setdefault("allgaeu_de", {})
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        schluessel = None
        try:
            seite = (await self._hole(ad.SEITE)).decode("utf-8", errors="replace")
            konfig = ad.parse_konfig(seite)
            if not konfig:
                raise ValueError("Widget-Konfiguration auf der Seite nicht gefunden (Seite umgebaut?)")
            api, schluessel = konfig
            roh: list[dict] = []
            skip, gesamt = 0, None
            while gesamt is None or skip < gesamt:
                async with self._session.get(
                    api + "poi",
                    params=ad.abfrage_parameter(schluessel, skip),
                    headers={**ad.HEADER, "User-Agent": USER_AGENT},
                    timeout=aiohttp.ClientTimeout(total=40),
                ) as antwort:
                    if antwort.status != 200:
                        raise ValueError(f"Schnittstelle antwortet mit HTTP {antwort.status}")
                    teil = await antwort.json(content_type=None)
                daten = teil.get("data", []) if isinstance(teil, dict) else teil
                gesamt = int(teil.get("total", len(daten))) if isinstance(teil, dict) else len(daten)
                roh.extend(daten)
                if not daten:
                    break
                skip += len(daten)
                if skip > 1000:
                    break
                await asyncio.sleep(1)
            loipen = ad.parse_pois(roh)
            if not loipen:
                raise ValueError("keine Loipen in der Antwort")
            for l in loipen:
                l["aktualisiert"] = self._utc_lokal(l.pop("aktualisiert_utc"))
                l["gespurt_am"] = self._utc_lokal(l.pop("gespurt_am_utc"))
            self.daten.setdefault("quell_daten", {})["allgaeu_de"] = {
                "abgerufen_am": dt_util.utcnow().isoformat(),
                "loipen": loipen,
            }
            q.update({"letzter_erfolg": dt_util.utcnow().isoformat(), "fehler": None, "anzahl": len(loipen)})
        except Exception as err:  # noqa: BLE001
            text = ad.ohne_schluessel(f"{type(err).__name__}: {err}", schluessel)
            _LOGGER.warning("allgaeu.de nicht abrufbar: %s", text)
            q["fehler"] = text

    async def _gpx_laden(self, ablage: dict, schluessel: str, url: str, name: str, quelle: str | None) -> bool:
        """Eine GPX-Strecke laden; True, wenn ein Abruf stattfand."""
        alt = ablage.get(schluessel)
        if alt and alt.get("url") == url and alt.get("stand"):
            alter = dt_util.utcnow() - dt_util.parse_datetime(alt["stand"])
            alt_format = not alt.get("c") and "fehler" not in alt  # vor 0.6.3 ohne Diagnose gespeichert
            # erfolgreich: 30 Tage behalten; fehlgeschlagen: nach 1 Tag, gebremst (429): nach 1 Stunde erneut
            if alt.get("c"):
                warten_s = 30 * 86400
            elif "429" in (alt.get("fehler") or ""):
                warten_s = 3600
            else:
                warten_s = 86400
            if not alt_format and alter.total_seconds() < warten_s:
                return False
        fehler = None
        punkte: list = []
        try:
            roh = await self._hole(url, allow_redirects=True)
            punkte = ad.parse_gpx(roh)
            if not punkte:
                kopf = roh[:120].decode("utf-8", errors="replace").replace("\n", " ")
                fehler = f"keine GPX-Punkte (Antwort beginnt mit: {kopf!r})"
        except aiohttp.ClientResponseError as err:
            fehler = f"HTTP {err.status}: {err.message}"[:200]
        except Exception as err:  # noqa: BLE001
            fehler = f"{type(err).__name__}: {err}"[:200]
        if fehler:
            _LOGGER.info("GPX %s (%s): %s", name, quelle, fehler)
        ablage[schluessel] = {
            "url": url,
            "stand": dt_util.utcnow().isoformat(),
            "c": geo.vereinfache(punkte) if len(punkte) > 2 else [],
            "fehler": fehler,
            "quelle": quelle,
        }
        if fehler and fehler.startswith("HTTP 429"):
            raise _Gebremst
        return True

    async def async_allgaeu_strecken(self) -> None:
        """GPX-Strecken laden: allgaeu.de-Schneebericht und allgaeu.de-Touren (Outdooractive)."""
        if getattr(self, "_gpx_laeuft", False):
            return
        self._gpx_laeuft = True
        try:
            neu = 0
            liste = self.daten.get("quell_daten", {}).get("allgaeu_de", {}).get("loipen", [])
            ablage = self.geometrie.setdefault("allgaeu", {})
            schon = set()
            auftraege = []
            for l in liste:
                if l.get("gpx_ladbar"):
                    schon.add(l["gpx"])
                    auftraege.append((ablage, l["id"], l["gpx"], l["name"], l.get("gpx_quelle")))
            touren_ablage = self.geometrie.setdefault("touren", {})
            for t in (self.daten.get("touren") or {}).get("liste", []):
                url = at.GPX.format(oa=t["oa_id"])
                if url in schon or any(f"i={t['oa_id']}" in u for u in schon):
                    continue  # schon über den Schneebericht geladen
                auftraege.append((touren_ablage, t["oa_id"], url, t["name"], "outdooractive"))
            # von Hand zugeordnete Outdooractive-Touren (daten/outdooractive.json)
            for lid, z in (getattr(self, "oa_zuordnung", {}) or {}).items():
                url = at.GPX.format(oa=z["oa"])
                if url not in {a[2] for a in auftraege}:
                    auftraege.append((touren_ablage, str(z["oa"]), url, z.get("name") or lid, "outdooractive"))
            gebremst = set()
            for ablage_, key, url, name, quelle in auftraege:
                host = url.split("/")[2]
                if host in gebremst:
                    continue
                try:
                    if not await self._gpx_laden(ablage_, key, url, name, quelle):
                        continue
                except _Gebremst:
                    gebremst.add(host)  # Anbieter bremst: für diesen Lauf aufhören, in 1 h erneut
                    _LOGGER.info("GPX: %s bremst (429) – neuer Versuch in einer Stunde", host)
                    continue
                neu += 1
                if neu % 10 == 0:
                    await self._geo_store.async_save(self.geometrie)
                # Outdooractive rücksichtsvoll: 5 s Pause, sonst 1 s
                await asyncio.sleep(5 if "outdooractive" in host else 1)
            if gebremst:
                self.hass.loop.call_later(
                    3700, lambda: self.hass.async_create_background_task(self.async_allgaeu_strecken(), f"{DOMAIN}_gpx_nach")
                )
            if neu:
                await self._geo_store.async_save(self.geometrie)
                self._melden()
        finally:
            self._gpx_laeuft = False

    async def async_fahrzeiten(self) -> None:
        """Autofahrzeit ab Zuhause zu jedem Startpunkt (neu nur bei geändertem Start oder nach 180 Tagen)."""
        if not getattr(self, "auswertung", None):
            self._auswerten()
        heim = (self.hass.config.latitude, self.hass.config.longitude)
        ablage = self.daten.setdefault("fahrzeiten", {})
        jetzt = dt_util.utcnow()
        offen = []
        for lid, l in self.auswertung["loipen"].items():
            if l.get("lat") is None:
                continue
            k = f"{l['lat']:.3f},{l['lon']:.3f}|{heim[0]:.3f},{heim[1]:.3f}"
            alt = ablage.get(lid)
            if alt and alt.get("k") == k and (jetzt - dt_util.parse_datetime(alt["stand"])).days < 180:
                continue
            offen.append((lid, k, (l["lat"], l["lon"])))
        if not offen:
            return
        q = self.daten["quellen"].setdefault("fahrzeit", {})
        q["letzter_versuch"] = jetzt.isoformat()
        for i in range(0, len(offen), fz.PAKET):
            paket = offen[i:i + fz.PAKET]
            url, params = fz.anfrage(heim, [z for _, _, z in paket])
            try:
                if i:
                    await asyncio.sleep(3)
                async with self._session.get(url, params=params, headers={"User-Agent": USER_AGENT},
                                             timeout=aiohttp.ClientTimeout(total=60)) as antwort:
                    if antwort.status != 200:
                        raise ValueError(f"HTTP {antwort.status}")
                    werte = fz.auswerten(await antwort.json(content_type=None), len(paket))
                for (lid, k, _), (minuten, km) in zip(paket, werte):
                    ablage[lid] = {"k": k, "stand": jetzt.isoformat(), "min": minuten, "km": km}
                q["fehler"] = None
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Fahrzeiten nicht abrufbar: %s", err)
                q["fehler"] = str(err)[:200]
                break
        q["letzter_erfolg"] = jetzt.isoformat() if not q.get("fehler") else q.get("letzter_erfolg")
        await self._store.async_save(self.daten)
        self._auswerten()
        self._melden()

    async def async_oa_texte(self) -> None:
        """Texte der von Hand zugeordneten Outdooractive-Touren holen (alle 90 Tage, 5 s Pause)."""
        ablage = self.daten.setdefault("oa_texte", {})
        jetzt = dt_util.utcnow()
        offen = [str(z["oa"]) for z in (getattr(self, "oa_zuordnung", {}) or {}).values()
                 if not ablage.get(str(z["oa"])) or (jetzt - dt_util.parse_datetime(ablage[str(z["oa"])]["stand"])).days >= 90]
        neu = 0
        for oa in dict.fromkeys(offen):
            await asyncio.sleep(5)
            try:
                async with self._session.get(oat.SEITE.format(oa=oa), headers={"User-Agent": USER_AGENT},
                                             timeout=aiohttp.ClientTimeout(total=30)) as antwort:
                    if antwort.status == 429:
                        _LOGGER.info("Outdooractive bremst – Texte beim nächsten Lauf")
                        break
                    if antwort.status != 200:
                        ablage[oa] = {"stand": jetzt.isoformat(), "fehler": f"HTTP {antwort.status}"}
                        continue
                    ablage[oa] = {**oat.parse(await antwort.text()), "stand": jetzt.isoformat()}
                    neu += 1
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Outdooractive-Text %s: %s", oa, err)
        if offen:
            await self._store.async_save(self.daten)
            self._auswerten()
            self._melden()
            _LOGGER.info("Outdooractive-Texte: %s neu geladen", neu)

    def touren_faellig(self) -> bool:
        t = self.daten.get("touren") or {}
        stand = t.get("stand")
        if t.get("liste") and "beschreibung" not in t["liste"][0]:
            return True  # ältere Fassung ohne Beschreibungen: einmal neu einlesen
        return not stand or (dt_util.utcnow() - dt_util.parse_datetime(stand)).days >= 30

    async def async_touren_aktualisieren(self) -> None:
        """Langlauf-Touren von allgaeu.de einlesen (einmal im Monat), danach GPX laden."""
        if getattr(self, "_touren_laeuft", False):
            return
        self._touren_laeuft = True
        q = self.daten["quellen"].setdefault("allgaeu_touren", {})
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        try:
            slugs: list[str] = []
            for seite in range(1, at.MAX_SEITEN + 1):
                html = (await self._hole(at.LISTE.format(seite=seite))).decode("utf-8", errors="replace")
                neu = [x for x in at.parse_liste(html) if x not in slugs]
                if not neu:
                    break
                slugs.extend(neu)
                await asyncio.sleep(1)
            touren = []
            for slug in slugs:
                try:
                    html = (await self._hole(at.TOUR.format(slug=slug))).decode("utf-8", errors="replace")
                    t = at.parse_tour(html, slug)
                    if t:
                        touren.append(t)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("Tour %s: %s", slug, err)
                await asyncio.sleep(1)
            if not touren:
                raise ValueError("keine Touren gefunden (Seite umgebaut?)")
            self.daten["touren"] = {"stand": dt_util.utcnow().isoformat(), "liste": touren}
            q.update({"letzter_erfolg": self.daten["touren"]["stand"], "fehler": None, "anzahl": len(touren)})
            await self._store.async_save(self.daten)
            self._melden()
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("allgaeu.de-Touren nicht abrufbar: %s", err)
            q["fehler"] = str(err)[:300]
            await self._store.async_save(self.daten)
        finally:
            self._touren_laeuft = False
        await self.async_allgaeu_strecken()

    def gpx_statistik(self) -> dict[str, Any]:
        """Je GPX-Quelle: geladen / fehlgeschlagen, dazu ein Beispiel-Fehler (Diagnose)."""
        quelle = {q["id"]: q.get("gpx_quelle") for q in self.daten.get("quell_daten", {}).get("allgaeu_de", {}).get("loipen", [])}
        erg: dict[str, Any] = {}
        eintraege = [(quelle.get(pid) or "?", e) for pid, e in self.geometrie.get("allgaeu", {}).items()]
        eintraege += [("allgaeu_touren", e) for e in self.geometrie.get("touren", {}).values()]
        for q, e in eintraege:
            z = erg.setdefault(q, {"geladen": 0, "fehlgeschlagen": 0, "beispiel_fehler": None})
            if e.get("c"):
                z["geladen"] += 1
            else:
                z["fehlgeschlagen"] += 1
                z["beispiel_fehler"] = z["beispiel_fehler"] or e.get("fehler") or "leer"
        return erg

    def wetter_faellig(self) -> bool:
        stand = (self.daten.get("wetter") or {}).get("abgerufen_am")
        return not stand or (dt_util.utcnow() - dt_util.parse_datetime(stand)).total_seconds() > 3 * 3600

    def _gebiet_hoehe(self, gkey: str) -> float | None:
        """Typische Starthöhe der Loipen im Gebiet (Median), sonst Modellhöhe."""
        hoehen = sorted(l["starthoehe_m"] for l in self.daten["loipen"].get(gkey, []) if l.get("starthoehe_m"))
        return hoehen[len(hoehen) // 2] if hoehen else None

    @staticmethod
    def _hoehen_schluessel(c: list) -> str:
        return f"eudem:{len(c)}:{c[0][0]:.5f},{c[0][1]:.5f}:{c[-1][0]:.5f},{c[-1][1]:.5f}"

    async def _dem_holen(self, punkte: list) -> tuple[list, str | None]:
        """Höhen für Punkte holen; hält 1 Abfrage/s und das Tagesbudget ein.

        Liefert die bisher geholten Höhen (evtl. weniger als angefragt) und ggf. den Abbruchgrund.
        """
        q = self.daten["quellen"].setdefault("hoehen", {})
        heute = self._jetzt_lokal().date().isoformat()
        budget = q.setdefault("budget", {})
        if budget.get("tag") != heute:
            budget.update(tag=heute, abfragen=0)
        erg: list = []
        for params in hh.abfragen(punkte):
            if budget["abfragen"] >= hh.TAGESBUDGET:
                return erg, "Tagesbudget erreicht – Rest folgt morgen"
            await asyncio.sleep(1.2)
            budget["abfragen"] += 1
            try:
                async with self._session.get(hh.URL, params=params, headers={"User-Agent": USER_AGENT},
                                             timeout=aiohttp.ClientTimeout(total=60)) as antwort:
                    if antwort.status == 429:
                        return erg, "HTTP 429 – Anbieter bremst, Rest folgt beim nächsten Lauf"
                    if antwort.status != 200:
                        return erg, f"HTTP {antwort.status}: {(await antwort.text())[:200]}"
                    erg.extend(hh.hoehen_aus(await antwort.json(content_type=None)))
            except Exception as err:  # noqa: BLE001
                return erg, str(err)[:300]
        return erg, None

    async def async_hoehen_aktualisieren(self) -> None:
        """Höhenprofile für alle Loipenverläufe holen (nur fehlende oder geänderte)."""
        linien = self.hoehen.setdefault("linien", {})
        q = self.daten["quellen"].setdefault("hoehen", {})
        auftraege = []
        for w in self.geometrie_daten():
            if not w.get("lp") or not w.get("c") or len(w["c"]) < 2:
                continue
            key = self._hoehen_schluessel(w["c"])
            if (linien.get(w["id"]) or {}).get("k") == key:
                continue
            pkt, abstand = hh.stuetzpunkte(w["c"])
            if pkt:
                auftraege.append((w["id"], key, pkt, abstand))
        if not auftraege:
            return
        _LOGGER.info("Höhenprofile: %s Strecken werden abgefragt", len(auftraege))
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        offen: list = []  # (wid, key, abstand, start, anzahl)
        alle_pkt: list = []
        for wid, key, pkt, abstand in auftraege:
            offen.append((wid, key, abstand, len(alle_pkt), len(pkt)))
            alle_pkt.extend(pkt)
        hoehen, fehler = await self._dem_holen(alle_pkt)
        q["fehler"] = fehler
        if fehler:
            _LOGGER.info("Höhenprofile: %s", fehler)
        fertig = 0
        for wid, key, abstand, start, anzahl in offen:
            if start + anzahl > len(hoehen):
                break
            linien[wid] = {"k": key, "p": hh.profil(hoehen[start:start + anzahl], abstand)}
            fertig += 1
        q["letzter_erfolg"] = dt_util.utcnow().isoformat() if fertig else q.get("letzter_erfolg")
        q["strecken"] = len(linien)
        await self._hoehen_store.async_save(self.hoehen)
        await self._store.async_save(self.daten)
        self._melden()

    async def async_sonne_aktualisieren(self) -> None:
        """Geländehorizont je Loipe bestimmen (einmalig, danach nur bei geändertem Verlauf)."""
        if not getattr(self, "auswertung", None):
            self._auswerten()
        ablage = self.sonne.setdefault("loipen", {})
        q = self.daten["quellen"].setdefault("sonne", {})
        linien: dict[str, list] = {}
        for w in self.geometrie_daten():
            if w.get("lp") and w.get("c"):
                linien.setdefault(w["lp"], []).append(w["c"])
        auftraege = []
        for lid, l in self.auswertung["loipen"].items():
            pkt = [(round(a, 3), round(b, 3)) for a, b in so.punkte_der_loipe(l.get("lat"), l.get("lon"), linien.get(lid, []))]
            if not pkt:
                continue
            key = ";".join(f"{a},{b}" for a, b in pkt)
            if (ablage.get(lid) or {}).get("k") != key:
                auftraege.append((lid, key, pkt))
        if not auftraege:
            return
        _LOGGER.info("Sonne/Schatten: %s Loipen werden berechnet", len(auftraege))
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        for nr in range(0, len(auftraege), 10):
            paket = auftraege[nr:nr + 10]
            alle_pkt, teile = [], []
            for lid, key, pkt in paket:
                for lat, lon in pkt:
                    mp = so.messpunkte(lat, lon)
                    teile.append((lid, lat, lon, len(alle_pkt), len(mp)))
                    alle_pkt.extend(mp)
            hoehen, fehler = await self._dem_holen(alle_pkt)
            q["fehler"] = fehler
            if fehler or len(hoehen) < len(alle_pkt):
                _LOGGER.info("Sonne/Schatten: %s", fehler or "unvollständige Antwort")
                break
            je_loipe: dict[str, list] = {}
            for lid, lat, lon, start, anzahl in teile:
                je_loipe.setdefault(lid, []).append((lat, lon, so.horizont(hoehen[start:start + anzahl])))
            for lid, key, _pkt in paket:
                ablage[lid] = {"k": key, "e": so.bewerten(je_loipe.get(lid, []))}
            q["letzter_erfolg"] = dt_util.utcnow().isoformat()
            q["loipen"] = len(ablage)
            if nr % 50 == 0:
                await self._sonne_store.async_save(self.sonne)
        await self._sonne_store.async_save(self.sonne)
        await self._store.async_save(self.daten)
        self._melden()

    _HOEHEN_VORRANG = ("eigene", "loipenportal", "outdooractive", "allgaeu_de", "eberl", "outdooractive_community", None)

    def loipen_hoehen(self) -> dict[str, dict]:
        """Je Loipe ein Höhenprofil aus der verlässlichsten Quelle ihres Verlaufs."""
        linien = (getattr(self, "hoehen", None) or {}).get("linien", {})
        gruppen: dict[str, dict] = {}
        for w in self.geometrie_daten():
            lid = w.get("lp")
            e = linien.get(w["id"])
            if not lid or not e or not e.get("p") or e.get("k") != self._hoehen_schluessel(w["c"]):
                continue
            gruppen.setdefault(lid, {}).setdefault(w.get("q"), []).append(e["p"])
        erg = {}
        for lid, nach_q in gruppen.items():
            rang = lambda q_: self._HOEHEN_VORRANG.index(q_) if q_ in self._HOEHEN_VORRANG else 3
            q_ = min(nach_q, key=rang)
            p = hh.zusammenfassen(nach_q[q_])
            if p:
                erg[lid] = p
        # gemessene Höhen der eigenen Spur haben Vorrang vor dem Geländemodell
        for lid in (getattr(self, "spuren", None) or {}).get("loipen", {}):
            e = self.spur_aktiv(lid)
            if e and e.get("hoehe"):
                erg[lid] = {**e["hoehe"], "quelle": "eigene Spur (gemessen)"}
        return erg

    MAX_SPUREN = 10

    @staticmethod
    def _info_setzen(l: dict, tour: dict) -> None:
        """Kurzbeschreibung, Anfahrt und Parken einer allgaeu.de-Tour an die Loipe hängen."""
        if l.get("info_quelle") or not (tour.get("beschreibung") or tour.get("anfahrt") or tour.get("parken")):
            return
        l["info_quelle"] = {k: tour.get(k) for k in ("beschreibung", "anfahrt", "parken")}
        l["info_quelle"].update(quelle="allgaeu.de", url=tour.get("url"), tour=tour.get("name"))

    def spur_aktiv(self, lid: str) -> dict | None:
        v = ((getattr(self, "spuren", None) or {}).get("loipen", {}).get(lid) or {}).get("versionen") or []
        return v[0] if v else None

    def technik_eigen(self, lid: str) -> dict | None:
        return ((getattr(self, "spuren", None) or {}).get("loipen", {}).get(lid) or {}).get("technik")

    def _eigene_daten_anwenden(self, l: dict) -> None:
        """Eigene Spur und Technik-Angabe in die normalen Loipenfelder übernehmen."""
        felder = []
        t = self.technik_eigen(l["id"])
        e = self.spur_aktiv(l["id"])
        if t:
            sk, kl = bool(t.get("skating")), bool(t.get("klassisch"))
            km = e["km"] if e else (l.get("skating_km") or l.get("klassisch_km"))
            l.update(skating=sk, klassisch=kl, hat_skating=sk, hat_klassisch=kl, technik_unbekannt=False,
                     skating_km=km if sk else None, klassisch_km=km if kl else None)
            felder += ["technik"]
        if e:
            if not t:
                if l.get("skating_km") or l.get("hat_skating") or l.get("technik_unbekannt"):
                    l["skating_km"] = e["km"]
                if l.get("klassisch_km") or l.get("hat_klassisch") or l.get("technik_unbekannt"):
                    l["klassisch_km"] = e["km"]
            l.update(lat=e["c"][0][0], lon=e["c"][0][1], genau="startpunkt",
                     verortung_quelle="Start der eigenen Spur", startpunkt="Einstieg laut eigener Spur")
            felder += ["laenge", "startpunkt"]
            if e.get("start_m") is not None:
                l["starthoehe_m"] = e["start_m"]
                felder.append("starthoehe")
            h = e.get("hoehe")
            if h:
                l["max_hoehendiff_m"] = h["max"] - h["min"]
                l["schwierigkeit"] = {"flach": "leicht", "wellig": "leicht bis mittel", "hügelig": "mittel",
                                      "anspruchsvoll": "schwer"}.get(h.get("stufe"), l.get("schwierigkeit"))
                felder += ["hoehe", "schwierigkeit"]
            versionen = self.spuren["loipen"][l["id"]]["versionen"]
            l["eigene_spur"] = {k: e.get(k) for k in ("km", "runden", "aufgezeichnet", "dauer_min", "hochgeladen", "hinweise", "datei")}
            l["eigene_spur"]["laeufer"] = e.get("laeufer") or []
            l["eigene_spur"]["verlauf"] = [{k: v.get(k) for k in ("km", "aufgezeichnet", "hochgeladen", "datei", "runden", "laeufer")} for v in versionen]
        if t:
            l["technik_eigen"] = t
        notiz = (self.spuren["loipen"].get(l["id"]) or {}).get("notiz")
        if notiz:
            l["eigene_notiz"] = notiz
        laeufer = sorted({n for v in (self.spuren["loipen"].get(l["id"]) or {}).get("versionen", []) for n in (v.get("laeufer") or [])})
        if laeufer:
            l["gelaufen_von"] = laeufer
        l["eigene_felder"] = felder

    # ------------------------------------------------------------ eigene Spuren
    async def async_spur_vorschau(self, lid: str, text: str, ganz: bool = False) -> dict:
        if lid not in (getattr(self, "auswertung", {}).get("loipen") or {}):
            raise ValueError("Unbekannte Loipe")
        e = await self.hass.async_add_executor_job(sp.auswerten, text, ganz)
        l = self.auswertung["loipen"][lid]
        if l.get("lat") is not None and l.get("genau") not in ("ortsmitte", None):
            naechst = min(geo.entfernung_km(l["lat"], l["lon"], p[0], p[1]) for p in e["c"])
            if naechst > 3:
                e["hinweise"].append(f"Achtung: Spur liegt {naechst:.1f} km vom bisherigen Startpunkt entfernt – richtige Loipe?")
        return e

    async def async_spur_speichern(self, lid: str, text: str, dateiname: str | None, laeufer: list | None = None,
                                   ins_tagebuch: bool = True, ganz: bool = False) -> dict:
        e = await self.async_spur_vorschau(lid, text, ganz)
        e["laeufer"] = [str(n)[:40] for n in (laeufer or [])][:6]
        e.update(hochgeladen=dt_util.utcnow().isoformat(), datei=(dateiname or "")[:120],
                 titel=f"Eigene Spur ({e['km']:.1f} km)".replace(".", ","))
        eintrag = self.spuren.setdefault("loipen", {}).setdefault(lid, {})
        eintrag["versionen"] = ([e] + (eintrag.get("versionen") or []))[: self.MAX_SPUREN]
        await self._spuren_store.async_save(self.spuren)
        # jede hochgeladene Spur zählt auch fürs Tagebuch (ganze Aufzeichnung)
        if ins_tagebuch:
            try:
                a = await self.hass.async_add_executor_job(tb.auswerten, text)
                await self._tagebuch_eintragen(a, e["laeufer"], lid, "eigene Spur", 1.0, "spur", dateiname)
            except ValueError:
                pass
        self._auswerten()
        self._melden()
        self.hass.async_create_background_task(self._nach_spur(), f"{DOMAIN}_spur_nachlauf")
        return e

    async def _nach_spur(self) -> None:
        await self.async_hoehen_aktualisieren()
        await self.async_sonne_aktualisieren()

    async def async_spur_loeschen(self, lid: str, hochgeladen: str | None = None) -> None:
        """Eine Version löschen (Standard: die aktuelle); danach gilt die nächstjüngere."""
        eintrag = self.spuren.get("loipen", {}).get(lid)
        if not eintrag or not eintrag.get("versionen"):
            return
        v = eintrag["versionen"]
        eintrag["versionen"] = [x for x in v if x.get("hochgeladen") != (hochgeladen or v[0].get("hochgeladen"))]
        if not eintrag["versionen"] and not eintrag.get("technik"):
            self.spuren["loipen"].pop(lid)
        await self._spuren_store.async_save(self.spuren)
        self._auswerten()
        self._melden()
        self.hass.async_create_background_task(self._nach_spur(), f"{DOMAIN}_spur_nachlauf")

    # ------------------------------------------------------------ Tagebuch
    def _loipen_linien(self) -> tuple[dict, dict]:
        linien: dict[str, list] = {}
        for w in self.geometrie_daten():
            if w.get("lp") and w.get("c"):
                linien.setdefault(w["lp"], []).append(w["c"])
        loipen = (getattr(self, "auswertung", {}) or {}).get("loipen") or {}
        starts = {lid: (l.get("lat"), l.get("lon")) for lid, l in loipen.items() if l.get("genau") not in ("ortsmitte", None)}
        return linien, starts

    async def async_aktivitaet_vorschau(self, text: str, laeufer: list | None = None) -> dict:
        if not getattr(self, "auswertung", None):
            self._auswerten()
        a = await self.hass.async_add_executor_job(tb.auswerten, text)
        linien, starts = self._loipen_linien()
        z = await self.hass.async_add_executor_job(tb.zuordnen, a["c"], linien, starts)
        loipen = self.auswertung["loipen"]
        nah = sorted(((lid, geo.entfernung_km(a["c"][0][0], a["c"][0][1], la, lo)) for lid, (la, lo) in starts.items() if la is not None),
                     key=lambda x: x[1])[:15]
        a.update(z, doppelt=tb.doppelt({**a, "laeufer": laeufer or []}, self.tagebuch["eintraege"]),
                 kandidaten=[{"id": lid, "titel": loipen[lid]["titel"], "km_entfernt": round(d, 1)} for lid, d in nah],
                 loipe_titel=loipen.get(z["loipe"], {}).get("titel") if z["loipe"] else None)
        return a

    async def _tagebuch_eintragen(self, a: dict, laeufer: list, lid: str | None, sicherheit: str, anteil: float,
                                  quelle: str, datei: str | None) -> dict:
        import uuid
        neu = {"id": uuid.uuid4().hex[:12], "start": a.get("start"), "datum": a.get("datum"), "dauer_min": a.get("dauer_min"),
               "km": a.get("km"), "hm_auf": a.get("hm_auf"), "laeufer": [str(n)[:40] for n in (laeufer or [])][:6],
               "loipe": lid, "sicherheit": sicherheit if lid else "unbekannt", "anteil": anteil, "quelle": quelle,
               "datei": (datei or "")[:120], "hochgeladen": dt_util.utcnow().isoformat(), "c": a.get("c") or []}
        if a.get("iv_id"):
            neu["iv_id"] = str(a["iv_id"])
        if tb.doppelt(neu, self.tagebuch["eintraege"]):
            return {"doppelt": True}
        self.tagebuch["eintraege"].append(neu)
        await self._tagebuch_store.async_save(self.tagebuch)
        self._melden()
        return {"ok": True, "id": neu["id"]}

    async def async_aktivitaet_speichern(self, text: str, laeufer: list, loipe: str | None, datei: str | None,
                                         loipe_gewaehlt: bool) -> dict:
        v = await self.async_aktivitaet_vorschau(text, laeufer)
        lid, sicherheit, anteil = v["loipe"], v["sicherheit"], v["anteil"]
        if loipe_gewaehlt:  # Nutzer hat die Loipe ausdrücklich gewählt (oder „keine“)
            lid, sicherheit = (loipe or None), ("von Hand" if loipe else "unbekannt")
        return await self._tagebuch_eintragen(v, laeufer, lid, sicherheit, anteil, "aktivitaet", datei)

    async def async_eintrag_aendern(self, eid: str, daten: dict) -> None:
        for e in self.tagebuch["eintraege"]:
            if e["id"] == eid:
                if "loipe" in daten:
                    e["loipe"] = daten["loipe"] or None
                    e["sicherheit"] = "von Hand" if e["loipe"] else "unbekannt"
                if isinstance(daten.get("laeufer"), list):
                    e["laeufer"] = [str(n)[:40] for n in daten["laeufer"]][:6]
        await self._tagebuch_store.async_save(self.tagebuch)

    async def async_eintrag_loeschen(self, eid: str) -> None:
        self.tagebuch["eintraege"] = [e for e in self.tagebuch["eintraege"] if e["id"] != eid]
        await self._tagebuch_store.async_save(self.tagebuch)

    def tagebuch_daten(self) -> dict:
        loipen = (getattr(self, "auswertung", {}) or {}).get("loipen") or {}
        eintraege = sorted(self.tagebuch["eintraege"], key=lambda e: e.get("start") or e.get("hochgeladen") or "", reverse=True)
        return {
            "eintraege": [{**{k: v for k, v in e.items() if k != "c"},
                           "loipe_titel": loipen.get(e["loipe"], {}).get("titel") if e.get("loipe") else None,
                           "saison": tb.saison(e.get("datum"))} for e in eintraege],
            "statistik": tb.statistik(eintraege),
            "konten": [k["name"] for k in ((getattr(self, "config_entry", None) and self.config_entry.options or {}).get("konten", []))],
            "sync": self.daten["quellen"].get("uhren"),
            "pruefen": self.tagebuch.get("pruefen", []),
            "typen": self.tagebuch.get("typen", {}),
        }

    async def async_uhren_sync(self) -> dict:
        """Langlauf-Aktivitäten aller verbundenen intervals.icu-Konten ins Tagebuch holen."""
        eintrag = getattr(self, "config_entry", None)
        konten = (eintrag.options or {}).get("konten", []) if eintrag else []
        q = self.daten["quellen"].setdefault("uhren", {})
        if not konten:
            return {"neu": 0}
        importiert = self.tagebuch.setdefault("importiert", {})
        heute = self._jetzt_lokal().date()
        neu, fehler = 0, []
        for k in konten:
            stand = (self.tagebuch.setdefault("sync_stand", {}).get(k["name"]) or k.get("ab") or heute.isoformat())
            try:
                ab = min(dt_util.parse_date(stand[:10]) or heute, heute) - timedelta(days=3)
            except (TypeError, ValueError):
                ab = heute - timedelta(days=30)
            auth = aiohttp.BasicAuth("API_KEY", k["api_key"])
            try:
                async with self._session.get(iv.liste_url(k.get("athlet")), auth=auth,
                                             params={"oldest": max(ab.isoformat(), k.get("ab") or "2000-01-01"), "newest": heute.isoformat()},
                                             timeout=aiohttp.ClientTimeout(total=30)) as antwort:
                    if antwort.status != 200:
                        raise ValueError(f"HTTP {antwort.status}")
                    liste = await antwort.json(content_type=None)
                typen = self.tagebuch.setdefault("typen", {}).setdefault(k["name"], {})
                pruefen = self.tagebuch.setdefault("pruefen", [])
                for a in liste or []:
                    schluessel = f"intervals:{a.get('id')}"
                    typen[a.get("type") or "?"] = typen.get(a.get("type") or "?", 0) + (0 if schluessel in importiert else 1)
                    if schluessel in importiert:
                        continue
                    stufe = iv.einstufen(a)
                    if stufe == "pruefen":
                        if not any(x["schluessel"] == schluessel for x in pruefen):
                            pruefen.append({"schluessel": schluessel, "id": a.get("id"), "konto": k["name"], "typ": a.get("type"),
                                            "name": a.get("name"), "datum": (a.get("start_date_local") or "")[:10],
                                            "km": round((a.get("distance") or 0) / 1000, 1)})
                        continue
                    if stufe != "ja":
                        continue
                    daten = None
                    try:
                        await asyncio.sleep(1)
                        async with self._session.get(iv.gpx_url(a["id"]), auth=auth, timeout=aiohttp.ClientTimeout(total=60)) as gx:
                            if gx.status == 200:
                                daten = await self.hass.async_add_executor_job(tb.auswerten, await gx.text())
                    except Exception as err:  # noqa: BLE001
                        _LOGGER.debug("intervals.icu GPX %s: %s", a.get("id"), err)
                    if not daten:
                        daten = iv.zusammenfassung(a)
                    zuo = {"loipe": None, "sicherheit": "unbekannt", "anteil": 0}
                    if daten["c"]:
                        linien, starts = self._loipen_linien()
                        zuo = await self.hass.async_add_executor_job(tb.zuordnen, daten["c"], linien, starts)
                    daten["iv_id"] = a.get("id")
                    r = await self._tagebuch_eintragen(daten, [k["name"]], zuo["loipe"], zuo["sicherheit"], zuo["anteil"],
                                                       "uhr", a.get("name"))
                    importiert[schluessel] = True
                    neu += 1 if r.get("ok") else 0
                self.tagebuch["sync_stand"][k["name"]] = heute.isoformat()
            except Exception as err:  # noqa: BLE001
                fehler.append(f"{k['name']}: {err}")
                _LOGGER.warning("intervals.icu (%s) nicht abrufbar: %s", k["name"], err)
        await self._tagebuch_store.async_save(self.tagebuch)
        q.update(letzter_versuch=dt_util.utcnow().isoformat(), fehler="; ".join(fehler) or None, neu=neu)
        if not fehler:
            q["letzter_erfolg"] = q["letzter_versuch"]
        self._melden()
        return {"neu": neu, "fehler": fehler}

    async def async_pruefen_antwort(self, schluessel: str, ja: bool) -> dict:
        """Antwort auf „Ist das Langlauf?“ für eine unklare Uhr-Aktivität."""
        pruefen = self.tagebuch.setdefault("pruefen", [])
        p = next((x for x in pruefen if x["schluessel"] == schluessel), None)
        if not p:
            return {"ok": False}
        self.tagebuch["pruefen"] = [x for x in pruefen if x["schluessel"] != schluessel]
        self.tagebuch.setdefault("importiert", {})[schluessel] = True
        if ja:
            eintrag = getattr(self, "config_entry", None)
            k = next((x for x in ((eintrag.options or {}).get("konten", []) if eintrag else []) if x["name"] == p["konto"]), None)
            if k:
                auth = aiohttp.BasicAuth("API_KEY", k["api_key"])
                daten = None
                try:
                    async with self._session.get(iv.gpx_url(p["id"]), auth=auth, timeout=aiohttp.ClientTimeout(total=60)) as gx:
                        if gx.status == 200:
                            daten = await self.hass.async_add_executor_job(tb.auswerten, await gx.text())
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("intervals.icu GPX %s: %s", p["id"], err)
                if not daten:
                    daten = {"start": None, "datum": p["datum"] or None, "dauer_min": None, "km": p["km"], "hm_auf": None, "c": []}
                zuo = {"loipe": None, "sicherheit": "unbekannt", "anteil": 0}
                if daten["c"]:
                    linien, starts = self._loipen_linien()
                    zuo = await self.hass.async_add_executor_job(tb.zuordnen, daten["c"], linien, starts)
                await self._tagebuch_eintragen(daten, [p["konto"]], zuo["loipe"], zuo["sicherheit"], zuo["anteil"], "uhr", p.get("name"))
        await self._tagebuch_store.async_save(self.tagebuch)
        return {"ok": True}

    async def async_uhren_typen(self, tage: int = 730) -> dict:
        """Nur lesen: welche Aktivitätstypen liefern die verbundenen Uhren? (Diagnose, trägt nichts ein)"""
        eintrag = getattr(self, "config_entry", None)
        erg = {}
        heute = self._jetzt_lokal().date()
        for k in ((eintrag.options or {}).get("konten", []) if eintrag else []):
            try:
                async with self._session.get(iv.liste_url(k.get("athlet")), auth=aiohttp.BasicAuth("API_KEY", k["api_key"]),
                                             params={"oldest": (heute - timedelta(days=tage)).isoformat(), "newest": heute.isoformat()},
                                             timeout=aiohttp.ClientTimeout(total=60)) as antwort:
                    liste = await antwort.json(content_type=None) if antwort.status == 200 else []
                typen: dict = {}
                for a in liste or []:
                    t = typen.setdefault(a.get("type") or "?", {"anzahl": 0, "stufe": iv.einstufen(a), "beispiele": []})
                    t["anzahl"] += 1
                    if len(t["beispiele"]) < 3 and t["stufe"] != "nein":
                        t["beispiele"].append(f"{(a.get('start_date_local') or '')[:10]} {a.get('name')} ({a.get('source')})")
                erg[k["name"]] = typen
            except Exception as err:  # noqa: BLE001
                erg[k["name"]] = {"fehler": str(err)}
        return erg

    async def async_eintrag_als_spur(self, eid: str, nur_vorschau: bool = False, linie: list | None = None) -> dict:
        """Ausdrücklicher Nutzerwunsch: Aufzeichnung eines Tagebuch-Eintrags als Spur seiner Loipe übernehmen.

        Für Uhren-Einträge wird die Original-GPX von intervals.icu geholt (volle Auflösung);
        sonst wird die gespeicherte, vereinfachte Linie verwendet.
        """
        e = next((x for x in self.tagebuch["eintraege"] if x["id"] == eid), None)
        if not e:
            raise ValueError("Eintrag nicht gefunden")
        if not e.get("loipe"):
            raise ValueError("Dem Eintrag ist keine Loipe zugeordnet – erst über ✏️ die Loipe wählen.")
        text = None
        if e.get("quelle") == "uhr":
            konten = ((getattr(self, "config_entry", None) and self.config_entry.options) or {}).get("konten", [])
            for k in konten:
                if k["name"] not in (e.get("laeufer") or []):
                    continue
                auth = aiohttp.BasicAuth("API_KEY", k["api_key"])
                aid = e.get("iv_id")
                if not aid and e.get("datum"):  # ältere Einträge: Aktivität über Datum und Startzeit finden
                    async with self._session.get(iv.liste_url(k.get("athlet")), auth=auth,
                                                 params={"oldest": e["datum"], "newest": e["datum"]},
                                                 timeout=aiohttp.ClientTimeout(total=30)) as antwort:
                        liste = await antwort.json(content_type=None) if antwort.status == 200 else []
                    for a in liste or []:
                        try:
                            t = dt_util.parse_datetime(a.get("start_date") or "")
                            t0 = dt_util.parse_datetime(e.get("start") or "")
                        except (TypeError, ValueError):
                            continue
                        if t and t0 and abs((t - t0).total_seconds()) < 180:
                            aid = a.get("id")
                            break
                if aid:
                    async with self._session.get(iv.gpx_url(aid), auth=auth, timeout=aiohttp.ClientTimeout(total=60)) as gx:
                        if gx.status == 200:
                            text = await gx.text()
                            e["iv_id"] = str(aid)
                if text:
                    break
        if not text:
            pkt = e.get("c") or []
            if len(pkt) < 10:
                raise ValueError("Keine Aufzeichnung vorhanden")
            text = "<gpx><trk><trkseg>" + "".join(f'<trkpt lat="{la}" lon="{lo}"></trkpt>' for la, lo in pkt) + "</trkseg></trk></gpx>"
        if nur_vorschau:
            v = await self.async_spur_vorschau(e["loipe"], text)
            aufz = await self.hass.async_add_executor_job(sp.aufzeichnung_linie, text)
            return {**v, "loipe": e["loipe"], "loipe_titel": (self.auswertung["loipen"].get(e["loipe"]) or {}).get("titel"),
                    "gesamt_c": aufz}
        ganz = False
        if linie:  # von Hand bearbeitete Linie: so übernehmen, Höhen aus der Aufzeichnung
            punkte = []
            for p in linie[:6000]:
                try:
                    la, lo = float(p[0]), float(p[1])
                except (TypeError, ValueError, IndexError):
                    raise ValueError("Ungültige Linie") from None
                if not (-90 <= la <= 90 and -180 <= lo <= 180):
                    raise ValueError("Ungültige Koordinate")
                punkte.append((round(la, 6), round(lo, 6)))
            if len(punkte) < 5:
                raise ValueError("Linie zu kurz")
            text = await self.hass.async_add_executor_job(sp.gpx_aus_linie, punkte, text)
            ganz = True
        erg = await self.async_spur_speichern(e["loipe"], text, e.get("datei") or "Uhr-Aufzeichnung", e.get("laeufer"),
                                              ins_tagebuch=False, ganz=ganz)  # steht ja schon im Tagebuch
        e["als_spur"] = dt_util.utcnow().isoformat()
        await self._tagebuch_store.async_save(self.tagebuch)
        return {"ok": True, "km": erg.get("km"), "runden": erg.get("runden"), "loipe": e["loipe"]}

    def tagebuch_spur(self, eid: str) -> list:
        return next((e.get("c") or [] for e in self.tagebuch["eintraege"] if e["id"] == eid), [])

    async def async_notiz_setzen(self, lid: str, text: str | None) -> None:
        """Eigene Infos zur Loipe (freier Text)."""
        text = (text or "").strip()[:2000]
        eintrag = self.spuren.setdefault("loipen", {}).setdefault(lid, {"versionen": []})
        if text:
            eintrag["notiz"] = text
        else:
            eintrag.pop("notiz", None)
            if not eintrag.get("versionen") and not eintrag.get("technik"):
                self.spuren["loipen"].pop(lid)
        await self._spuren_store.async_save(self.spuren)
        self._auswerten()
        self._melden()

    async def async_technik_setzen(self, lid: str, skating: bool | None, klassisch: bool | None) -> None:
        """Eigene Angabe, welche Technik gespurt wird (None/None = zurück zu den Quellen)."""
        eintrag = self.spuren.setdefault("loipen", {}).setdefault(lid, {"versionen": []})
        if skating is None and klassisch is None:
            eintrag.pop("technik", None)
            if not eintrag.get("versionen"):
                self.spuren["loipen"].pop(lid)
        else:
            eintrag["technik"] = {"skating": bool(skating), "klassisch": bool(klassisch)}
        await self._spuren_store.async_save(self.spuren)
        self._auswerten()
        self._melden()

    async def async_wetter_aktualisieren(self) -> None:
        q = self.daten["quellen"].setdefault("wetter", {})
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        keys = [k for k, g in self.daten["gebiete"].items() if g.get("lat") is not None]
        if not keys:
            return
        orte = [(self.daten["gebiete"][k]["lat"], self.daten["gebiete"][k]["lon"], self._gebiet_hoehe(k)) for k in keys]
        try:
            async with self._session.get(
                wt.URL, params=wt.parameter(orte), headers={"User-Agent": USER_AGENT},
                timeout=aiohttp.ClientTimeout(total=60),
            ) as antwort:
                if antwort.status != 200:
                    raise ValueError(f"HTTP {antwort.status}: {(await antwort.text())[:200]}")
                daten = await antwort.json(content_type=None)
            if isinstance(daten, dict):
                daten = [daten]
            if len(daten) != len(keys):
                raise ValueError(f"{len(daten)} statt {len(keys)} Orte in der Antwort")
            jetzt = self._jetzt_lokal()
            self.daten["wetter"] = {
                "abgerufen_am": dt_util.utcnow().isoformat(),
                "namensnennung": wt.NAMENSNENNUNG,
                "gebiete": {k: wt.auswerten(d, jetzt) for k, d in zip(keys, daten)},
            }
            q.update({"letzter_erfolg": self.daten["wetter"]["abgerufen_am"], "fehler": None})
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Open-Meteo nicht abrufbar: %s", err)
            q["fehler"] = str(err)[:300]
        await self._store.async_save(self.daten)
        self._melden()

    async def _quelle_intermaps(self) -> None:
        q = self.daten["quellen"].setdefault("intermaps", {})
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        try:
            seite = (await self._hole(im.SEITE)).decode("utf-8", errors="replace")
            daten = im.parse_seite(seite)
            if not daten["loipen"]:
                raise ValueError("keine Loipen gefunden")
            daten["abgerufen_am"] = dt_util.utcnow().isoformat()
            self.daten.setdefault("quell_daten", {})["intermaps"] = daten
            q.update({"letzter_erfolg": dt_util.utcnow().isoformat(), "fehler": None, "anzahl": len(daten["loipen"])})
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Intermaps (Hörnerdörfer) nicht abrufbar: %s", err)
            q["fehler"] = str(err)

    async def _quelle_oberstdorf(self) -> None:
        q = self.daten["quellen"].setdefault("oberstdorf", {})
        q["letzter_versuch"] = dt_util.utcnow().isoformat()
        try:
            seite = (await self._hole(obd.SEITE)).decode("utf-8", errors="replace")
            daten = obd.parse_seite(seite)
            if not daten["loipen"]:
                raise ValueError("keine Loipen gefunden")
            daten["abgerufen_am"] = dt_util.utcnow().isoformat()
            self.daten.setdefault("quell_daten", {})["oberstdorf"] = daten
            q.update({"letzter_erfolg": dt_util.utcnow().isoformat(), "fehler": None, "anzahl": len(daten["loipen"]),
                      "seitenstand": daten.get("seitenstand")})
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Oberstdorfer Wintersportbericht nicht abrufbar: %s", err)
            q["fehler"] = str(err)[:300]

    @staticmethod
    def _eigene_lesen() -> tuple[dict, dict, dict, dict, dict]:
        basis = Path(__file__).parent / "daten"
        ergebnis = []
        for datei in ("eigene_loipen.json", "zuordnung.json", "webcams.json", "outdooractive.json", "praktisch.json"):
            try:
                roh = json.loads((basis / datei).read_text(encoding="utf-8"))
            except (OSError, ValueError):
                roh = {}
            ergebnis.append({k: v for k, v in roh.items() if not k.startswith("_")})
        return ergebnis[0], ergebnis[1], ergebnis[2], ergebnis[3], ergebnis[4]

    # ------------------------------------------------------------ Auswertung
    def _alle_loipen(self) -> list[dict]:
        """Stammliste: loipen-allgaeu.de + nur in anderen Quellen geführte + eigene Loipen."""
        alle = []
        for gkey, g in self.daten["gebiete"].items():
            for loipe in self.daten["loipen"].get(gkey, []):
                lid = self.loipen_id(gkey, loipe)
                v = self.verortung.get(lid, {})
                alle.append(
                    {
                        **loipe,
                        "id": lid,
                        "gebiet": gkey,
                        "herkunft": "loipen_allgaeu",
                        "titel": v.get("titel") or loipe["name"],
                        "ort": v.get("ort") or g["name"],
                        "kurzname": v.get("name") or loipe["name"],
                        "lat": v.get("lat"),
                        "lon": v.get("lon"),
                        "genau": v.get("genau", "ortsmitte"),
                        "verortung_quelle": v.get("quelle"),
                        "osm_abschnitte": v.get("wege", 0),
                        "osm_ueber_lage": v.get("lage", False),
                        "verlauf_bestaetigt": v.get("bestaetigt", False),
                        "verlauf_vorschlag": v.get("vorschlag"),
                    }
                )
        for lid, e in self.eigene_loipen.items():
            if e.get("gebiet") not in self.daten["gebiete"]:
                continue
            alle.append(
                {
                    "id": lid, "gebiet": e["gebiet"], "herkunft": "eigene",
                    "name": e["name"], "kurzname": e["name"], "ort": e.get("ort"),
                    "titel": f"{e['ort']} · {e['name']}" if e.get("ort") else e["name"],
                    "beschreibung": e.get("beschreibung"), "startpunkt": None,
                    "skating_km": e.get("skating_km"), "klassisch_km": e.get("klassisch_km"),
                    "schwierigkeit": e.get("schwierigkeit"), "lat": e.get("lat"), "lon": e.get("lon"),
                    "genau": e.get("genau", "recherchiert"), "verortung_quelle": e.get("quelle"),
                    "osm_abschnitte": 0,
                    "hat_skating": bool(e.get("skating") or e.get("skating_km")),
                    "hat_klassisch": bool(e.get("klassisch") or e.get("klassisch_km")),
                    "technik_unbekannt": not (e.get("skating") or e.get("klassisch") or e.get("skating_km") or e.get("klassisch_km")),
                }
            )
        return alle

    def _auswerten(self) -> None:
        """Alle Quellen je Loipe zusammenführen und je Gebiet verdichten."""
        jetzt = self._jetzt_lokal()
        alle = self._alle_loipen()
        quell = self.daten.get("quell_daten", {})
        portal = quell.get("loipenportal", {})
        inter = quell.get("intermaps", {})
        portal_geo = self.geometrie.get("portal", {})
        meldungen: dict[str, list[dict]] = {l["id"]: [] for l in alle}
        zuordnung_info: dict[str, list[str]] = {}

        # loipen-allgaeu.de (Einzelflags je Loipe, Zeitstempel je Gebiet)
        for l in alle:
            if l["herkunft"] == "loipen_allgaeu":
                m = zf.meldung_loipen_allgaeu(l, self.daten["meldungen"].get(l["gebiet"], {}).get(QUELLE_LA))
                if m:
                    meldungen[l["id"]].append(m)

        # Loipenportal (Betreiberdaten mit offiziellem Verlauf)
        neue: list[dict] = []

        def gebiet_naechst(gebiete: list[str], linie) -> str | None:
            if not gebiete:
                return None
            if not linie:
                return gebiete[0]
            punkt = linie[0]
            return min(
                gebiete,
                key=lambda k: geo.entfernung_km(punkt[0], punkt[1], self.daten["gebiete"].get(k, {}).get("lat") or 0,
                                                self.daten["gebiete"].get(k, {}).get("lon") or 0),
            )

        def neue_portal_loipe(q: dict, gkey: str) -> str:
            pkt = portal_geo.get(q["sid"])
            ziel = f"loipenportal__{q['sid']}"
            g = self.daten["gebiete"].get(gkey, {})
            neue.append(
                {
                    "id": ziel, "gebiet": gkey, "herkunft": "loipenportal",
                    "name": q["name"], "kurzname": q["name"], "ort": g.get("name"),
                    "titel": q["name"] if geo.normiere(g.get("name")) in geo.normiere(q["name"]) else f"{g.get('name')} · {q['name']}",
                    "beschreibung": None, "startpunkt": None,
                    "skating_km": q["laenge_km"] if q["skating"] else None,
                    "klassisch_km": q["laenge_km"] if q["klassisch"] else None,
                    "schwierigkeit": q.get("schwierigkeit"), "max_hoehendiff_m": q.get("hoehendiff_m"),
                    "anstieg_m": q.get("anstieg_m"),
                    "lat": pkt[0][0] if pkt else g.get("lat"), "lon": pkt[0][1] if pkt else g.get("lon"),
                    "genau": "strecke" if pkt else "ortsmitte",
                    "verortung_quelle": "Offizieller Streckenverlauf (Loipenportal)" if pkt else None,
                    "osm_abschnitte": 0,
                }
            )
            meldungen[ziel] = []
            return ziel

        if portal.get("loipen"):
            relevant = [
                q for q in portal["loipen"]
                if (q.get("laenge_km") or 0) >= 0.5 and not q["name"].lower().startswith(("einstieg", "verbindung"))
            ]
            q_liste = [
                {
                    "key": q["sid"], "name": q["name"], "km": q.get("laenge_km"),
                    "gebiete": zf.ZENTRUM_GEBIET.get(q["zentrum"], []),
                    "punkte": portal_geo.get(q["sid"]),
                }
                for q in relevant
            ]
            ziel_km = [{**l, "km": max(l.get("skating_km") or 0, l.get("klassisch_km") or 0) or None} for l in alle]
            zuo = zf.zuordnen(q_liste, ziel_km, self.zuordnung_korrekturen, "loipenportal")
            gruppen: dict[str, list[dict]] = {}
            for q in relevant:
                gruppen.setdefault(zuo.get(q["sid"]) or f"_neu_{q['sid']}", []).append(q)
            for ziel, teile in gruppen.items():
                einzel = [zf.meldung_loipenportal(q, portal.get("abgerufen_am")) for q in teile]
                if ziel.startswith("_neu_"):
                    q = teile[0]
                    if q["name"].lower().startswith(("einstieg", "verbindung")):
                        continue  # Zubringer/Verbindungen ohne eigene Bedeutung
                    gkey = gebiet_naechst(zf.ZENTRUM_GEBIET.get(q["zentrum"], []), portal_geo.get(q["sid"]))
                    if not gkey:
                        continue
                    lid = neue_portal_loipe(q, gkey)
                    meldungen[lid].append(einzel[0])
                    zuordnung_info.setdefault(lid, []).append(f"Loipenportal: {q['name']}")
                elif len(teile) == 1:
                    meldungen[ziel].append(einzel[0])
                    zuordnung_info.setdefault(ziel, []).append(f"Loipenportal: {teile[0]['name']}")
                else:
                    # mehrere Betreiber-Runden = eine Sammel-Loipe: Runden einzeln anlegen,
                    # Sammel-Loipe bekommt eine verdichtete Meldung
                    gkey = next((l["gebiet"] for l in alle if l["id"] == ziel), None)
                    for q, m in zip(teile, einzel):
                        if q["name"].lower().startswith(("einstieg", "verbindung")):
                            continue
                        lid = neue_portal_loipe(q, gkey)
                        meldungen[lid].append(m)
                        zuordnung_info.setdefault(lid, []).append(f"Loipenportal: {q['name']} (Teil von {ziel})")
                    meldungen[ziel].append(zf.sammelmeldung(einzel))
                    zuordnung_info.setdefault(ziel, []).append(
                        "Loipenportal (Teilstrecken): " + ", ".join(q["name"] for q in teile)
                    )

        # Intermaps (Hörnerdörfer)
        if inter.get("loipen"):
            hat = {l["id"]: l for l in alle}
            q_liste, roh = [], {}
            for i, q in enumerate(inter["loipen"]):
                key = f"{la.slug(q['ort'])}_{la.slug(q['name'])}_{i}"
                roh[key] = q
                q_liste.append({"key": key, "name": q["name"], "gebiete": zf.ZENTRUM_GEBIET.get(q["ort"], []), "punkte": None})
            zuo = zf.zuordnen(q_liste, alle, self.zuordnung_korrekturen, "intermaps")
            for key, q in roh.items():
                ziel = zuo.get(key)
                gebiete = zf.ZENTRUM_GEBIET.get(q["ort"], [])
                if not ziel:
                    if not gebiete:
                        continue
                    ziel = f"intermaps__{la.slug(q['ort'])}_{la.slug(q['name'])}"
                    if ziel not in meldungen:
                        g = self.daten["gebiete"].get(gebiete[0], {})
                        neue.append(
                            {
                                "id": ziel, "gebiet": gebiete[0], "herkunft": "intermaps",
                                "name": q["name"], "kurzname": q["name"], "ort": g.get("name"),
                                "titel": q["name"] if geo.normiere(g.get("name")) in geo.normiere(q["name"]) else f"{g.get('name')} · {q['name']}",
                                "beschreibung": None, "startpunkt": None,
                                "skating_km": q.get("km"), "klassisch_km": q.get("km"), "technik_unbekannt": True,
                                "lat": g.get("lat"), "lon": g.get("lon"), "genau": "ortsmitte",
                                "verortung_quelle": None, "osm_abschnitte": 0,
                            }
                        )
                        meldungen[ziel] = []
                l = hat.get(ziel) or next((n for n in neue if n["id"] == ziel), {})
                zuordnung_info.setdefault(ziel, []).append(f"Hörnerdörfer: {q['name']}")
                meldungen[ziel].append(
                    zf.meldung_intermaps(
                        q, inter.get("seitenstand"), inter.get("abgerufen_am"),
                        bool(l.get("skating_km") or l.get("hat_skating")) or bool(l.get("technik_unbekannt")),
                        bool(l.get("klassisch_km") or l.get("hat_klassisch")) or bool(l.get("technik_unbekannt")),
                    )
                )

        # Oberstdorfer Wintersportbericht (Tourismus Oberstdorf, Kennbuchstaben A–K)
        obd_daten = quell.get("oberstdorf", {})
        if obd_daten.get("loipen"):
            hat = {l["id"]: l for l in alle}
            BUCHSTABE = {
                "A": "oberstdorf__a_otterrohr", "B": "oberstdorf__b_oberstdorfer_rundkurs",
                "C": "oberstdorf__c_wm_loipe_skiflugschanze_burgstall_zimmeroy", "D": "oberstdorf__d_spielmannsau",
                "E": "oberstdorf__e_faistenoy_birgsau", "F": "oberstdorf__f_rubinger_oy_rubi_reichenbach_schoellang",
                "G": "tiefenbach__g_rundkurs_rohrmoos", "H": "oberstdorf__h_loipe_an_der_halde",
                "I": "tiefenbach__i_rundkurs_ferlewang_tiefenbach", "K": "tiefenbach__j_rundkurs_kornau_reute_jauchen",
                "A-F": "oberstdorf__verbindungsloipe_otterrohr",
            }
            rest = []
            for q in obd_daten["loipen"]:
                ziel = BUCHSTABE.get(q.get("verbindung") or q.get("buchstabe") or "")
                if ziel not in hat:
                    ziel = None
                q["_ziel"] = ziel
                if not ziel and not q.get("verbindung"):  # Verbindungsstücke nie in Hauptloipen melden
                    rest.append({"key": q["fid"], "name": q["name"], "gebiete": ["oberstdorf", "tiefenbach"], "punkte": None, "km": q.get("km")})
            zuo = zf.zuordnen(rest, alle, self.zuordnung_korrekturen, "oberstdorf") if rest else {}
            g = self.daten["gebiete"].get("oberstdorf", {})
            for q in obd_daten["loipen"]:
                ziel = q.pop("_ziel") or zuo.get(q["fid"])
                if not ziel:
                    ziel = f"oberstdorf_wsb__{q['fid']}"
                    if ziel not in meldungen:
                        name = re.sub(r"\s*\([A-K](\s*-\s*[A-K])?\)\s*$", "", q["name"]).strip()
                        neue.append(
                            {
                                "id": ziel, "gebiet": "oberstdorf", "herkunft": "oberstdorf",
                                "name": name, "kurzname": name, "ort": g.get("name"),
                                "titel": f"Oberstdorf · {name}",
                                "beschreibung": None, "startpunkt": None,
                                "skating_km": q.get("km"), "klassisch_km": q.get("km"), "technik_unbekannt": True,
                                "lat": g.get("lat"), "lon": g.get("lon"), "genau": "ortsmitte",
                                "verortung_quelle": None, "osm_abschnitte": 0,
                                "links": [{"text": "Wintersportbericht Oberstdorf", "url": obd.SEITE}],
                            }
                        )
                        meldungen[ziel] = []
                l = hat.get(ziel) or next((n for n in neue if n["id"] == ziel), {})
                zuordnung_info.setdefault(ziel, []).append(f"Wintersportbericht Oberstdorf: {q['name']}")
                if l is not None and ziel in hat and q.get("url"):
                    l.setdefault("links", []).append({"text": "oberstdorf.de", "url": q["url"]})
                meldungen.setdefault(ziel, []).append(
                    zf.meldung_oberstdorf(
                        q, obd_daten.get("seitenstand"), obd_daten.get("abgerufen_am"),
                        bool(l.get("skating_km") or l.get("hat_skating")) or bool(l.get("technik_unbekannt")),
                        bool(l.get("klassisch_km") or l.get("hat_klassisch")) or bool(l.get("technik_unbekannt")),
                        obd.technik_aus_info(q.get("info")),
                    )
                )

        # allgaeu.de (Schneebericht, Status je Loipe, teils mit GPX-Strecke)
        agd = quell.get("allgaeu_de", {})
        agd_geo = self.geometrie.get("allgaeu", {})
        self._allgaeu_ziel = {}
        if agd.get("loipen"):
            gebiete_pos = {
                k: (g["lat"], g["lon"]) for k, g in self.daten["gebiete"].items() if g.get("lat") is not None
            }

            def kandidaten(q: dict) -> list[str]:
                if q.get("lat") is not None:
                    nah = sorted(
                        (geo.entfernung_km(q["lat"], q["lon"], p[0], p[1]), k) for k, p in gebiete_pos.items()
                    )
                    return [k for d, k in nah[:3] if d <= 12]
                if q.get("ort"):
                    ort = q["ort"].split("/")[0].strip()
                    if ort in zf.ZENTRUM_GEBIET:
                        return zf.ZENTRUM_GEBIET[ort]
                    return [k for k, g in self.daten["gebiete"].items() if geo.normiere(g["name"]) == geo.normiere(ort)]
                return []

            agd_liste = []
            for q in agd["loipen"]:
                strecke = (agd_geo.get(q["id"]) or {}).get("c") or None
                if q.get("lat") is None and strecke:
                    q = {**q, "lat": strecke[0][0], "lon": strecke[0][1]}
                agd_liste.append((q, strecke))
            q_liste = [
                {"key": q["id"], "name": q["name"], "km": q.get("laenge_km"), "gebiete": kandidaten(q),
                 "punkte": strecke or ([[q["lat"], q["lon"]]] if q.get("lat") is not None else None)}
                for q, strecke in agd_liste
            ]
            ziel_km = [{**l, "km": max(l.get("skating_km") or 0, l.get("klassisch_km") or 0) or None} for l in alle + neue]
            zuo = zf.zuordnen(q_liste, ziel_km, self.zuordnung_korrekturen, "allgaeu_de")
            hat = {l["id"]: l for l in alle + neue}
            gruppen: dict[str, list] = {}
            for (q, strecke), ql in zip(agd_liste, q_liste):
                schluessel = zuo.get(q["id"]) or (
                    f"_neu_{(ql['gebiete'] or ['?'])[0]}_{zf.technik_basis(q['name'])}" if ql["gebiete"] else f"_neu_{q['id']}"
                )
                gruppen.setdefault(schluessel, []).append((q, strecke, ql["gebiete"]))

            def neue_agd_loipe(q: dict, strecke, gkey: str) -> str:
                lid = f"allgaeu__{q['id']}"
                g = self.daten["gebiete"].get(gkey, {})
                ort = (q.get("ort") or g.get("name") or "").split("/")[0].strip()
                if ort.startswith("Immenstadt"):
                    ort = "Immenstadt"
                unbekannt = q.get("skating") is None and q.get("klassisch") is None
                neue.append(
                    {
                        "id": lid, "gebiet": gkey, "herkunft": "allgaeu_de",
                        "name": q["name"], "kurzname": q["name"], "ort": ort,
                        "titel": q["name"] if geo.normiere(ort) in geo.normiere(q["name"]) else f"{ort} · {q['name']}",
                        "beschreibung": q.get("hinweis"), "startpunkt": None,
                        "skating_km": q.get("laenge_km") if (q.get("skating") or unbekannt) else None,
                        "klassisch_km": q.get("laenge_km") if (q.get("klassisch") or unbekannt) else None,
                        "hat_skating": bool(q.get("skating")), "hat_klassisch": bool(q.get("klassisch")),
                        "technik_unbekannt": unbekannt,
                        "schwierigkeit": q.get("schwierigkeit"), "max_hoehendiff_m": q.get("hoehendiff_m"),
                        "lat": strecke[0][0] if strecke else q.get("lat") if q.get("lat") is not None else g.get("lat"),
                        "lon": strecke[0][1] if strecke else q.get("lon") if q.get("lat") is not None else g.get("lon"),
                        "genau": "strecke" if strecke else "startpunkt" if q.get("lat") is not None else "ortsmitte",
                        "verortung_quelle": "Strecke von allgaeu.de (GPX)" if strecke else "Koordinate von allgaeu.de" if q.get("lat") is not None else None,
                        "osm_abschnitte": 0,
                        "links": [{"text": "allgaeu.de", "url": ad.DETAIL_URL.format(slug=q.get("slug") or "")}]
                        + ([{"text": "Website des Orts", "url": q["website"]}] if q.get("website") else [])
                        + ([{"text": "Strecke: Outdooractive", "url": ad.outdooractive_tour(q["gpx"])}]
                           if ad.outdooractive_tour(q.get("gpx")) else []),
                    }
                )
                meldungen[lid] = []
                return lid

            zubringer = ("verbindung", "zubringer", "loipenanschluss", "einstieg")

            def verbessere_lage(l: dict, q: dict, strecke) -> None:
                """Ungenaue Startpunkte durch Koordinate/Strecke von allgaeu.de ersetzen."""
                if l.get("genau") not in ("ortsmitte", "ortsteil", None):
                    return
                if strecke:
                    l.update(lat=strecke[0][0], lon=strecke[0][1], genau="strecke",
                             verortung_quelle="Streckenbeginn laut allgaeu.de (GPX)")
                elif q.get("lat") is not None:
                    l.update(lat=q["lat"], lon=q["lon"], genau="startpunkt",
                             verortung_quelle="Koordinate von allgaeu.de")
            for ziel, teile in gruppen.items():
                einzel = [zf.meldung_allgaeu_de(q, agd.get("abgerufen_am")) for q, _s, _g in teile]
                if ziel.startswith("_neu_"):
                    q, strecke, gebiete = teile[0]
                    if not gebiete or q["name"].lower().startswith(zubringer):
                        continue
                    if len(teile) > 1:  # nur je Technik getrennt gemeldet -> eine Loipe
                        q = {**q, "id": min(t[0]["id"] for t in teile), "name": " ".join(w for w in q["name"].split() if geo.normiere(w) not in zf._TECHNIK_WORTE),
                             "skating": any(t[0].get("skating") for t in teile),
                             "klassisch": any(t[0].get("klassisch") for t in teile)}
                        strecke = next((t[1] for t in teile if t[1]), None)
                    lid = neue_agd_loipe(q, strecke, gebiete[0])
                    meldungen[lid].append(zf.technik_kombiniert(einzel) if len(einzel) > 1 else einzel[0])
                    for t in teile:
                        self._allgaeu_ziel[t[0]["id"]] = lid
                    zuordnung_info.setdefault(lid, []).append("allgaeu.de: " + ", ".join(t[0]["name"] for t in teile))
                elif len(teile) == 1:
                    q = teile[0][0]
                    meldungen.setdefault(ziel, []).append(einzel[0])
                    self._allgaeu_ziel[q["id"]] = ziel
                    zuordnung_info.setdefault(ziel, []).append(f"allgaeu.de: {q['name']}")
                    l = hat.get(ziel)
                    if l is not None:
                        l.setdefault("links", []).append(
                            {"text": "allgaeu.de", "url": ad.DETAIL_URL.format(slug=q.get("slug") or "")}
                        )
                        verbessere_lage(l, q, teile[0][1])
                else:
                    # Varianten derselben Loipe (nur je Technik getrennt) zusammenfassen
                    ziel_l = hat.get(ziel) or {}
                    gkey = ziel_l.get("gebiet")
                    untergruppen: dict[str, list] = {}
                    for t, m in zip(teile, einzel):
                        untergruppen.setdefault(zf.technik_basis(t[0]["name"]), []).append((t, m))
                    zname = zf.technik_basis(ziel_l.get("name") or "")
                    haupt = max(
                        untergruppen,
                        key=lambda b: max(geo.namens_aehnlichkeit(zname, b), geo.namens_aehnlichkeit(b, zname))
                        - 0.01 * len(b),
                    )
                    for basis, glieder in untergruppen.items():
                        kombi = zf.technik_kombiniert([m for _t, m in glieder]) if len(glieder) > 1 else glieder[0][1]
                        namen = ", ".join(t[0]["name"] for t, _m in glieder)
                        if basis == haupt or len(untergruppen) == 1:
                            meldungen.setdefault(ziel, []).append(kombi)
                            for (q, _s, _g), _m in glieder:
                                self._allgaeu_ziel[q["id"]] = ziel
                            zuordnung_info.setdefault(ziel, []).append(f"allgaeu.de: {namen}")
                            continue
                        (q, strecke, _g), _m = glieder[0]
                        if q["name"].lower().startswith(zubringer) or not gkey:
                            continue
                        if len(glieder) > 1:
                            q = {**q, "name": " ".join(w for w in q["name"].split() if geo.normiere(w) not in zf._TECHNIK_WORTE),
                                 "skating": any(t[0].get("skating") for t, _m in glieder),
                                 "klassisch": any(t[0].get("klassisch") for t, _m in glieder)}
                            strecke = next((t[1] for t, _m in glieder if t[1]), None)
                        lid = neue_agd_loipe(q, strecke, gkey)
                        meldungen[lid].append(kombi)
                        for (qq, _s, _g), _m in glieder:
                            self._allgaeu_ziel[qq["id"]] = lid
                        zuordnung_info.setdefault(lid, []).append(f"allgaeu.de: {namen}")

            # Quellenangabe Outdooractive auch bei zugeordneten (bestehenden) Loipen
            nach_id = {l["id"]: l for l in alle + neue}
            for q in agd["loipen"]:
                tour = ad.outdooractive_tour(q.get("gpx"))
                ziel_l = nach_id.get(self._allgaeu_ziel.get(q["id"]))
                if tour and ziel_l is not None:
                    links = ziel_l.setdefault("links", [])
                    if all(x["url"] != tour for x in links):
                        links.append({"text": "Strecke: Outdooractive", "url": tour})

        # allgaeu.de-Touren (Outdooractive): nur Verlauf + Links, kein Status
        self._touren_ziel = {}
        touren = (self.daten.get("touren") or {}).get("liste", [])
        if touren:
            schon_oa = {
                m.group(1)
                for q in (agd.get("loipen") or [])
                for m in [re.search(r"i=(\d+)", q.get("gpx") or "")]
                if m
            }
            pos = {k: (g["lat"], g["lon"]) for k, g in self.daten["gebiete"].items() if g.get("lat") is not None}
            t_liste = []
            for t in touren:
                if t["oa_id"] in schon_oa or t.get("lat") is None:
                    continue
                ort, name = at.ort_und_name(t["name"])
                nah = sorted((geo.entfernung_km(t["lat"], t["lon"], p_[0], p_[1]), k) for k, p_ in pos.items())
                strecke = (self.geometrie.get("touren", {}).get(t["oa_id"]) or {}).get("c") or None
                t_liste.append((t, {
                    "key": t["oa_id"], "name": name, "km": t.get("laenge_km"),
                    "gebiete": [k for d, k in nah[:3] if d <= 12],
                    "punkte": strecke or [[t["lat"], t["lon"]]],
                }))
            ziel_km = [{**l, "km": max(l.get("skating_km") or 0, l.get("klassisch_km") or 0) or None} for l in alle + neue]
            zuo = zf.zuordnen([x[1] for x in t_liste], ziel_km, self.zuordnung_korrekturen, "allgaeu_touren")
            nach_id = {l["id"]: l for l in alle + neue}
            belegt: set[str] = set()
            for t, ql in t_liste:
                lid = zuo.get(t["oa_id"])
                ziel_l = nach_id.get(lid)
                if ziel_l is None or lid in belegt:
                    continue  # nicht eindeutig zuordenbar: Verlauf erscheint ohne Loipe
                belegt.add(lid)
                self._touren_ziel[t["oa_id"]] = lid
                links = ziel_l.setdefault("links", [])
                for text, url in (("Tour auf allgaeu.de", t["url"]), ("Strecke: Outdooractive", f"https://www.outdooractive.com/de/r/{t['oa_id']}")):
                    if all(x["url"] != url for x in links):
                        links.append({"text": text, "url": url})
                zuordnung_info.setdefault(lid, []).append(f"Verlauf: allgaeu.de-Tour „{t['name']}“ (Outdooractive {t['oa_id']})")
                self._info_setzen(ziel_l, t)
                if ziel_l.get("genau") in ("ortsmitte", "ortsteil", None):
                    ziel_l.update(lat=t["lat"], lon=t["lon"], genau="startpunkt",
                                  verortung_quelle="Startpunkt der Tour auf allgaeu.de")

        nach_id = {l["id"]: l for l in alle + neue}
        # Parkgebühr laut allgaeu.de an die zugeordnete Loipe hängen
        for q in (self.daten.get("quell_daten", {}).get("allgaeu_de", {}) or {}).get("loipen", []):
            ziel = nach_id.get(getattr(self, "_allgaeu_ziel", {}).get(q["id"]))
            if ziel is not None and q.get("parkgebuehr") is not None:
                ziel["parkgebuehr"] = q["parkgebuehr"]
        for lid, z in (getattr(self, "oa_zuordnung", {}) or {}).items():
            ziel_l = nach_id.get(lid)
            if ziel_l is None:
                continue
            url = f"https://www.outdooractive.com/de/r/{z['oa']}"
            tour = {str(t["oa_id"]): t for t in (self.daten.get("touren") or {}).get("liste", [])}.get(str(z["oa"]))
            if tour:
                self._info_setzen(ziel_l, tour)
            ot = (self.daten.get("oa_texte") or {}).get(str(z["oa"])) or {}
            if not ziel_l.get("info_quelle") and (ot.get("kurz") or ot.get("weg")):
                ziel_l["info_quelle"] = {"beschreibung": "\n\n".join(x for x in (ot.get("kurz"), ot.get("weg")) if x),
                                         "anfahrt": None, "parken": None, "quelle": "Outdooractive",
                                         "url": url, "tour": z.get("name"), "autor": z.get("autor")}
            links = ziel_l.setdefault("links", [])
            community = z.get("stufe") == "community"
            if all(x["url"] != url for x in links):
                links.append({"text": f"Strecke: Outdooractive ({'Community' if community else z.get('autor') or 'offiziell'})", "url": url})
            zuordnung_info.setdefault(lid, []).append(
                f"Verlauf: Outdooractive-Tour „{z.get('name')}“ von {z.get('autor') or '?'}" + (" (Community-Tour)" if community else "")
            )

        # Benannte OSM-Strecken ohne Loipe: als eigene Loipe (nur Verlauf, keine Meldung)
        neue.extend(self._osm_loipen(alle + neue, meldungen))
        alle.extend(neue)
        # recherchierte Startpunkte gelten auch für Loipen, die nur in anderen Quellen stehen
        for l in alle:
            k = self.korrekturen.get(l["id"])
            if k and k.get("lat") is not None and l["herkunft"] != "loipen_allgaeu":
                if l.get("genau") in ("ortsmitte", "ortsteil", None) or k.get("vorrang"):
                    l.update(lat=k["lat"], lon=k["lon"], genau=k.get("genau", "recherchiert"),
                             verortung_quelle=k.get("quelle"))
                    if k.get("ort"):
                        l["ort"] = k["ort"]
        heim = (self.hass.config.latitude, self.hass.config.longitude)
        loipen_aus: dict[str, dict] = {}
        for l in alle:
            if l["id"] in (getattr(self, "spuren", None) or {}).get("loipen", {}):
                l = dict(l)  # Quelldaten unverändert lassen – ohne eigene Spur gelten sie wieder
                self._eigene_daten_anwenden(l)
            erg = zf.zusammenfuehren(meldungen.get(l["id"], []), jetzt)
            hat_sk = bool(l.get("skating_km") or l.get("hat_skating")) or bool(l.get("technik_unbekannt"))
            hat_kl = bool(l.get("klassisch_km") or l.get("hat_klassisch")) or bool(l.get("technik_unbekannt"))
            st = zf.status_schluessel(erg, hat_sk, hat_kl)
            loipen_aus[l["id"]] = {
                **l,
                "status": st,
                "status_text": STATUS_TEXT[st] + zf.teil_zusatz(erg, st),
                "teilweise": bool(erg.get("teilweise")),
                "km_praepariert": erg.get("km_praepariert"),
                "frische": erg["frische"],
                "alter_h": round(erg["alter_h"], 1) if erg["alter_h"] is not None else None,
                "vertrauen": erg["vertrauen"],
                "widerspruch": erg["widerspruch"],
                "entscheidende_quelle": erg["quelle"],
                "zuletzt_gespurt": erg.get("zuletzt_gespurt"),
                "skating_gespurt": {"gespurt": True, "nicht": False}.get(erg["skating"]),
                "klassisch_gespurt": {"gespurt": True, "nicht": False}.get(erg["klassisch"]),
                "meldungen": [
                    {k: v for k, v in m.items() if k not in ("rang",)} for m in erg["meldungen"]
                ],
                "weitere_quellen": zuordnung_info.get(l["id"], []),
                "genau_text": GENAUIGKEIT_TEXT.get(l.get("genau", "ortsmitte"), ""),
                "entfernung_km": round(geo.entfernung_km(heim[0], heim[1], l["lat"], l["lon"]), 1)
                if l.get("lat") is not None
                else None,
                "favorit": l["id"] in self.daten["favoriten"],
                "fahrzeit_min": (self.daten.get("fahrzeiten", {}).get(l["id"]) or {}).get("min"),
                "fahr_km": (self.daten.get("fahrzeiten", {}).get(l["id"]) or {}).get("km"),
            }

        gebiete_aus: dict[str, dict] = {}
        for gkey in self.daten["gebiete"]:
            liste = [x for x in loipen_aus.values() if x["gebiet"] == gkey]
            rang = {"skating_gespurt": 0, "nur_klassisch": 1, "nicht_gespurt": 2, "unbekannt": 3, "keine_meldung": 4}
            bester = min((x["status"] for x in liste), key=lambda s: rang[s], default="keine_meldung")
            alter = [x["alter_h"] for x in liste if x["alter_h"] is not None]
            min_alter = min(alter) if alter else None
            gebiete_aus[gkey] = {
                "status": bester,
                "status_text": STATUS_TEXT[bester],
                "alter_h": min_alter,
                "frische": zf.frische_stufe(min_alter),
                "vertrauen": max((x["vertrauen"] for x in liste), default=0.0),
                "widerspruch": any(x["widerspruch"] for x in liste),
                "skating_km_gespurt": round(sum((x.get("skating_km") or 0) for x in liste if x["skating_gespurt"] is True), 1),
                "klassisch_km_gespurt": round(sum((x.get("klassisch_km") or 0) for x in liste if x["klassisch_gespurt"] is True), 1),
                "quellen": sorted({m["quelle"] for x in liste for m in x["meldungen"]}),
            }
        wetter_g = (self.daten.get("wetter") or {}).get("gebiete", {})
        for l in loipen_aus.values():
            l["empfehlung"] = empfehlung.bewerten(l, wetter_g.get(l["gebiet"]))
        self.auswertung = {"loipen": loipen_aus, "gebiete": gebiete_aus}

    def empfehlungen(self, anzahl: int = 10) -> list[dict]:
        """Beste Loipen für heute (nur mit echter Spur-Meldung zuerst)."""
        liste = sorted(
            (getattr(self, "auswertung", {}).get("loipen") or {}).values(),
            key=lambda l: -(l.get("empfehlung") or {}).get("punkte", 0),
        )
        return [
            {
                "id": l["id"],
                "titel": l["titel"],
                "punkte": l["empfehlung"]["punkte"],
                "stufe": l["empfehlung"]["stufe_text"],
                "status": l["status_text"],
                "skating_km": l.get("skating_km"),
                "entfernung_km": l.get("entfernung_km"),
                "gemeldet": l.get("alter_h"),
                "gruende": l["empfehlung"]["gruende"],
            }
            for l in liste[:anzahl]
            if (l.get("empfehlung") or {}).get("punkte", 0) > 0
        ]

    def schnee_ausblick(self, max_km: float = 60, anzahl: int = 8) -> list[dict]:
        """Gebiete (bis max_km Luftlinie), in denen in den nächsten Tagen nennenswert Schnee kommt."""
        erg = []
        for k, w in ((self.daten.get("wetter") or {}).get("gebiete") or {}).items():
            g = self.daten["gebiete"].get(k, {})
            d = g.get("entfernung_km")
            if d is None or d > max_km:
                continue
            tage = [p for p in w.get("prognose", []) if p["tag"] != "heute" and (p.get("schnee_cm") or 0) >= 3]
            if not tage:
                continue
            summe = round(sum(p["schnee_cm"] for p in tage))
            erg.append({
                "gebiet": g.get("name", k),
                "entfernung_km": d,
                "schnee_cm": summe,
                "tage": ", ".join(f"{p['tag']} {p['schnee_cm']:.0f} cm" for p in tage),
                "schneehoehe_jetzt_cm": w.get("schneehoehe_cm"),
            })
        return sorted(erg, key=lambda x: -x["schnee_cm"])[:anzahl]

    def gebiet_status(self, key: str) -> dict[str, Any]:
        a = getattr(self, "auswertung", {}).get("gebiete", {}).get(key)
        m = self.daten["meldungen"].get(key, {}).get(QUELLE_LA)
        if not a:
            st = bewertung.status(m, self._jetzt_lokal())
            st["status_text"] = STATUS_TEXT[st["status"]]
            st.update({"meldung": m, "quelle": QUELLE_LA if m else None, "skating_km_gespurt": None,
                       "klassisch_km_gespurt": None, "vertrauen": 0.0, "widerspruch": False, "quellen": []})
            return st
        return {**a, "meldung": m, "quelle": QUELLE_LA if m else None}

    def api_daten(self) -> dict[str, Any]:
        """Alle Daten für die Kartenansicht (ohne Geometrie)."""
        if not getattr(self, "auswertung", None):
            self._auswerten()
        gebiete = {}
        for key, g in self.daten["gebiete"].items():
            st = self.gebiet_status(key)
            m = st["meldung"] or {}
            liste = [x for x in self.auswertung["loipen"].values() if x["gebiet"] == key]
            gebiete[key] = {
                **{k: v for k, v in g.items() if k != "geo_versuche"},
                "status": st["status"],
                "status_text": st["status_text"],
                "frische": st["frische"],
                "alter_h": round(st["alter_h"], 1) if st.get("alter_h") is not None else None,
                "vertrauen": st.get("vertrauen"),
                "widerspruch": st.get("widerspruch"),
                "quellen": st.get("quellen"),
                "meldung": dict(m),
                "quelle": QUELLEN_INFO.get(QUELLE_LA) if m else None,
                "favorit": key in self.daten["favoriten"],
                "skating_km_gesamt": round(sum((l.get("skating_km") or 0) for l in liste), 1),
                "klassisch_km_gesamt": round(sum((l.get("klassisch_km") or 0) for l in liste), 1),
                "skating_km_gespurt": st.get("skating_km_gespurt"),
                "klassisch_km_gespurt": st.get("klassisch_km_gespurt"),
                "wetter": (self.daten.get("wetter") or {}).get("gebiete", {}).get(key),
                "wachs": wx.tipp((self.daten.get("wetter") or {}).get("gebiete", {}).get(key)),
                "webcams": getattr(self, "webcams", {}).get(key, []),
                "praktisch": pk.fuer_gebiet(g, (getattr(self, "praktisch", {}) or {}).get(key)),
            }
        hoehen = self.loipen_hoehen()
        return {
            "stand": dt_util.utcnow().isoformat(),
            "laeuft": self.laeuft,
            "loipen": [{**l, "hoehe": hoehen.get(l["id"]),
                        "sonne": ((getattr(self, "sonne", None) or {}).get("loipen", {}).get(l["id"]) or {}).get("e")}
                       for l in self.auswertung["loipen"].values()],
            "heim": {"lat": self.hass.config.latitude, "lon": self.hass.config.longitude},
            "gebiete": gebiete,
            "quellen": self.daten["quellen"],
            "quellen_namen": {k: v["name"] for k, v in zf.QUELLEN.items()},
            "geometrie_stand": self.geometrie.get("abgerufen_am"),
            "wetter_stand": (self.daten.get("wetter") or {}).get("abgerufen_am"),
            "wetter_namensnennung": wt.NAMENSNENNUNG,
            "hoehen_namensnennung": hh.NAMENSNENNUNG,
            "fahrzeit_namensnennung": fz.NAMENSNENNUNG,
        }

    _OSM_STUECK = ("brücke", "bruecke", "anstieg", "zubringer", "zufahrt", "abzweig", "übungs", "uebungs", "weg ", "parkplatz")

    def _osm_loipen(self, bekannt: list[dict], meldungen: dict) -> list[dict]:
        """Benannte, keiner Loipe zugeordnete OSM-Abschnitte je Gebiet und Name zu eigenen Loipen bündeln.

        Ohne Meldung (Status „keine Meldung“), Startpunkt am längsten Abschnitt. Kurze Stücke
        (< 1,5 km) und Namen, die zu einer vorhandenen Loipe im Gebiet passen, bleiben weg.
        """
        gruppen: dict[tuple[str, str], list[dict]] = {}
        for w in self.geometrie.get("wege", []):
            name = (w.get("n") or "").strip()
            if w.get("lp") or not w.get("gb") or not name or len(w.get("c") or []) < 2:
                continue
            if any(x in (name.lower() + " ") for x in self._OSM_STUECK):
                continue
            gruppen.setdefault((w["gb"], geo.normiere(name)), []).append(w)
        nach_gebiet: dict[str, list[dict]] = {}
        for l in bekannt:
            nach_gebiet.setdefault(l["gebiet"], []).append(l)
        # Punkte aller schon zugeordneten Verläufe (grob gerastert ~100 m) – zum Erkennen von Doppelungen
        belegt: set[tuple[int, int]] = set()
        self._osm_ziel = {}  # vorherige OSM-Loipen nicht als „bekannt“ zählen
        for w in self.geometrie_daten():  # OSM + Loipenportal + Outdooractive + allgaeu.de
            if w.get("lp") and not str(w["lp"]).startswith("osm__"):
                for pkt in w.get("c") or []:
                    belegt.add((round(pkt[0] * 1000), round(pkt[1] * 700)))

        def auf_bekannter_loipe(teile: list[dict]) -> bool:
            pkte = [p for w in teile for p in w["c"]]
            treffer = 0
            for la_, lo in pkte:
                r, s_ = round(la_ * 1000), round(lo * 700)
                if any((r + dr, s_ + ds) in belegt for dr in (-1, 0, 1) for ds in (-1, 0, 1)):
                    treffer += 1
            return treffer >= 0.5 * len(pkte)

        self._osm_ziel = {}
        neu = []
        for (gb, norm), teile in gruppen.items():
            laenge = sum(
                sum(geo.entfernung_km(a[0], a[1], b[0], b[1]) for a, b in zip(w["c"], w["c"][1:])) for w in teile
            )
            if laenge < 1.5:
                continue
            name = teile[0]["n"].strip()
            if any(max(geo.namens_aehnlichkeit(l["name"], name), geo.namens_aehnlichkeit(name, l["name"])) >= 0.75
                   for l in nach_gebiet.get(gb, [])):
                continue
            if auf_bekannter_loipe(teile):
                continue
            g = self.daten["gebiete"].get(gb, {})
            lid = f"osm__{gb}_{la.slug(name)}"
            if lid in meldungen:
                continue
            laengster = max(teile, key=lambda w: len(w["c"]))
            technik = {x for w in teile for x in (w.get("g") or "").split("+") if x}
            km = round(laenge, 1)
            neu.append({
                "id": lid, "gebiet": gb, "herkunft": "osm",
                "name": name, "kurzname": name, "ort": g.get("name"),
                "titel": name,
                "beschreibung": "Nur als Verlauf in OpenStreetMap eingetragen – keine Loipenmeldung, Status unbekannt.",
                "startpunkt": None,
                "skating_km": km if ("skating" in technik or not technik) else None,
                "klassisch_km": km if ("classic" in technik or not technik) else None,
                "technik_unbekannt": not technik,
                "lat": laengster["c"][0][0], "lon": laengster["c"][0][1], "genau": "strecke",
                "verortung_quelle": "OpenStreetMap-Verlauf", "osm_abschnitte": len(teile),
                "links": [],
            })
            meldungen[lid] = []
            for w in teile:
                self._osm_ziel[w["id"]] = lid
        return neu

    def geometrie_daten(self) -> list[dict]:
        """OSM-Abschnitte plus offizielle Loipenportal-Verläufe (mit Loipenzuordnung)."""
        osm_ziel = getattr(self, "_osm_ziel", {}) or {}
        wege = [{**w, "lp": osm_ziel[w["id"]]} if not w.get("lp") and w.get("id") in osm_ziel else w
                for w in self.geometrie.get("wege", [])]
        portal = self.geometrie.get("portal", {})
        if portal and getattr(self, "auswertung", None):
            # sid -> Loipen-ID aus der letzten Auswertung
            sid_ziel = {}
            for lid, l in self.auswertung["loipen"].items():
                if lid.startswith("loipenportal__"):
                    sid_ziel[lid.split("__", 1)[1]] = lid
            for q in self.daten.get("quell_daten", {}).get("loipenportal", {}).get("loipen", []):
                ziel = sid_ziel.get(q["sid"])
                if not ziel:
                    for lid, l in self.auswertung["loipen"].items():
                        if any(w == f"Loipenportal: {q['name']}" for w in l.get("weitere_quellen", [])):
                            ziel = lid
                            break
                pkt = portal.get(q["sid"])
                if not pkt:
                    continue
                technik = "+".join(t for t, an in (("classic", q["klassisch"]), ("skating", q["skating"])) if an)
                wege.append({"id": f"lp{q['sid']}", "n": q["name"], "g": technik or None, "c": pkt,
                             "lp": ziel, "q": "loipenportal"})
        touren_ziel = getattr(self, "_touren_ziel", {})
        for t in (self.daten.get("touren") or {}).get("liste", []):
            e = self.geometrie.get("touren", {}).get(t["oa_id"])
            if not e or not e.get("c"):
                continue
            technik = "+".join(x for x, an in (("classic", t.get("klassisch")), ("skating", t.get("skating"))) if an)
            wege.append({"id": f"oa{t['oa_id']}", "n": t["name"], "g": technik or None, "c": e["c"],
                         "lp": touren_ziel.get(t["oa_id"]), "q": "outdooractive",
                         "u": f"https://www.outdooractive.com/de/r/{t['oa_id']}"})
        schon_ids = {w["id"] for w in wege}
        for lid, z in (getattr(self, "oa_zuordnung", {}) or {}).items():
            oa = str(z["oa"])
            e = self.geometrie.get("touren", {}).get(oa)
            if not e or not e.get("c") or f"oa{oa}" in schon_ids:
                continue
            community = z.get("stufe") == "community"
            # Sicherheitsprüfung: Strecke muss in der Nähe des Loipenstarts liegen
            l = (getattr(self, "auswertung", {}).get("loipen") or {}).get(lid) or {}
            if l.get("lat") is not None and l.get("genau") not in ("ortsmitte", None):
                naechst = min(geo.entfernung_km(l["lat"], l["lon"], p_[0], p_[1]) for p_ in e["c"])
                if naechst > 3:
                    _LOGGER.info("Outdooractive %s liegt %.1f km von %s entfernt – nicht zugeordnet", oa, naechst, lid)
                    lid = None
            wege.append({"id": f"oa{oa}", "n": z.get("name"), "g": None, "c": e["c"], "lp": lid,
                         "q": "outdooractive_community" if community else "outdooractive",
                         "u": f"https://www.outdooractive.com/de/r/{oa}"})
        agd_geo = self.geometrie.get("allgaeu", {})
        if agd_geo:
            ziele = getattr(self, "_allgaeu_ziel", {})
            namen = {q["id"]: q for q in self.daten.get("quell_daten", {}).get("allgaeu_de", {}).get("loipen", [])}
            for pid, eintrag in agd_geo.items():
                q = namen.get(pid)
                if not q or not eintrag.get("c"):
                    continue
                technik = "+".join(t for t, an in (("classic", q.get("klassisch")), ("skating", q.get("skating"))) if an)
                wege.append({"id": f"ad{pid}", "n": q["name"], "g": technik or None, "c": eintrag["c"],
                             "lp": ziele.get(pid), "q": q.get("gpx_quelle") or "allgaeu_de",
                             "u": ad.outdooractive_tour(q.get("gpx"))})
        eigene = {lid: self.spur_aktiv(lid) for lid in (getattr(self, "spuren", None) or {}).get("loipen", {})}
        eigene = {lid: e for lid, e in eigene.items() if e}
        if eigene:
            wege = [w for w in wege if w.get("lp") not in eigene]
            for lid, e in eigene.items():
                wege.append({"id": f"ei{lid}", "n": e.get("titel") or "Eigene Spur", "g": None, "c": e["c"],
                             "lp": lid, "q": "eigene"})
        loipen_a = (getattr(self, "auswertung", None) or {}).get("loipen") or {}
        for w in wege:  # eigene Technik-Angabe bestimmt die Strichart
            t = self.technik_eigen(w.get("lp")) if w.get("lp") else None
            if not t and w.get("q") == "eigene" and w["lp"] in loipen_a:
                la_ = loipen_a[w["lp"]]
                t = {"skating": bool(la_.get("skating_km") or la_.get("hat_skating")),
                     "klassisch": bool(la_.get("klassisch_km") or la_.get("hat_klassisch"))}
            if t:
                w["g"] = "+".join(x for x, an in (("classic", t.get("klassisch")), ("skating", t.get("skating"))) if an) or None
        return wege
