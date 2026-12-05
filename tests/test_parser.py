"""Tests für den loipen-allgaeu.de-Parser (ohne Home Assistant lauffähig).

Aufruf:  python3 tests/test_parser.py
"""

import importlib.util
import pathlib

BASIS = pathlib.Path(__file__).resolve().parent
MODUL = BASIS.parent / "custom_components/langlauf_allgaeu/quellen/loipen_allgaeu.py"
spec = importlib.util.spec_from_file_location("la", MODUL)
la = importlib.util.module_from_spec(spec)
spec.loader.exec_module(la)


def test_dekodierung_gemischt():
    roh = "Schöllang ".encode("utf-8") + b"f\xfchrt"  # UTF-8 + einzelnes Latin-1-Byte
    assert la.dekodiere(roh) == "Schöllang führt"


def test_zahl():
    assert la.zahl("31,20") == 31.2
    assert la.zahl("10.00") == 10.0
    assert la.zahl("1.234,5") == 1234.5
    assert la.zahl("") is None


def test_regionen():
    seite = '<a href="loipen.php?name=Wangen">W</a><a href="loipen.php?name=Isny%20/%20Maierhoefen">I</a><a href="loipen.php?name=Wangen">W</a>'
    assert la.parse_regionen(seite) == ["Wangen", "Isny / Maierhoefen"]


def test_gebiet():
    seite = la.dekodiere((BASIS / "fixtures/oberstdorf.html").read_bytes())
    d = la.parse_gebiet(seite, "Oberstdorf")
    s, m, loipen = d["stamm"], d["meldung"], d["loipen"]
    assert s["name"] == "Oberstdorf"
    assert (s["hoehe_min"], s["hoehe_max"]) == (815, 861)
    assert s["anzahl_loipen"] == 8 and s["km_gesamt"] == 100.6
    assert s["tourist_info"] == "http://www.oberstdorf.de/"
    assert s["loipen_info"] == "https://www.oberstdorf.de/winter/langlaufen/"
    assert s["nachbarn"] == ["Fischen", "Sonthofen"]
    assert s["beschreibung"].startswith("Sehr schöne")
    assert m["km_gesamt"] == 100.6 and m["km_gespurt"] == 12.5
    assert m["km_klassisch_gespurt"] == 8.0 and m["km_skating_gespurt"] == 4.5
    assert m["schneehoehe_cm"] == 25
    assert m["gemeldet_am"] == "2026-11-28T14:52:00"
    assert len(loipen) == 2
    a, d2 = loipen
    assert a["name"] == "A Otterrohr" and a["schwierigkeit"] == "leicht"
    assert a["max_hoehendiff_m"] == 3 and a["starthoehe_m"] == 861
    assert a["startpunkt"] == "P Ortseinfahrt"
    assert a["klassisch_km"] == 3.0 and a["klassisch_gespurt"] is True
    assert a["skating_km"] == 3.0 and a["skating_gespurt"] is False
    assert d2["schwierigkeit"] == "mittel – schwer"
    assert d2["skating_km"] == 4.0 and d2["klassisch_km"] == 15.0


def test_slug():
    assert la.slug("Isny / Maierhoefen") == "isny_maierhoefen"
    assert la.slug("Sulzberg (A)") == "sulzberg_a"


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
            print("ok ", name)
