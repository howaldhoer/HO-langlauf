"""Authentifizierte HTTP-Schnittstelle für die Kartenansicht."""

from __future__ import annotations

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.helpers.http import KEY_HASS

from .const import DOMAIN


def _coordinator(request: web.Request):
    hass = request.app[KEY_HASS]
    eintraege = hass.config_entries.async_loaded_entries(DOMAIN)
    return eintraege[0].runtime_data if eintraege else None


class LanglaufDatenView(HomeAssistantView):
    """Gebiete, Loipen, Meldungen und Status (klein, ändert sich oft)."""

    url = f"/api/{DOMAIN}/daten"
    name = f"api:{DOMAIN}:daten"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        c = _coordinator(request)
        if c is None:
            return self.json_message("Nicht eingerichtet", 404)
        return self.json(c.api_daten())


class LanglaufGeometrieView(HomeAssistantView):
    """Loipenverläufe aus OpenStreetMap (groß, ändert sich selten)."""

    url = f"/api/{DOMAIN}/geometrie"
    name = f"api:{DOMAIN}:geometrie"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        c = _coordinator(request)
        if c is None:
            return self.json_message("Nicht eingerichtet", 404)
        return self.json(
            {
                "abgerufen_am": c.geometrie.get("abgerufen_am"),
                "lizenz": "© OpenStreetMap-Mitwirkende (ODbL); offizielle Verläufe: loipenportal.de (SIS)",
                "wege": c.geometrie_daten(),
            }
        )


class LanglaufSpurView(HomeAssistantView):
    """Eigene GPX-Spur für eine Loipe: Vorschau, Speichern, Entfernen."""

    url = f"/api/{DOMAIN}/spur"
    name = f"api:{DOMAIN}:spur"
    requires_auth = True

    async def post(self, request: web.Request) -> web.Response:
        c = _coordinator(request)
        if c is None:
            return self.json_message("Nicht eingerichtet", 404)
        try:
            daten = await request.json()
        except ValueError:
            return self.json_message("Ungültige Anfrage", 400)
        lid = str(daten.get("loipe") or "")
        aktion = daten.get("aktion")
        try:
            if aktion == "loeschen":
                await c.async_spur_loeschen(lid, daten.get("hochgeladen"))
                return self.json({"ok": True})
            if aktion == "notiz":
                await c.async_notiz_setzen(lid, daten.get("text"))
                return self.json({"ok": True})
            if aktion == "technik":
                await c.async_technik_setzen(lid, daten.get("skating"), daten.get("klassisch"))
                return self.json({"ok": True})
            text = daten.get("gpx") or ""
            if len(text) > 15_000_000:
                return self.json_message("Datei zu groß", 413)
            if aktion == "vorschau":
                return self.json(await c.async_spur_vorschau(lid, text))
            if aktion == "speichern":
                laeufer = daten.get("laeufer")
                return self.json(await c.async_spur_speichern(lid, text, daten.get("datei"), laeufer if isinstance(laeufer, list) else None))
        except ValueError as err:
            return self.json_message(str(err), 400)
        return self.json_message("Unbekannte Aktion", 400)


class LanglaufTagebuchView(HomeAssistantView):
    """Langlauf-Tagebuch: Aktivitäten, Statistik, Upload."""

    url = f"/api/{DOMAIN}/tagebuch"
    name = f"api:{DOMAIN}:tagebuch"
    requires_auth = True

    async def get(self, request: web.Request) -> web.Response:
        c = _coordinator(request)
        if c is None:
            return self.json_message("Nicht eingerichtet", 404)
        eid = request.query.get("spur")
        if eid:
            return self.json({"c": c.tagebuch_spur(eid)})
        return self.json(c.tagebuch_daten())

    async def post(self, request: web.Request) -> web.Response:
        c = _coordinator(request)
        if c is None:
            return self.json_message("Nicht eingerichtet", 404)
        try:
            d = await request.json()
        except ValueError:
            return self.json_message("Ungültige Anfrage", 400)
        aktion = d.get("aktion")
        laeufer = d.get("laeufer") if isinstance(d.get("laeufer"), list) else []
        try:
            if aktion in ("vorschau", "speichern"):
                text = d.get("gpx") or ""
                if len(text) > 15_000_000:
                    return self.json_message("Datei zu groß", 413)
                if aktion == "vorschau":
                    return self.json(await c.async_aktivitaet_vorschau(text, laeufer))
                return self.json(await c.async_aktivitaet_speichern(text, laeufer, d.get("loipe"), d.get("datei"),
                                                                    "loipe" in d))
            if aktion == "sync":
                return self.json(await c.async_uhren_sync())
            if aktion == "typen":
                return self.json(await c.async_uhren_typen())
            if aktion == "pruefen":
                return self.json(await c.async_pruefen_antwort(str(d.get("schluessel")), bool(d.get("ja"))))
            if aktion == "als_spur":
                linie = d.get("c") if isinstance(d.get("c"), list) else None
                return self.json(await c.async_eintrag_als_spur(str(d.get("id")), bool(d.get("vorschau")), linie))
            if aktion == "aendern":
                await c.async_eintrag_aendern(str(d.get("id")), d)
                return self.json({"ok": True})
            if aktion == "loeschen":
                await c.async_eintrag_loeschen(str(d.get("id")))
                return self.json({"ok": True})
        except ValueError as err:
            return self.json_message(str(err), 400)
        return self.json_message("Unbekannte Aktion", 400)
