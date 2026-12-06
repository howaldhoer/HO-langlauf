import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "hoehe", pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu/hoehe.py")
hh = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(hh)


def test_stuetzpunkte_gleichmaessig():
    c = [(47.70, 10.30), (47.70, 10.3133)]  # ~1 km nach Osten
    pkt, abstand = hh.stuetzpunkte(c)
    assert 10 <= len(pkt) <= 12
    assert 85 < abstand < 115
    assert pkt[0] == (47.7, 10.3) and abs(pkt[-1][1] - 10.3133) < 1e-4


def test_profil_rauschen_und_steigung():
    # 10 Punkte à 100 m: 5 m Rauschen-Zacken unter 3 m werden ignoriert, 40 m Anstieg zählt
    h = [700, 701, 700, 702, 710, 720, 730, 740, 740, 741]
    p = hh.profil(h, 100)
    assert p["auf"] == 40 and p["ab"] == 0
    assert p["steil"] == 10.0
    assert p["min"] == 700 and p["max"] == 741


def test_zusammenfassen_und_stufe():
    flach = hh.zusammenfassen([{"auf": 20, "ab": 20, "km": 5, "steil": 3, "min": 700, "max": 715}])
    assert flach["stufe"] == "flach" and flach["auf_pro_km"] == 4
    steil = hh.zusammenfassen([{"auf": 100, "ab": 100, "km": 3, "steil": 12, "min": 900, "max": 980},
                               {"auf": 50, "ab": 40, "km": 2, "steil": 16, "min": 950, "max": 1000}])
    assert steil["km"] == 5 and steil["auf"] == 150 and steil["stufe"] == "anspruchsvoll"
    assert hh.zusammenfassen([None]) is None


def test_abfragen_aufteilen():
    pkt = [(47.0 + i / 1000, 10.0) for i in range(250)]
    a = hh.abfragen(pkt)
    assert len(a) == 3 and a[2]["locations"].count("|") == 49
    assert hh.hoehen_aus({"status": "OK", "results": [{"elevation": 701.5}, {"elevation": None}]}) == [701.5, None]
