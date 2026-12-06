import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu"))
import wachs  # noqa: E402


def w(temp, tmin=None, tmax=None, **k):
    d = {"temperatur": temp, "schneehoehe_cm": 40, "prognose": []}
    if tmin is not None:
        d["prognose"] = [{"tag": "heute", "tmin": tmin, "tmax": tmax}]
    d.update(k)
    return d


def test_stufen():
    assert wachs.tipp(w(-20))["stufe"] == "sehr_kalt"
    assert wachs.tipp(w(-10))["stufe"] == "kalt"
    assert wachs.tipp(w(-5))["stufe"] == "mittel"
    assert wachs.tipp(w(-1))["stufe"] == "um_null"
    assert wachs.tipp(w(4))["stufe"] == "warm"


def test_tagesgang_und_kein_schnee():
    t = wachs.tipp(w(-12, tmin=-12, tmax=-2))  # Laufzeit tagsüber ≈ -5
    assert t["stufe"] == "mittel" and any("Spanne" in h for h in t["hinweise"])
    assert wachs.tipp(w(-5, schneehoehe_cm=2)) is None
    assert wachs.tipp(None) is None


def test_schneearten():
    assert wachs.tipp(w(-4, neuschnee_24h_cm=8))["schnee"] == "Neuschnee"
    e = wachs.tipp(w(-2, neuschnee_72h_cm=0, tmax_24h=3))
    assert e["schnee"] == "Altschnee, eisig" and "klister" in e["klassisch"].lower()
    assert wachs.tipp(w(2, regen_48h_mm=5))["schnee"] == "nass"
    assert any("Luftfeuchte" in h for h in wachs.tipp(w(-1, feuchte=92))["hinweise"])
