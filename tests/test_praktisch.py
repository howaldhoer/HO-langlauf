import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu"))
import praktisch as pk  # noqa: E402


def test_saetze_aus_beschreibung():
    g = {"beschreibung": "Eines der schneesichersten Hochtäler. Recht sonnig. Kostenlose Benutzung mit Hoernerdoerfer-Gaestecard, ansonsten gebuehrenpflichtig. P meist gebührenpflichtig!",
         "url": "http://www.loipen-allgaeu.de/x"}
    p = pk.fuer_gebiet(g, None)
    assert p["gebuehr"].startswith("Kostenlose Benutzung") and "P meist" not in p["gebuehr"]
    assert p["parken"] == "P meist gebührenpflichtig!"
    assert p["gebuehr_quelle"] == "loipen-allgaeu.de"


def test_kuratiert_hat_vorrang():
    p = pk.fuer_gebiet({"beschreibung": "Loipengebuehr 5,- Euro"}, {"gebuehr": "10 € pro Tag", "kostenlos": False, "quelle": "TVB"})
    assert p["gebuehr"] == "10 € pro Tag" and p["kostenlos"] is False and p["gebuehr_quelle"] == "TVB"
    assert pk.fuer_gebiet({"beschreibung": "Schöne Loipen."}, None)["gebuehr"] is None


def test_abkuerzungen_und_loipenplan():
    g = {"beschreibung": "Für 1,50 Euro ist bei der Tourist Info ein Loipenplan erhältlich. Für die Benutzung wird ein Beitrag von 2,00 EUR / Tag bzw. 20 EUR / Saison erhoben. Schön."}
    assert pk.fuer_gebiet(g, None)["gebuehr"] == "Für die Benutzung wird ein Beitrag von 2,00 EUR / Tag bzw. 20 EUR / Saison erhoben."
