"""Tests für Loipenportal- und Intermaps-Parser.  Aufruf: python3 tests/test_quellen.py"""

import importlib.util
import pathlib

BASIS = pathlib.Path(__file__).resolve().parent
Q = BASIS.parent / "custom_components/langlauf_allgaeu/quellen"


def lade(name):
    spec = importlib.util.spec_from_file_location(name, Q / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


lp = lade("loipenportal")
im = lade("intermaps")


def test_loipenportal():
    loipen = lp.parse_seite((BASIS / "fixtures/loipenportal.html").read_text(encoding="utf-8"))
    assert len(loipen) == 2
    a, b = loipen
    assert a["name"] == "Runde Burgstall" and a["zentrum"] == "Oberstdorf Sportstätten"
    assert a["status"] == "geschlossen" and a["gemeldet_am"] == "2026-12-01T17:19:00"
    assert a["laenge_km"] == 6.8 and a["anstieg_m"] == 232 and a["schwierigkeit"] == "schwierig"
    assert b["status"] == "offen" and b["zuletzt_gespurt"] == "2026-12-01T00:00:00"
    assert b["bemerkung"].startswith("Provisorische Runde")
    assert b["technik_hinweis"] == {"nur_skating": True, "nur_klassisch": False}


def test_polylinie():
    js = 'LoipenData=[{zid:"2104",sid:"1",points:"_p~iF~ps|U_ulLnnqC_mqNvxq`@",levels:"P"},\n{zid:"2",sid:"2",points:"a\\\\b",levels:"P"}];'
    g = lp.parse_geometrie(js)
    assert g["1"] == [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]]


def test_technik_text():
    assert lp.technik_aus_text("Nur klassisch gespurt")["nur_klassisch"] is True
    assert lp.technik_aus_text("Skating und klassisch gespurt") == {"nur_skating": False, "nur_klassisch": False}


def test_intermaps():
    d = im.parse_seite((BASIS / "fixtures/intermaps.html").read_text(encoding="utf-8"))
    assert d["seitenstand"] == "2026-12-06T08:07:00"
    assert [l["name"] for l in d["loipen"]] == ["Dorfloipe Balderschwang", "Wäldle Loipe", "Verbindungsloipe Langenwang/Obermaiselstein"]
    assert d["loipen"][0]["status"] == "geschlossen" and d["loipen"][1]["status"] == "offen"
    assert d["loipen"][1]["km"] == 4.1 and d["loipen"][2]["km"] is None
    assert d["loipen"][2]["ort"] == "Obermaiselstein"
    assert d["skigebiete"][1]["name"] == "Grasgehren - Obermaiselstein" and d["skigebiete"][1]["schnee_max_cm"] == 40


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok ", n)
