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


def _gpx_aus(punkte):
    from datetime import datetime, timedelta
    t0 = datetime(2026, 12, 12, 9, 0, 0)
    teile = [f'<trkpt lat="{la:.6f}" lon="{lo:.6f}"><ele>1100</ele><time>{(t0 + timedelta(seconds=3 * i)).isoformat()}Z</time></trkpt>'
             for i, (la, lo) in enumerate(punkte)]
    return "<gpx><trk><name>Test</name><trkseg>" + "".join(teile) + "</trkseg></trk></gpx>"


def test_kernrunde_mit_einlaufen_zusatzschleife_und_hin_und_her():
    import spur as spur_mod
    import math
    la0, lo0 = 47.49, 10.52
    kx = 111_320 * math.cos(math.radians(la0))

    def p(x, y):  # Meter -> Koordinate
        return (la0 + y / 111_320, lo0 + x / kx)

    a, b = 500.0, 250.0  # Ellipse, Umfang ~2,4 km

    def runde(extra=None):
        pts = []
        for i in range(480):
            w = 2 * math.pi * i / 480
            pts.append(p(a * math.cos(w), b * math.sin(w)))
            if extra == "schleife" and i == 120:  # Zusatzschleife ~300 m nach außen
                cx, cy = a * math.cos(w), b * math.sin(w)
                for j in range(60):
                    u = 2 * math.pi * j / 60
                    pts.append(p(cx + 45 * math.sin(u), cy + 45 - 45 * math.cos(u)))
            if extra == "hinher" and i == 300:  # 3x 200 m hin und her quer weg
                cx, cy = a * math.cos(w), b * math.sin(w)
                for _ in range(3):
                    pts += [p(cx, cy - d) for d in range(0, 200, 5)] + [p(cx, cy - d) for d in range(200, 0, -5)]
        return pts

    einlaufen = [p(a + 400 - d, 0) for d in range(0, 400, 5)]  # vom Parkplatz zur Runde
    einlaufen += [p(a + d, 30) for d in range(0, 300, 5)] + [p(a + d, 30) for d in range(300, 0, -5)]  # warm machen an der Seite
    aufz = einlaufen + runde() + runde("schleife") + runde() + runde("hinher") + runde() + [p(a + d, 0) for d in range(0, 400, 5)]
    e = spur_mod.auswerten(_gpx_aus(aufz))
    umfang = math.pi * (3 * (a + b) - math.sqrt((3 * a + b) * (a + 3 * b)))
    assert abs(e["km"] * 1000 - umfang) < 120, (e["km"], umfang, e["hinweise"])
    assert e["runden"] >= 4 and e["geschlossen"]
    assert e["gesamt_km"] > 13
    # Startpunkt: wo die Aufzeichnung auf die Runde trifft (rechter Scheitel)
    assert spur_mod._m(e["c"][0], p(a, 0)) < 40
