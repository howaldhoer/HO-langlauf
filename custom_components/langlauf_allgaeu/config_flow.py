"""Einrichtung über die Oberfläche; Optionen: intervals.icu-Konten fürs Tagebuch."""

from __future__ import annotations

from typing import Any

from datetime import date

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import DOMAIN
from .quellen import intervals as iv


class LanglaufConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title="Langlauf Allgäu", data={})
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return LanglaufOptionsFlow()


def _saisonstart() -> str:
    heute = date.today()
    return f"{heute.year if heute.month >= 7 else heute.year - 1}-07-01"


class LanglaufOptionsFlow(OptionsFlow):
    """Uhren-Konten (über intervals.icu) hinzufügen oder entfernen."""

    def _konten(self) -> list[dict]:
        return list(self.config_entry.options.get("konten", []))

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menue = ["konto_neu"] + (["konto_weg"] if self._konten() else [])
        return self.async_show_menu(step_id="init", menu_options=menue,
                                    description_placeholders={"konten": ", ".join(k["name"] for k in self._konten()) or "keine"})

    async def async_step_konto_neu(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        fehler: dict[str, str] = {}
        if user_input is not None:
            schluessel = user_input["api_key"].strip()
            athlet = (user_input.get("athlet") or "0").strip()
            try:
                sitzung = async_get_clientsession(self.hass)
                async with sitzung.get(iv.liste_url(athlet), params={"oldest": date.today().isoformat()},
                                       auth=aiohttp.BasicAuth("API_KEY", schluessel),
                                       timeout=aiohttp.ClientTimeout(total=20)) as antwort:
                    if antwort.status in (401, 403):
                        fehler["base"] = "ungueltig"
                    elif antwort.status != 200:
                        fehler["base"] = "nicht_erreichbar"
            except aiohttp.ClientError:
                fehler["base"] = "nicht_erreichbar"
            if not fehler:
                konten = [k for k in self._konten() if k["name"] != user_input["name"].strip()]
                konten.append({"name": user_input["name"].strip(), "api_key": schluessel, "athlet": athlet,
                               "ab": user_input.get("ab") or _saisonstart()})
                return self.async_create_entry(data={**self.config_entry.options, "konten": konten})
        schema = vol.Schema({
            vol.Required("name", default=(user_input or {}).get("name", "")): str,
            vol.Required("api_key"): str,
            vol.Optional("athlet", default="0"): str,
            vol.Optional("ab", default=_saisonstart()): str,
        })
        return self.async_show_form(step_id="konto_neu", data_schema=schema, errors=fehler)

    async def async_step_konto_weg(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        namen = [k["name"] for k in self._konten()]
        if user_input is not None:
            konten = [k for k in self._konten() if k["name"] != user_input["name"]]
            return self.async_create_entry(data={**self.config_entry.options, "konten": konten})
        return self.async_show_form(step_id="konto_weg", data_schema=vol.Schema({vol.Required("name"): vol.In(namen)}))
