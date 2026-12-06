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
GENAUIGKEIT_TEXT = {
    "recherchiert": "Startpunkt recherchiert",
    "startpunkt": "Startpunkt aus Loipenbeschreibung verortet (OSM/Nominatim)",
    "ortsteil": "Ortsteil aus der Startpunkt-Angabe verortet (ungefähr)",
    "strecke": "Streckenende aus OpenStreetMap (Namensabgleich)",
    "ortsmitte": "Startpunkt unbekannt – Ortsmitte (ungefähr)",
}
STARTPUNKT_VERSION = 2

QUELLEN_INFO = {
    QUELLE_LA: {"name": "loipen-allgaeu.de", "url": LA_BASE},
}


def _leer() -> dict[str, Any]:
    return {
        "gebiete": {}, "loipen": {}, "meldungen": {}, "favoriten": [], "quellen": {},
        "startpunkte": {},
    }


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
        self._sp_lock = asyncio.Lock()
        self.laeuft = False
        self.korrekturen: dict[str, dict] = {}
        self.verortung: dict[str, dict] = {}

    # ------------------------------------------------------------------ Laden
    async def async_laden(self) -> None:
        self.daten = (await self._store.async_load()) or _leer()
        for key, wert in _leer().items():
            self.daten.setdefault(key, wert)
        self.geometrie = (await self._geo_store.async_load()) or self.geometrie
        self.verlauf = (await self._verlauf_store.async_load()) or self.verlauf
        self.korrekturen = await self.hass.async_add_executor_job(self._korrekturen_lesen)
        await self._verorten()
        self.async_set_updated_data(self.daten)

    @staticmethod
    def _korrekturen_lesen() -> dict[str, dict]:
        datei = Path(__file__).parent / "daten" / "startpunkte.json"
        try:
            roh = json.loads(datei.read_text(encoding="utf-8"))
        except (OSError, ValueError) as err:
            _LOGGER.warning("startpunkte.json nicht lesbar: %s", err)
            return {}
        return {k: v for k, v in roh.items() if not k.startswith("_")}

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

        async def suche(abfrage: str, gebiet: dict) -> dict | None:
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
            if geo.entfernung_km(lat, lon, gebiet["lat"], gebiet["lon"]) > 15:
                return None
            return treffer

        for nr, (gkey, gebiet) in enumerate(list(self.daten["gebiete"].items())):
            if nr and nr % 8 == 0 and neu:
                # Zwischenstand sichern und anzeigen (erster Lauf dauert länger)
                await self._store.async_save(self.daten)
                await self._verorten()
                self.async_set_updated_data(self.daten)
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
                if gleich and (alt.get("v") == STARTPUNKT_VERSION or alt.get("lat") is not None):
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
                        treffer = await suche(abfrage, gebiet)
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
                    "quelle": k.get("quelle") or sp.get("treffer"),
                }
        self.verortung = verortung
        await self._geo_store.async_save(self.geometrie)

    @property
    def startpunktsuche_laeuft(self) -> bool:
        return self._sp_lock.locked()

    def genauigkeit_zaehlen(self) -> dict[str, int]:
        zaehler: dict[str, int] = {}
        for v in self.verortung.values():
            zaehler[v["genau"]] = zaehler.get(v["genau"], 0) + 1
        return zaehler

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
                "favorit": key in self.daten["favoriten"],
                "skating_km_gesamt": round(
                    sum((l.get("skating_km") or 0) for l in self.daten["loipen"].get(key, [])), 2
                ),
                "klassisch_km_gesamt": round(
                    sum((l.get("klassisch_km") or 0) for l in self.daten["loipen"].get(key, [])), 2
                ),
            }
        heim = (self.hass.config.latitude, self.hass.config.longitude)
        loipen = []
        for key, g in self.daten["gebiete"].items():
            st = self.gebiet_status(key)
            for loipe in self.daten["loipen"].get(key, []):
                lid = self.loipen_id(key, loipe)
                v = self.verortung.get(lid, {})
                lst = bewertung.loipen_status(loipe, st)
                loipen.append(
                    {
                        **loipe,
                        "id": lid,
                        "favorit": lid in self.daten["favoriten"],
                        "gebiet": key,
                        "titel": v.get("titel") or loipe["name"],
                        "ort": v.get("ort") or g["name"],
                        "kurzname": v.get("name") or loipe["name"],
                        "lat": v.get("lat"),
                        "lon": v.get("lon"),
                        "genau": v.get("genau", "ortsmitte"),
                        "genau_text": GENAUIGKEIT_TEXT[v.get("genau", "ortsmitte")],
                        "verortung_quelle": v.get("quelle"),
                        "osm_abschnitte": v.get("wege", 0),
                        "entfernung_km": round(geo.entfernung_km(heim[0], heim[1], v["lat"], v["lon"]), 1)
                        if v.get("lat") is not None
                        else None,
                        "status": lst,
                        "status_text": STATUS_TEXT[lst],
                    }
                )
        return {
            "stand": dt_util.utcnow().isoformat(),
            "laeuft": self.laeuft,
            "loipen": loipen,
            "heim": {"lat": self.hass.config.latitude, "lon": self.hass.config.longitude},
            "gebiete": gebiete,
            "quellen": self.daten["quellen"],
            "geometrie_stand": self.geometrie.get("abgerufen_am"),
        }
