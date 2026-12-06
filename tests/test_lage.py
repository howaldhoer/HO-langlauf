"""Strenge Zuordnung von OSM-Loipenstücken über die Lage am Startpunkt."""

import importlib.util
import pathlib

BASIS = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("geo", BASIS.parent / "custom_components/langlauf_allgaeu/geo.py")
geo = importlib.util.module_from_spec(spec)
spec.loader.exec_module(geo)


def linie(lat, lon, n=20, schritt=0.001):  # ca. 75 m je Schritt Richtung Osten
    return [[lat, lon + i * schritt] for i in range(n)]


def test_eindeutig_wird_zugeordnet():
    wege = [{"id": 1, "n": None, "c": linie(47.70, 10.30)}, {"id": 2, "n": None, "c": linie(47.70, 10.319)}]
    loipen = [{"id": "a", "gebiet": "g", "lat": 47.7005, "lon": 10.3001, "genau": "startpunkt", "km": 3, "hat_verlauf": False}]
    erg = geo.lage_zuordnen(loipen, wege)
    assert sorted(erg["a"]) == [0, 1] and wege[0]["lz"] == "lage"


def test_zwei_loipen_am_selben_netz_bleiben_offen():
    wege = [{"id": 1, "n": None, "c": linie(47.70, 10.30)}]
    loipen = [
        {"id": "a", "gebiet": "g", "lat": 47.7005, "lon": 10.3001, "genau": "startpunkt", "km": 1.4, "hat_verlauf": False},
        {"id": "b", "gebiet": "g", "lat": 47.7005, "lon": 10.3101, "genau": "startpunkt", "km": 1.4, "hat_verlauf": False},
    ]
    assert geo.lage_zuordnen(loipen, wege) == {}


def test_laenge_passt_nicht():
    wege = [{"id": 1, "n": None, "c": linie(47.70, 10.30)}]  # ca. 1,4 km
    loipen = [{"id": "a", "gebiet": "g", "lat": 47.7005, "lon": 10.3001, "genau": "startpunkt", "km": 8, "hat_verlauf": False}]
    assert geo.lage_zuordnen(loipen, wege) == {}


def test_ungenauer_start_oder_unbekannte_loipe_im_gebiet():
    wege = [{"id": 1, "n": None, "c": linie(47.70, 10.30)}]
    ortsteil = [{"id": "a", "gebiet": "g", "lat": 47.7005, "lon": 10.3001, "genau": "ortsteil", "km": 1.4, "hat_verlauf": False}]
    assert geo.lage_zuordnen(ortsteil, wege) == {}
    mit_unbekannter = [
        {"id": "a", "gebiet": "g", "lat": 47.7005, "lon": 10.3001, "genau": "startpunkt", "km": 1.4, "hat_verlauf": False},
        {"id": "x", "gebiet": "g", "lat": None, "lon": None, "genau": None, "km": 2, "hat_verlauf": False},
    ]
    assert geo.lage_zuordnen(mit_unbekannter, wege) == {}


def test_relationen_liefern_namen_und_wege():
    daten = {"elements": [
        {"type": "way", "id": 10, "tags": {"piste:type": "nordic"}, "geometry": [{"lat": 47.7, "lon": 10.3}, {"lat": 47.71, "lon": 10.3}]},
        {"type": "relation", "id": 5, "tags": {"piste:type": "nordic", "name": "Loipe Wiggensbach", "piste:grooming": "classic;skating"},
         "members": [{"type": "way", "ref": 10}, {"type": "way", "ref": 11}]},
        {"type": "way", "id": 11, "tags": {"highway": "track", "name": "Feldweg"}, "geometry": [{"lat": 47.71, "lon": 10.3}, {"lat": 47.72, "lon": 10.3}]},
        {"type": "way", "id": 12, "tags": {"highway": "path", "name": "Wanderweg"}, "geometry": [{"lat": 47.8, "lon": 10.3}, {"lat": 47.81, "lon": 10.3}]},
    ]}
    wege = {w["id"]: w for w in geo.wege_aus_overpass(daten)}
    assert set(wege) == {10, 11}  # Wanderweg ohne Loipen-Bezug bleibt draußen
    assert wege[10]["n"] == "Loipe Wiggensbach" and wege[11]["n"] == "Loipe Wiggensbach"
    assert wege[11]["g"] == "classic+skating"


def test_vorschlag_und_bestaetigung():
    wege = [{"id": 1, "n": "Dorfloipe", "c": linie(47.70, 10.30)}, {"id": 2, "n": None, "c": linie(47.80, 10.30)}]
    loipen = [{"id": "a", "gebiet": "g", "lat": 47.705, "lon": 10.305, "km": 1.5, "hat_verlauf": False}]
    v = geo.vorschlaege(loipen, wege, {})
    assert v["a"]["wege"] == [1] and v["a"]["namen"] == ["Dorfloipe"] and 0.5 < v["a"]["abstand_km"] < 0.6
    assert geo.vorschlaege(loipen, wege, {"a": ["1"]}) == {}  # abgelehnt -> kein erneuter Vorschlag
    zuo = {"b": [0]}
    erledigt = geo.bestaetigte_anwenden(wege, zuo, {"a": ["1"]})
    assert erledigt == {"a"} and zuo == {"a": [0]} and wege[0]["lp"] == "a" and wege[0]["lz"] == "bestaetigt"


def test_ski_route_relation_ohne_piste_type():
    daten = {"elements": [
        {"type": "relation", "id": 7, "tags": {"type": "route", "route": "ski", "name": "Eschachtalloipe (5km)"},
         "members": [{"type": "way", "ref": 20}]},
        {"type": "way", "id": 20, "tags": {"highway": "track"}, "geometry": [{"lat": 47.8, "lon": 10.0}, {"lat": 47.81, "lon": 10.0}]},
    ]}
    wege = geo.wege_aus_overpass(daten)
    assert len(wege) == 1 and wege[0]["n"] == "Eschachtalloipe (5km)"
