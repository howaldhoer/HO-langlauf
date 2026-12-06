"""Auswertung der Open-Meteo-Antwort."""

import importlib.util
import pathlib
from datetime import datetime, timedelta

BASIS = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("wetter", BASIS.parent / "custom_components/langlauf_allgaeu/quellen/wetter.py")
wt = importlib.util.module_from_spec(spec)
spec.loader.exec_module(wt)

START = datetime(2026, 12, 3)
JETZT = datetime(2026, 12, 6, 10, 45)


def antwort(schnee_h=None, regen_h=None, temp=-2.0, tiefe=0.3):
    n = 7 * 24
    zeiten = [(START + timedelta(hours=i)).isoformat(timespec="minutes") for i in range(n)]
    schnee = [0.0] * n
    regen = [0.0] * n
    for i, v in (schnee_h or {}).items():
        schnee[i] = v
    for i, v in (regen_h or {}).items():
        regen[i] = v
    tage = [(START + timedelta(days=d)).date().isoformat() for d in range(7)]
    return {
        "elevation": 1100,
        "current": {"temperature_2m": temp, "weather_code": 71, "snow_depth": tiefe},
        "hourly": {"time": zeiten, "temperature_2m": [temp] * n, "snowfall": schnee, "rain": regen, "snow_depth": [tiefe] * n},
        "daily": {"time": tage, "temperature_2m_max": [0] * 7, "temperature_2m_min": [-5] * 7,
                  "snowfall_sum": [0, 0, 0, 0, 0, 0, 18], "rain_sum": [0] * 7, "weather_code": [3] * 7},
    }


def test_neuschnee_und_prognose():
    # jetzt = Stunde 82 (6.12. 10:00 ist Index 82); 6 cm in den letzten 24 h, 4 cm davor
    w = wt.auswerten(antwort({80: 6.0, 40: 4.0}), JETZT)
    assert w["neuschnee_24h_cm"] == 6.0 and w["neuschnee_72h_cm"] == 10.0
    assert w["schneehoehe_cm"] == 30
    assert [p["tag"] for p in w["prognose"]] == ["heute", "morgen", "Di", "Mi"]
    assert any("Neuschnee 6 cm" in h for h in w["hinweise"])
    assert any("Mi ca. 18 cm" in h for h in w["hinweise"])
    assert "leichter Schneefall" == w["wetter"]


def test_regen_auf_schnee_und_wenig_schnee():
    w = wt.auswerten(antwort(regen_h={70: 3.0}, tiefe=0.08, temp=1.0), JETZT)
    assert any("Regen auf Schnee" in h for h in w["hinweise"])
    assert any("Wenig Schnee" in h for h in w["hinweise"])
    w0 = wt.auswerten(antwort(tiefe=0.0), JETZT)
    assert any("Kaum Schnee" in h for h in w0["hinweise"])


def test_parameter_mit_hoehe():
    p = wt.parameter([(47.5, 10.5, 1100), (47.7, 10.3, None)])
    assert p["elevation"] == "1100,nan" and p["latitude"] == "47.5000,47.7000"
