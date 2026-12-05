"""Knöpfe für manuelle Aktualisierung."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import LanglaufConfigEntry
from .const import DOMAIN
from .sensor import _geraet


async def async_setup_entry(
    hass: HomeAssistant,
    entry: LanglaufConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    c = entry.runtime_data
    async_add_entities(
        [
            _Knopf(hass, "aktualisieren", "Loipenstatus jetzt abrufen", "mdi:refresh",
                   c.async_status_aktualisieren),
            _Knopf(hass, "geometrie", "Loipenverläufe (OSM) neu laden", "mdi:map-search",
                   c.async_geometrie_aktualisieren),
        ]
    )


class _Knopf(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(self, hass, schluessel, name, icon, aktion) -> None:
        self.hass = hass
        self._attr_unique_id = f"{DOMAIN}_knopf_{schluessel}"
        self._attr_name = name
        self._attr_icon = icon
        self._attr_device_info = _geraet()
        self._aktion = aktion

    async def async_press(self) -> None:
        self.hass.async_create_background_task(self._aktion(), f"{DOMAIN}_{self.unique_id}")
