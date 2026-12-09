"""Sensoren: je Gebiet die gespurten Skating-km plus Übersichtssensoren."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.util import dt as dt_util

from . import LanglaufConfigEntry
from .const import DOMAIN, FRISCHE_TEXT, ST_KEINE, ST_SKATING, ST_UNBEKANNT
from .coordinator import QUELLE_LA, LanglaufCoordinator


def _geraet() -> DeviceInfo:
    return DeviceInfo(
        identifiers={(DOMAIN, "langlauf_allgaeu")},
        name="Langlauf Allgäu",
        manufacturer="HO-langlauf",
        entry_type=DeviceEntryType.SERVICE,
        configuration_url="https://github.com/howaldhoer/HO-langlauf",
    )


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LanglaufConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    coordinator = entry.runtime_data
    bekannt: set[str] = set()

    async_add_entities(
        [
            SummeSensor(coordinator, "skating_km_gesamt", "Skating gespurt gesamt", "skating_km_gespurt"),
            SummeSensor(coordinator, "klassisch_km_gesamt", "Klassisch gespurt gesamt", "klassisch_km_gespurt"),
            GebieteMitSkatingSensor(coordinator),
            LetzteAktualisierungSensor(coordinator),
            NeuesteMeldungSensor(coordinator),
            EmpfehlungSensor(coordinator),
        ]
    )

    @callback
    def _neue_gebiete() -> None:
        neu = [k for k in coordinator.daten["gebiete"] if k not in bekannt]
        if not neu:
            return
        bekannt.update(neu)
        async_add_entities([GebietSensor(coordinator, k) for k in neu])

    _neue_gebiete()
    entry.async_on_unload(coordinator.async_add_listener(_neue_gebiete))


class _Basis(CoordinatorEntity[LanglaufCoordinator], SensorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator: LanglaufCoordinator, schluessel: str) -> None:
        super().__init__(coordinator)
        self._attr_unique_id = f"{DOMAIN}_{schluessel}"
        self._attr_device_info = _geraet()


class GebietSensor(_Basis):
    """Gespurte Skating-km eines Gebiets laut letzter offizieller Meldung."""

    _attr_native_unit_of_measurement = "km"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:ski-cross-country"
    _unrecorded_attributes = frozenset(
        {"url", "tourist_info", "loipen_info", "hoehe", "quelle", "gebiet_id", "lat_lon"}
    )

    def __init__(self, coordinator: LanglaufCoordinator, key: str) -> None:
        super().__init__(coordinator, f"gebiet_{key}")
        self._key = key
        self._attr_name = f"{coordinator.daten['gebiete'][key]['name']} Skating"

    @property
    def available(self) -> bool:
        return self._key in self.coordinator.daten["gebiete"]

    @property
    def native_value(self) -> float | None:
        st = self.coordinator.gebiet_status(self._key)
        # Unbekannt bzw. ohne Meldung: kein Wert statt einer irreführenden 0
        if st["status"] in (ST_UNBEKANNT, ST_KEINE):
            return None
        return st.get("skating_km_gespurt")

    def _wetter(self) -> dict[str, Any]:
        w = (self.coordinator.daten.get("wetter") or {}).get("gebiete", {}).get(self._key) or {}
        return {
            "temperatur": w.get("temperatur"),
            "schneehoehe_modell_cm": w.get("schneehoehe_cm"),
            "neuschnee_24h_cm": w.get("neuschnee_24h_cm"),
            "neuschnee_72h_cm": w.get("neuschnee_72h_cm"),
            "wetter_hinweise": w.get("hinweise") or [],
        }

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        g = self.coordinator.daten["gebiete"].get(self._key, {})
        st = self.coordinator.gebiet_status(self._key)
        m = st["meldung"] or {}
        return {
            "gebiet_id": self._key,
            "status": st["status"],
            "status_text": st["status_text"],
            "frische": FRISCHE_TEXT[st["frische"]],
            "gemeldet_am": m.get("gemeldet_am"),
            "klassisch_km_gespurt": st.get("klassisch_km_gespurt"),
            "vertrauen": st.get("vertrauen"),
            "widerspruch": st.get("widerspruch"),
            "quellen": st.get("quellen"),
            "km_gesamt": g.get("km_gesamt"),
            "schneehoehe_cm": m.get("schneehoehe_cm"),
            **self._wetter(),
            "hoehe": (
                None
                if not g.get("hoehe_min")
                else f"{g['hoehe_min']} m"
                if g.get("hoehe_max") in (None, g["hoehe_min"])
                else f"{g['hoehe_min']}–{g['hoehe_max']} m"
            ),
            "skating_km_gesamt": round(
                sum((l.get("skating_km") or 0) for l in self.coordinator.daten["loipen"].get(self._key, [])), 1
            ),
            "entfernung_km": g.get("entfernung_km"),
            "favorit": self._key in self.coordinator.daten["favoriten"],
            "quelle_schnee": "loipen-allgaeu.de" if m else None,
            "url": g.get("url"),
            "tourist_info": g.get("tourist_info"),
            "loipen_info": g.get("loipen_info"),
        }


class SummeSensor(_Basis):
    """Summe der gespurten km über alle Gebiete mit nicht veralteter Meldung."""

    _attr_native_unit_of_measurement = "km"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _attr_icon = "mdi:map-marker-path"

    def __init__(self, coordinator, schluessel, name, feld) -> None:
        super().__init__(coordinator, schluessel)
        self._attr_name = name
        self._feld = feld

    @property
    def native_value(self) -> float:
        summe = 0.0
        for key in self.coordinator.daten["gebiete"]:
            st = self.coordinator.gebiet_status(key)
            if st["frische"] in ("aktuell", "aelter"):
                summe += st.get(self._feld) or 0
        return round(summe, 1)


class GebieteMitSkatingSensor(_Basis):
    _attr_icon = "mdi:ski-cross-country"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = "Gebiete"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "gebiete_mit_skating")
        self._attr_name = "Gebiete mit Skating"

    @property
    def native_value(self) -> int:
        return sum(
            1
            for key in self.coordinator.daten["gebiete"]
            if self.coordinator.gebiet_status(key)["status"] == ST_SKATING
        )


class LetzteAktualisierungSensor(_Basis):
    """Zeitpunkt des letzten erfolgreichen Abrufs (technisch, nicht die Meldung!)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:cloud-download"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "letzter_abruf")
        self._attr_name = "Letzter erfolgreicher Abruf"

    @property
    def native_value(self) -> datetime | None:
        q = self.coordinator.daten["quellen"].get(QUELLE_LA, {})
        return dt_util.parse_datetime(q["letzter_erfolg"]) if q.get("letzter_erfolg") else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        q = self.coordinator.daten["quellen"]
        return {
            "abruf_laeuft": self.coordinator.laeuft,
            "fehler_loipen_allgaeu": q.get(QUELLE_LA, {}).get("fehler"),
            "letzter_versuch": q.get(QUELLE_LA, {}).get("letzter_versuch"),
            "osm_stand": q.get("osm", {}).get("letzter_erfolg"),
            "osm_abschnitte": q.get("osm", {}).get("anzahl_wege"),
            "osm_fehler": q.get("osm", {}).get("fehler"),
            "loipenportal_stand": q.get("loipenportal", {}).get("letzter_erfolg"),
            "loipenportal_fehler": q.get("loipenportal", {}).get("fehler"),
            "gpx_strecken": self.coordinator.gpx_statistik(),
            "allgaeu_touren_anzahl": q.get("allgaeu_touren", {}).get("anzahl"),
            "allgaeu_touren_fehler": q.get("allgaeu_touren", {}).get("fehler"),
            "touren_zugeordnet": len(getattr(self.coordinator, "_touren_ziel", {}) or {}),
            "wetter_stand": q.get("wetter", {}).get("letzter_erfolg"),
            "wetter_fehler": q.get("wetter", {}).get("fehler"),
            "allgaeu_de_stand": q.get("allgaeu_de", {}).get("letzter_erfolg"),
            "allgaeu_de_fehler": q.get("allgaeu_de", {}).get("fehler"),
            "allgaeu_de_anzahl": q.get("allgaeu_de", {}).get("anzahl"),
            "intermaps_stand": q.get("intermaps", {}).get("letzter_erfolg"),
            "intermaps_fehler": q.get("intermaps", {}).get("fehler"),
            "oberstdorf_stand": q.get("oberstdorf", {}).get("letzter_erfolg"),
            "oberstdorf_bericht": q.get("oberstdorf", {}).get("seitenstand"),
            "oberstdorf_fehler": q.get("oberstdorf", {}).get("fehler"),
            "startpunktsuche_laeuft": self.coordinator.startpunktsuche_laeuft,
            "startpunkte": self.coordinator.genauigkeit_zaehlen(),
        }


class NeuesteMeldungSensor(_Basis):
    """Jüngste offizielle Meldung über alle Gebiete (Aktualität der Inhalte)."""

    _attr_device_class = SensorDeviceClass.TIMESTAMP
    _attr_icon = "mdi:clipboard-text-clock"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "neueste_meldung")
        self._attr_name = "Neueste Loipenmeldung"

    @property
    def native_value(self) -> datetime | None:
        zeiten = [
            m[QUELLE_LA]["gemeldet_am"]
            for m in self.coordinator.daten["meldungen"].values()
            if m.get(QUELLE_LA, {}).get("gemeldet_am")
        ]
        if not zeiten:
            return None
        return datetime.fromisoformat(max(zeiten)).replace(tzinfo=dt_util.get_default_time_zone())


class EmpfehlungSensor(_Basis):
    """Beste Loipe für heute (Bewertung 0–100) mit Top-Liste als Attribut."""

    _attr_icon = "mdi:ski-cross-country"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "empfehlung_heute")
        self._attr_name = "Empfehlung heute"

    @property
    def native_value(self) -> str | None:
        top = self.coordinator.empfehlungen(1)
        if not top or top[0]["punkte"] < 30:
            return "Keine Empfehlung"
        return top[0]["titel"][:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        top = [t for t in self.coordinator.empfehlungen(10) if t["punkte"] >= 30]
        return {
            "punkte": top[0]["punkte"] if top else 0,
            "stufe": top[0]["stufe"] if top else None,
            "top": top,
            "anzahl_gut_oder_besser": sum(1 for t in top if t["punkte"] >= 50),
            "ausblick": self.coordinator.schnee_ausblick(),
        }
