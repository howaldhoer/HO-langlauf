"""Tests der Zusammenführungsregeln.  Aufruf: python3 tests/test_zusammenfuehrung.py"""

import importlib.util
import pathlib
import sys
import types
from datetime import datetime

BASIS = pathlib.Path(__file__).resolve().parent
PKG = BASIS.parent / "custom_components/langlauf_allgaeu"

# Paket-Attrappe, damit relative Importe (from .geo import ...) ohne Home Assistant gehen
paket = types.ModuleType("ll")
paket.__path__ = [str(PKG)]
sys.modules["ll"] = paket
for name in ("geo", "zusammenfuehrung"):
    spec = importlib.util.spec_from_file_location(f"ll.{name}", PKG / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[f"ll.{name}"] = mod
    spec.loader.exec_module(mod)
z = sys.modules["ll.zusammenfuehrung"]

JETZT = datetime(2026, 12, 6, 9, 0)


def m(quelle, sk, kl, zeit, **kw):
    return {"quelle": quelle, "skating": sk, "klassisch": kl, "gemeldet_am": zeit, **kw}


def test_frischer_gewinnt():
    r = z.zusammenfuehren([
        m("loipen_allgaeu", "nicht", "nicht", "2026-12-04T10:00:00"),
        m("loipenportal", "gespurt", "gespurt", "2026-12-06T07:00:00"),
    ], JETZT)
    assert r["quelle"] == "loipenportal" and r["skating"] == "gespurt" and not r["widerspruch"]
    assert r["vertrauen"] == 1.0


def test_quellenabzug():
    # Intermaps 4 h jünger als Loipenportal -> Loipenportal gewinnt wegen 12 h Abzug
    r = z.zusammenfuehren([
        m("intermaps", "nicht", "nicht", "2026-12-06T08:00:00"),
        m("loipenportal", "gespurt", "gespurt", "2026-12-06T04:00:00"),
    ], JETZT)
    assert r["quelle"] == "loipenportal"
    assert r["widerspruch"] == ["intermaps"] and r["vertrauen"] == 0.6


def test_veraltet_und_leer():
    r = z.zusammenfuehren([m("loipen_allgaeu", "nicht", "nicht", "2026-11-28T14:52:00")], JETZT)
    assert r["skating"] is None and r["frische"] == "veraltet"
    assert z.status_schluessel(r, True, True) == "unbekannt"
    leer = z.zusammenfuehren([], JETZT)
    assert z.status_schluessel(leer, True, True) == "keine_meldung"


def test_status():
    r = z.zusammenfuehren([m("loipenportal", "nicht", "gespurt", "2026-12-06T07:00:00")], JETZT)
    assert z.status_schluessel(r, True, True) == "nur_klassisch"


def test_zuordnung():
    loipen = [
        {"id": "oberstdorf__wm", "gebiet": "oberstdorf", "name": "WM-Loipe Skiflugschanze - Burgstall - Zimmeroy", "lat": 47.39, "lon": 10.28},
        {"id": "oberstdorf__ried", "gebiet": "oberstdorf", "name": "Loipe an der Halde", "lat": 47.40, "lon": 10.27},
    ]
    q = [
        {"key": "1", "name": "Runde Burgstall", "gebiete": ["oberstdorf"], "punkte": None},
        {"key": "2", "name": "Einstieg XY", "gebiete": ["oberstdorf"], "punkte": None},
    ]
    r = z.zuordnen(q, loipen, {"loipenportal:2": "oberstdorf__ried"}, "loipenportal")
    assert r == {"1": "oberstdorf__wm", "2": "oberstdorf__ried"}


if __name__ == "__main__":
    for n, f in list(globals().items()):
        if n.startswith("test_"):
            f()
            print("ok ", n)


def test_technik_varianten():
    assert z.technik_basis("Grän Rundloipe Klassisch") == z.technik_basis("Grän Rundloipe Skating") == "graen rundloipe"
    k = z.technik_kombiniert([
        {"quelle": "allgaeu_de", "skating": None, "klassisch": "nicht", "gemeldet_am": "2026-12-05T08:00:00", "text": None, "quell_name": "A Klassisch"},
        {"quelle": "allgaeu_de", "skating": "gespurt", "klassisch": None, "gemeldet_am": "2026-12-06T08:00:00", "text": "präpariert", "quell_name": "A Skating"},
    ])
    assert k["skating"] == "gespurt" and k["klassisch"] == "nicht" and k["gemeldet_am"] == "2026-12-06T08:00:00"
