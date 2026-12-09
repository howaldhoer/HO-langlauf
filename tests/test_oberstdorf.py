import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu/quellen"))
import oberstdorf as ob  # noqa: E402

SEITE = (pathlib.Path(__file__).parent / "fixtures/oberstdorf_wsb.html").read_text(encoding="utf-8")


def test_parse():
    d = ob.parse_seite(SEITE)
    assert d["seitenstand"] == "2026-12-09T08:30:00"
    l = {x["name"]: x for x in d["loipen"]}
    c = l["Nordic Zentrum (C)"]
    assert c["status"] == "teilweise" and c["buchstabe"] == "C" and c["km"] == 10
    assert c["km_praepariert"] == 2.0 and c["info"].startswith("2,0km Loipe")
    assert ob.technik_aus_info(c["info"]) == (True, True)
    assert l["Kornau-Reute-Jauchen (K)"]["km"] == 4 and l["Kornau-Reute-Jauchen (K)"]["status"] == "geschlossen"
    assert l["Otterrohr (A)"]["status"] == "offen"
    v = l["Verbindung Rundkurse Otterrohr - Rubi-Reichenbach-Schöllang (A -F)"]
    assert v["verbindung"] == "A-F" and v["buchstabe"] is None and v["km"] == 1.1
    assert l["Verbindung Nordic Zentrum - Birgsau (C - E)"]["status"] == "keine_angabe"
    assert l["Nachtloipe Nordic Zentrum"]["buchstabe"] is None
    assert "Gaisalpe" not in l and "Durch die Breitachklamm (E)" not in l and len(d["loipen"]) == 7
    assert d["hinweis"].startswith("Oberstdorf bietet")


def test_meldung_und_status():
    import importlib.util
    import types
    from datetime import datetime
    pkg = pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu"
    if "ll" not in sys.modules:
        paket = types.ModuleType("ll")
        paket.__path__ = [str(pkg)]
        sys.modules["ll"] = paket
    for name in ("geo", "zusammenfuehrung"):
        if f"ll.{name}" not in sys.modules:
            spec = importlib.util.spec_from_file_location(f"ll.{name}", pkg / f"{name}.py")
            mod = importlib.util.module_from_spec(spec)
            sys.modules[f"ll.{name}"] = mod
            spec.loader.exec_module(mod)
    zf = sys.modules["ll.zusammenfuehrung"]
    d = ob.parse_seite(SEITE)
    c = next(x for x in d["loipen"] if x["buchstabe"] == "C")
    m = zf.meldung_oberstdorf(c, d["seitenstand"], None, True, True, ob.technik_aus_info(c["info"]))
    assert m["skating"] == "gespurt" and m["klassisch"] == "gespurt" and m["teilweise"] and m["km_praepariert"] == 2.0
    erg = zf.zusammenfuehren([m], datetime(2026, 12, 9, 12, 0))
    st = zf.status_schluessel(erg, True, True)
    assert st == "skating_gespurt" and zf.teil_zusatz(erg, st) == " – teilweise (2,0 km)"
    zu = next(x for x in d["loipen"] if x["buchstabe"] == "H")
    m2 = zf.meldung_oberstdorf(zu, d["seitenstand"], None, True, True)
    assert m2["skating"] == "nicht" and not m2["teilweise"]
    keine = next(x for x in d["loipen"] if x["verbindung"] == "C-E")
    assert zf.meldung_oberstdorf(keine, d["seitenstand"], None, True, True)["skating"] is None


def test_teilweise_kein_widerspruch():
    import sys as _s
    from datetime import datetime
    test_meldung_und_status()  # lädt ll.zusammenfuehrung
    zf = _s.modules["ll.zusammenfuehrung"]
    a = {"quelle": "loipenportal", "skating": "nicht", "klassisch": "nicht", "gemeldet_am": "2026-12-09T17:30:00"}
    b = {"quelle": "oberstdorf", "skating": "gespurt", "klassisch": "gespurt", "gemeldet_am": "2026-12-09T08:30:00", "teilweise": True}
    assert zf.zusammenfuehren([a, b], datetime(2026, 12, 9, 23, 0))["widerspruch"] == []
