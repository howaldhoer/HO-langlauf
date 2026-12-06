"""Langlauf Allgäu – Loipen, Status und Karte für Home Assistant."""

from __future__ import annotations

import logging
from pathlib import Path

import voluptuous as vol

from homeassistant.components.frontend import add_extra_js_url
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.event import async_track_time_change
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .api import LanglaufDatenView, LanglaufGeometrieView, LanglaufSpurView, LanglaufTagebuchView
from .const import DOMAIN, STATUS_MINUTE, STATUS_STUNDEN, VERSION
from .coordinator import LanglaufCoordinator

_LOGGER = logging.getLogger(__name__)

PLATFORMS = [Platform.SENSOR, Platform.BUTTON]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

STATIC_URL = f"/{DOMAIN}_static"
KARTE_JS = f"{STATIC_URL}/langlauf-karte-card.js?v={VERSION}"

type LanglaufConfigEntry = ConfigEntry[LanglaufCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Frontend-Datei, API und Dienste einmalig registrieren."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), False)]
    )
    add_extra_js_url(hass, KARTE_JS)
    hass.http.register_view(LanglaufDatenView())
    hass.http.register_view(LanglaufGeometrieView())
    hass.http.register_view(LanglaufSpurView())
    hass.http.register_view(LanglaufTagebuchView())

    def _coordinator() -> LanglaufCoordinator:
        eintraege = hass.config_entries.async_loaded_entries(DOMAIN)
        if not eintraege:
            raise ServiceValidationError("Langlauf Allgäu ist nicht eingerichtet")
        return eintraege[0].runtime_data

    async def _aktualisieren(call: ServiceCall) -> None:
        hass.async_create_background_task(
            _coordinator().async_status_aktualisieren(), f"{DOMAIN}_status"
        )

    async def _geometrie(call: ServiceCall) -> None:
        hass.async_create_background_task(
            _coordinator().async_geometrie_aktualisieren(), f"{DOMAIN}_geometrie"
        )

    async def _favorit(call: ServiceCall) -> None:
        coordinator = _coordinator()
        gebiet = call.data["gebiet"]
        loipen_ids = {
            coordinator.loipen_id(g, l)
            for g, liste in coordinator.daten["loipen"].items()
            for l in liste
        }
        if gebiet not in coordinator.daten["gebiete"] and gebiet not in loipen_ids:
            raise ServiceValidationError(f"Unbekanntes Gebiet bzw. unbekannte Loipe: {gebiet}")
        await coordinator.async_favorit_setzen(gebiet, call.data["favorit"])

    async def _verlauf(call: ServiceCall) -> None:
        coordinator = _coordinator()
        lid = call.data["loipe"]
        if lid not in coordinator.verortung:
            raise ServiceValidationError(f"Unbekannte Loipe: {lid}")
        await coordinator.async_verlauf_antwort(lid, call.data["antwort"], call.data["wege"])

    hass.services.async_register(
        DOMAIN,
        "verlauf_bestaetigen",
        _verlauf,
        schema=vol.Schema(
            {
                vol.Required("loipe"): cv.string,
                vol.Required("antwort"): cv.boolean,
                vol.Required("wege"): vol.All(cv.ensure_list, [vol.Coerce(str)]),
            }
        ),
    )
    hass.services.async_register(DOMAIN, "aktualisieren", _aktualisieren)
    hass.services.async_register(DOMAIN, "geometrie_aktualisieren", _geometrie)
    hass.services.async_register(
        DOMAIN,
        "favorit_setzen",
        _favorit,
        schema=vol.Schema({vol.Required("gebiet"): cv.string, vol.Required("favorit"): cv.boolean}),
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: LanglaufConfigEntry) -> bool:
    coordinator = LanglaufCoordinator(hass, entry)
    await coordinator.async_laden()
    entry.runtime_data = coordinator

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _planmaessig(_now) -> None:
        await coordinator.async_status_aktualisieren()
        if coordinator.geometrie_faellig():
            await coordinator.async_geometrie_aktualisieren()
        if coordinator.touren_faellig():
            hass.async_create_background_task(coordinator.async_touren_aktualisieren(), f"{DOMAIN}_touren")
        await coordinator.async_hoehen_aktualisieren()  # nur neue/geänderte Strecken
        await coordinator.async_sonne_aktualisieren()  # nur neue/geänderte Loipen

    entry.async_on_unload(
        async_track_time_change(
            hass, _planmaessig, hour=list(STATUS_STUNDEN), minute=STATUS_MINUTE, second=0
        )
    )

    async def _uhren(_now) -> None:
        await coordinator.async_uhren_sync()

    # Uhren (intervals.icu) stündlich abfragen – nur Langlauf, nur Tagebuch
    entry.async_on_unload(async_track_time_change(hass, _uhren, minute=40, second=0))

    async def _wetter(_now) -> None:
        await coordinator.async_wetter_aktualisieren()

    # Wetter alle 3 Stunden (Open-Meteo, eine Anfrage für alle Gebiete)
    entry.async_on_unload(
        async_track_time_change(hass, _wetter, hour=list(range(0, 24, 3)), minute=20, second=0)
    )

    async def _start() -> None:
        # Beim Start nur abrufen, wenn der letzte Erfolg länger als 4 h her ist
        erfolg = coordinator.daten["quellen"].get("loipen_allgaeu", {}).get("letzter_erfolg")
        if not erfolg or (dt_util.utcnow() - dt_util.parse_datetime(erfolg)).total_seconds() > 4 * 3600:
            await coordinator.async_status_aktualisieren()
        if coordinator.geometrie_faellig():
            await coordinator.async_geometrie_aktualisieren()
        if coordinator.wetter_faellig():
            await coordinator.async_wetter_aktualisieren()
        if coordinator.touren_faellig():
            await coordinator.async_touren_aktualisieren()  # lädt danach auch die GPX-Strecken
        else:
            await coordinator.async_allgaeu_strecken()
        await coordinator.async_startpunkte()
        await coordinator.async_oa_texte()
        await coordinator.async_fahrzeiten()
        await coordinator.async_hoehen_aktualisieren()
        await coordinator.async_sonne_aktualisieren()

    entry.async_create_background_task(hass, _start(), f"{DOMAIN}_start")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: LanglaufConfigEntry) -> bool:
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
