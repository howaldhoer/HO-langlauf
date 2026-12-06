"""allgaeu.de-Touren (Outdooractive-Nummer, Lage, Name)."""

import importlib.util
import pathlib

BASIS = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("at", BASIS.parent / "custom_components/langlauf_allgaeu/quellen/allgaeu_touren.py")
at = importlib.util.module_from_spec(spec)
spec.loader.exec_module(at)

TOUR = """<html><head><title>Argenbühl - Eisenharzer Moosloipe - Allgäu</title>
<script type="application/ld+json">[{"@context":"http:\\/\\/schema.org","@type":"TouristAttraction","name":"Argenb\\u00fchl - Eisenharzer Moosloipe","geo":{"@type":"GeoCoordinates","latitude":47.678507,"longitude":9.971573},"description":"Eine leichte Tour (klassisch\\/skating) von ca. 4,5 km."}]</script>
</head><body><span>Distanz</span><span>5,3 km</span>
<a href="https://www.outdooractive.com/download.tour.gpx?i=1557243&amp;key=GEHEIM&amp;project=api-allgaeu">GPX</a></body></html>"""


def test_liste():
    seite = '<a href="/touren/adlerhorst-loipe">x</a><a href="https://www.allgaeu.de/touren/buehler-loipe">y</a><a href="/touren/adlerhorst-loipe">z</a>'
    assert at.parse_liste(seite) == ["adlerhorst-loipe", "buehler-loipe"]


def test_tour():
    t = at.parse_tour(TOUR, "argenbuehl-eisenharzer-moosloipe")
    assert t["oa_id"] == "1557243" and t["name"] == "Argenbühl - Eisenharzer Moosloipe"
    assert abs(t["lat"] - 47.678507) < 1e-6 and t["laenge_km"] == 5.3
    assert t["skating"] is True and t["klassisch"] is True
    assert "GEHEIM" not in at.GPX.format(oa=t["oa_id"])
    assert at.ort_und_name(t["name"]) == ("Argenbühl", "Eisenharzer Moosloipe")
    assert at.parse_tour("<html>ohne Link</html>", "x") is None
