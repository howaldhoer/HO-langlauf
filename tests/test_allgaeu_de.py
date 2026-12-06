"""Tests für die allgaeu.de-Quelle.  Aufruf: python3 -m pytest tests"""

import importlib.util
import json
import pathlib

BASIS = pathlib.Path(__file__).resolve().parent
Q = BASIS.parent / "custom_components/langlauf_allgaeu/quellen"
spec = importlib.util.spec_from_file_location("allgaeu_de", Q / "allgaeu_de.py")
ad = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ad)


def test_konfig_aus_html():
    html = '<div class="eopois-widget" data-target-uri="x" data-api-key="ABC123" data-api-url="https://poi3.api.eberl-online.net/" data-widget-id="eo">'
    assert ad.parse_konfig(html) == ("https://poi3.api.eberl-online.net/", "ABC123")
    assert ad.parse_konfig("<div>nichts</div>") is None


def test_schluessel_nie_in_fehlertext():
    t = ad.ohne_schluessel("400 for url https://poi3/poi?apiKey=GEHEIM&$skip=0 GEHEIM", "GEHEIM")
    assert "GEHEIM" not in t


def test_parse_pois():
    roh = json.loads((BASIS / "fixtures/allgaeu_de.json").read_text(encoding="utf-8"))["data"]
    loipen = ad.parse_pois(roh)
    assert len(loipen) == 5  # gelöschter Eintrag fällt weg
    g, t, w, f, n = loipen
    assert g["status"] == "geschlossen" and g["skating"] and g["klassisch"] and g["laenge_km"] == 12.5
    assert g["gpx_ladbar"] and g["ort"] == "Blaichach" and g["schwierigkeit"] == "schwer"
    assert t["skating"] is True and t["klassisch"] is False and t["land"] == "Österreich"
    assert w["lat"] is None and w["gpx"] is None
    assert f["status"] == "offen" and f["gpx_ladbar"] and f["gpx_quelle"] == "outdooractive"  # Freigabe 06.12.2026
    assert ad.outdooractive_tour(f["gpx"]) == "https://www.outdooractive.com/de/r/20925526"
    assert g["gpx_quelle"] == "allgaeu_de" and ad.outdooractive_tour(g["gpx"]) is None
    assert f["gespurt_am_utc"] == "2026-02-19T23:00:00.000Z|07:30:00"
    assert n["status"] == "unbekannt"


def test_parse_gpx():
    gpx = """<?xml version="1.0"?><gpx xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>
    <trkpt lat="47.1" lon="10.1"/><trkpt lat="47.2" lon="10.2"/></trkseg></trk></gpx>"""
    assert ad.parse_gpx(gpx) == [[47.1, 10.1], [47.2, 10.2]]
    assert ad.parse_gpx("kaputt") == []
