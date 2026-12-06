"""Eigene GPX-Spur: Runden erkennen, genau eine übernehmen."""
import pathlib
import re
import sys

BASIS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(BASIS.parent / "custom_components/langlauf_allgaeu"))
import spur  # noqa: E402

GPX = (BASIS / "fixtures/flugplatz_strava.gpx").read_text()


def _mehrfach(text: str, n: int, zustieg: bool = False) -> str:
    pkt = re.findall(r"<trkpt.*?</trkpt>", text, re.S)
    rumpf = pkt * n
    if zustieg:  # 200 m Stichweg nach Osten, hin und zurück
        lat, lon = map(float, re.search(r'lat="([\d.]+)" lon="([\d.]+)"', pkt[0]).groups())
        hin = [f'<trkpt lat="{lat}" lon="{lon + 0.00027 * i}"><ele>705</ele></trkpt>' for i in range(10, 0, -1)]
        rumpf = hin + rumpf + hin[::-1]
    return "<gpx><trk><name>t</name><trkseg>" + "".join(rumpf) + "</trkseg></trk></gpx>"


def test_eine_runde_komplett():
    e = spur.auswerten(GPX)
    assert e["runden"] == 1
    assert 4.8 < e["km"] < 5.2
    assert e["geschlossen"]
    assert e["hoehe"]["stufe"] == "flach"
    assert e["aufgezeichnet"] == "2024-01-09" and e["dauer_min"] == 25
    assert len(e["c"]) < 388


def test_drei_runden_eine_uebernommen():
    e = spur.auswerten(_mehrfach(GPX, 3))
    assert e["runden"] >= 2
    assert 4.7 < e["km"] < 5.3
    assert 14 < e["gesamt_km"] < 16


def test_zustieg_wird_bei_mehreren_runden_abgeschnitten():
    e = spur.auswerten(_mehrfach(GPX, 2, zustieg=True))
    assert e["runden"] >= 1
    assert 4.7 < e["km"] < 5.3
    assert any("nicht übernommen" in h for h in e["hinweise"])


def test_keine_spur():
    try:
        spur.auswerten("<gpx></gpx>")
    except ValueError as err:
        assert "Keine Spur" in str(err)
    else:
        raise AssertionError
