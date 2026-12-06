# Langlauf Allgäu für Home Assistant

Private Home-Assistant-Integration: Loipen, Loipenstatus und eine interaktive Karte für das Allgäu (inkl. Kempten, Ostallgäu bis Füssen) und angrenzende Gebiete in Österreich. Schwerpunkt: Skating.

## Stand: Version 0.4 (Schritt 2 – mehrere Quellen inkl. allgaeu.de)

- **Stammdaten und Status** aller Gebiete von [loipen-allgaeu.de](http://www.loipen-allgaeu.de/): Loipen mit Länge Klassisch/Skating, Schwierigkeit, Höhenunterschied, Startpunkt, Schneehöhe, gespurte km und Meldezeitpunkt
- **Streckenverläufe** aus OpenStreetMap (Overpass), einmal pro Saison
- **Sensoren** je Gebiet (gespurte Skating-km) plus Übersicht
- **Kartenkarte** `custom:langlauf-karte-card` mit Filtern, Favoriten und Details
- **Verlauf**: ein Tagesschnappschuss je Gebiet für den späteren Saisonvergleich

## Quellen

| Quelle | Ebene | Zeitstempel | Vertrauensabzug |
|---|---|---|---|
| Loipenportal (SIS, Betreiberdaten) | je Loipe, inkl. offizieller Verlauf, „zuletzt gespurt“ | je Loipe | 0 h |
| loipen-allgaeu.de | je Loipe (Flags) | je Gebiet | 6 h |
| allgaeu.de (Schneebericht, Widget von eberl-online) | je Loipe, teils GPX-Strecke | letzte Änderung des Eintrags | 6 h |
| Hörnerdörfer (Intermaps) | je Loipe | nur Seitenstand | 12 h |
| Eigene Loipen (`daten/eigene_loipen.json`) | Stammdaten | – | – |

Der Loipenbericht von allgaeu.de ist nur über eine Schnittstelle mit eigenem Zugangsschlüssel erreichbar und daher (noch) nicht angebunden.

## Zusammenführung mehrerer Quellen

1. Jede Meldung bleibt mit Quelle, Melde- und Abrufzeitpunkt erhalten.
2. Es gewinnt die frischeste aussagekräftige Meldung; jede Quelle bekommt dabei einen Zeitabzug (siehe Tabelle).
3. Widersprechen sich Meldungen, die höchstens 24 h auseinanderliegen, wird das markiert und das Vertrauen sinkt.
4. Vertrauen 0–100 % aus Alter (≤ 24 h 100 %, ≤ 48 h 85 %, ≤ 7 Tage 50 %), Quelle und Widerspruch.
5. Mehrere Betreiber-Runden, die bei loipen-allgaeu.de eine Sammel-Loipe sind, werden einzeln angelegt; die Sammel-Loipe erhält eine verdichtete Meldung.
6. Zuordnung per Namensähnlichkeit, Länge und Lage; Korrekturen in `daten/zuordnung.json`.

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

### allgaeu.de

Die Nutzung ist mit den Seitenbetreibern abgestimmt (private Nutzung, Quelle wird genannt).
Die Integration liest bei jedem Abruf die Widget-Konfiguration (Schnittstellen-Adresse und
clientseitigen Schlüssel) frisch aus dem HTML der Schneebericht-Seite und stellt dieselbe
Anfrage wie das Widget. Der Schlüssel steht nirgends im Code und wird in Fehlermeldungen
unkenntlich gemacht. GPX-Strecken werden von download.eberl-online.net und – mit Freigabe von Outdooractive
(Mail vom 06.12.2026, private Nutzung über die bestehenden Download-Links) – von
outdooractive.com geladen: je Strecke höchstens alle 30 Tage, 1 s Pause, Quellenangabe
„Strecke: Outdooractive“ mit Link zur Tour.

## Wetter und Schnee (Schritt 3)

Je Gebiet von [Open-Meteo](https://open-meteo.com) (kostenlos, ohne Schlüssel, CC BY 4.0), eine
Anfrage für alle Gebiete alle 3 Stunden. Die Höhe wird auf die typische Starthöhe der Loipen
im Gebiet gesetzt. Angezeigt werden Temperatur, Schneehöhe (Modellwert, keine Messung),
Neuschnee 24 h / 3 Tage, Regen auf Schnee, Prognose 3 Tage und vorsichtige Hinweise.
Wetter ersetzt keine Loipenmeldung – es hilft nur bei der Einschätzung.
