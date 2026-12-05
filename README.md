# Langlauf Allgäu für Home Assistant

Private Home-Assistant-Integration: Loipen, Loipenstatus und eine interaktive Karte für das Allgäu (inkl. Kempten, Ostallgäu bis Füssen) und angrenzende Gebiete in Österreich. Schwerpunkt: Skating.

## Stand: Version 0.1 (Schritt 1 – Fundament)

- **Stammdaten und Status** aller Gebiete von [loipen-allgaeu.de](http://www.loipen-allgaeu.de/): Loipen mit Länge Klassisch/Skating, Schwierigkeit, Höhenunterschied, Startpunkt, Schneehöhe, gespurte km und Meldezeitpunkt
- **Streckenverläufe** aus OpenStreetMap (Overpass), einmal pro Saison
- **Sensoren** je Gebiet (gespurte Skating-km) plus Übersicht
- **Kartenkarte** `custom:langlauf-karte-card` mit Filtern, Favoriten und Details
- **Verlauf**: ein Tagesschnappschuss je Gebiet für den späteren Saisonvergleich

## Grundregeln der Daten

- Jede Angabe behält ihre Quelle, den Meldezeitpunkt und den Abrufzeitpunkt.
- Eine fehlende Meldung wird nie als „geschlossen“ gewertet.
- Meldungen älter als 48 h gelten als „älter“, ab 7 Tagen als „veraltet“; „0 km gespurt“ aus einer veralteten Meldung gilt als **unbekannt**.
- Fällt eine Quelle aus, bleiben die letzten Daten mit ihrem Alter erhalten.

## Abrufe (rücksichtsvoll)

| Was | Wann |
|---|---|
| Loipenstatus loipen-allgaeu.de | 6:05, 11:05, 16:05 Uhr + manuell (1,5 s Pause pro Seite) |
| Streckenverläufe OSM | alle 120 Tage, bei Fehler beim nächsten Abruf erneut |
| Ortskoordinaten (Nominatim) | einmalig je Gebiet |

## Dienste

- `langlauf_allgaeu.aktualisieren`
- `langlauf_allgaeu.geometrie_aktualisieren`
- `langlauf_allgaeu.favorit_setzen` (`gebiet`, `favorit`)

## Datenquellen und Lizenzen

- Loipenstatus: loipen-allgaeu.de
- Karten und Streckenverläufe: © OpenStreetMap-Mitwirkende, [ODbL](https://www.openstreetmap.org/copyright)
- Kartenbibliothek: [Leaflet](https://leafletjs.com/) (BSD-2)

Nur für private Nutzung.
