"""Konstanten für Langlauf Allgäu."""

from __future__ import annotations

DOMAIN = "langlauf_allgaeu"
VERSION = "0.22.0"

USER_AGENT = (
    "HomeAssistant-LanglaufAllgaeu/" + VERSION
    + " (private Nutzung; +https://github.com/howaldhoer/HO-langlauf)"
)

# Quelle: loipen-allgaeu.de
LA_BASE = "http://www.loipen-allgaeu.de/"
LA_REGIONEN = LA_BASE + "regionen.php"
LA_GEBIET = LA_BASE + "loipen.php?name={name}"
LA_PAUSE_S = 1.5  # Pause zwischen zwei Seitenabrufen (rücksichtsvoll)

# Abrufzeiten Status (Ortszeit)
STATUS_STUNDEN = (6, 11, 16)
STATUS_MINUTE = 5

# OpenStreetMap / Overpass
OVERPASS_URLS = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)
OVERPASS_RUNDEN = 3          # Durchläufe über alle Server
OVERPASS_WARTEN_S = (60, 300)  # Wartezeit zwischen den Durchläufen
# Süd, West, Nord, Ost – Allgäu inkl. Ostallgäu bis Füssen, Tannheimer Tal,
# Kleinwalsertal und angrenzender Bregenzerwald
BBOX = (47.20, 9.60, 48.15, 11.10)
GEOMETRIE_MAX_ALTER_TAGE = 120

# Nominatim (einmaliges Geocoding der Gebiete)
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
NOMINATIM_VIEWBOX = "9.5,48.25,11.2,47.15"

# Frische einer Meldung
FRISCH_STUNDEN = 48       # bis hier: aktuell
AELTER_STUNDEN = 7 * 24   # bis hier: älter, danach veraltet

# Status-Schlüssel
ST_SKATING = "skating_gespurt"
ST_KLASSISCH = "nur_klassisch"
ST_NICHT = "nicht_gespurt"
ST_UNBEKANNT = "unbekannt"
ST_KEINE = "keine_meldung"

STATUS_TEXT = {
    ST_SKATING: "Skating gespurt",
    ST_KLASSISCH: "Nur klassisch gespurt",
    ST_NICHT: "Nicht gespurt",
    ST_UNBEKANNT: "Status unbekannt",
    ST_KEINE: "Keine Meldung",
}

FRISCHE_TEXT = {
    "aktuell": "aktuell (≤ 48 h)",
    "aelter": "älter (2–7 Tage)",
    "veraltet": "veraltet (> 7 Tage)",
    "keine": "keine Meldung",
}

# Abfragebegriffe für das Geocoding, wo der Seitenname nicht eindeutig ist
GEO_ABFRAGE = {
    "Argenbuehl": "Argenbühl",
    "Isny / Maierhoefen": "Isny im Allgäu",
    "Alpsee": "Bühl am Alpsee",
    "Alpenarena Hochhaederich": "Hochhäderich",
    "Diepolz / Knottenried": "Diepolz",
    "Bad Woerishofen": "Bad Wörishofen",
    "Bad Groenenbach": "Bad Grönenbach",
    "Betzigau / Wildpoldsried": "Betzigau",
    "Oberguenzburg / Guenzach": "Obergünzburg",
    "Stoetten": "Stötten am Auerberg",
    "Unterthingau / Oberthingau": "Unterthingau",
    "Goerisried": "Görisried",
    "Wald / Lengenwang": "Lengenwang",
    "Seeg / Rueckholz": "Seeg",
    "Rettenberg / Kranzegg": "Kranzegg",
    "Rottach / Untermaiselstein": "Untermaiselstein",
    "Gunzesried": "Gunzesried",
    "Bad Hindelang / Hinterstein": "Hinterstein",
    "Unterjoch": "Unterjoch",
    "Oberjoch": "Oberjoch",
    "Tannheimer Tal": "Tannheim, Tirol",
    "Kleinwalsertal": "Riezlern",
    "Sulzberg (A)": "Sulzberg, Vorarlberg",
    "Sulzberg": "Sulzberg, Landkreis Oberallgäu",
    "Weissensee": "Weißensee, Füssen",
    "Hopferau / Hopfen am See": "Hopfen am See",
    "Fuessen": "Füssen",
    "Halblech Buching-Trauchgau": "Buching",
    "Rosshaupten": "Roßhaupten",
    "Kisslegg": "Kißlegg",
    "Rieden": "Rieden am Forggensee",
    "Wertach": "Wertach, Landkreis Oberallgäu",
    "Lindenberg": "Lindenberg im Allgäu",
    "Markt Oberdorf": "Marktoberdorf",
    "Burgberg": "Burgberg im Allgäu",
    "Fischen": "Fischen im Allgäu",
    "Tiefenbach": "Tiefenbach, Oberstdorf",
}
