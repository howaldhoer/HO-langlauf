"""Bewertung je Loipe."""

import importlib.util
import pathlib

BASIS = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("empfehlung", BASIS.parent / "custom_components/langlauf_allgaeu/empfehlung.py")
e = importlib.util.module_from_spec(spec)
spec.loader.exec_module(e)

SCHNEE = {"schneehoehe_cm": 35, "regen_48h_mm": 0, "tmax_24h": -2, "neuschnee_24h_cm": 0}


def loipe(**k):
    basis = {"status": "skating_gespurt", "alter_h": 6, "vertrauen": 1.0, "entfernung_km": 15, "skating_km": 12, "klassisch_km": 12}
    return {**basis, **k}


def test_frisch_gespurt_nah_ist_top():
    r = e.bewerten(loipe(), SCHNEE)
    assert r["stufe"] == "top" and r["punkte"] >= 90
    assert any("nah" in g for g in r["gruende"])


def test_weit_weg_wird_abgewertet_aber_bleibt_sichtbar():
    nah = e.bewerten(loipe(), SCHNEE)["punkte"]
    weit = e.bewerten(loipe(entfernung_km=80), SCHNEE)
    assert weit["punkte"] < nah and weit["punkte"] > 0


def test_nicht_gespurt_null():
    assert e.bewerten(loipe(status="nicht_gespurt"), SCHNEE)["punkte"] == 0


def test_ohne_meldung_hoechstens_moeglich_und_ohne_schnee_eher_nicht():
    mit_schnee = e.bewerten(loipe(status="keine_meldung", alter_h=None, vertrauen=0), SCHNEE)
    assert mit_schnee["punkte"] <= 35
    ohne_schnee = e.bewerten(loipe(status="keine_meldung", alter_h=None, vertrauen=0, favorit=True), {"schneehoehe_cm": 0})
    assert ohne_schnee["punkte"] <= 15 and ohne_schnee["stufe"] == "eher_nicht"


def test_regen_und_widerspruch_senken():
    gut = e.bewerten(loipe(), SCHNEE)["punkte"]
    nass = e.bewerten(loipe(widerspruch=["x"]), {**SCHNEE, "regen_48h_mm": 5})
    assert nass["punkte"] <= gut - 20 and "Regen auf Schnee" in nass["gruende"]


def test_klassisch_weniger_als_skating():
    assert e.bewerten(loipe(status="nur_klassisch"), SCHNEE)["punkte"] < e.bewerten(loipe(), SCHNEE)["punkte"]
