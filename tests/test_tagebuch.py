"""Tagebuch: Auswertung, Zuordnung, Statistik, Dubletten."""
import pathlib
import sys

BASIS = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(BASIS.parent / "custom_components/langlauf_allgaeu"))
import tagebuch as tb  # noqa: E402

GPX = (BASIS / "fixtures/flugplatz_strava.gpx").read_text()


def test_auswerten_ganze_strecke():
    a = tb.auswerten(GPX)
    assert a["datum"] == "2024-01-09" and a["dauer_min"] == 25
    assert 4.9 < a["km"] < 5.2 and a["hm_auf"] is not None


def test_zuordnung_sicher_und_unbekannt():
    a = tb.auswerten(GPX)
    linien = {"flugplatz": [a["c"]], "woanders": [[(47.5, 10.2), (47.51, 10.21)]]}
    z = tb.zuordnen(a["c"], linien, {})
    assert z["loipe"] == "flugplatz" and z["sicherheit"] == "sicher"
    z2 = tb.zuordnen(a["c"], {"woanders": linien["woanders"]}, {"woanders": (47.5, 10.2)})
    assert z2["sicherheit"] == "unbekannt" and z2["loipe"] is None
    z3 = tb.zuordnen(a["c"], {}, {"nah": (47.6932, 10.3456)})
    assert z3 == {"loipe": "nah", "sicherheit": "vermutlich", "anteil": 0}


def test_saison_und_statistik():
    assert tb.saison("2026-12-06") == "2026/27" and tb.saison("2027-02-01") == "2026/27" and tb.saison("2026-06-30") == "2025/26"
    e = [{"datum": "2026-12-06", "km": 10, "dauer_min": 60, "hm_auf": 50, "laeufer": ["Luca", "Lisa"], "loipe": "a"},
         {"datum": "2027-01-02", "km": 5, "dauer_min": 30, "hm_auf": 20, "laeufer": ["Luca"], "loipe": "b"}]
    s = tb.statistik(e)["2026/27"]
    assert s["Luca"]["km"] == 15 and s["Luca"]["anzahl"] == 2 and s["Luca"]["verschiedene_loipen"] == 2
    assert s["Lisa"]["km"] == 10


def test_dubletten():
    alt = [{"start": "2024-01-09T16:29:45+00:00", "km": 5.03, "laeufer": ["Luca"]}]
    assert tb.doppelt({"start": "2024-01-09T16:30:30+00:00", "km": 5.1, "laeufer": ["Luca"]}, alt)
    assert not tb.doppelt({"start": "2024-01-09T16:30:30+00:00", "km": 5.1, "laeufer": ["Lisa"]}, alt)
