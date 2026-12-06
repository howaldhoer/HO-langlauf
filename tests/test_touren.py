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
    assert "GEHEIM" not in at.GPX.format(oa=t["oa_id"])
    assert at.ort_und_name(t["name"]) == ("Argenbühl", "Eisenharzer Moosloipe")
    assert at.parse_tour("<html>ohne Link</html>", "x") is None


def test_tour_beschreibung_anfahrt_parken():
    seite = (
        '<script type="application/ld+json">[{"@type":"TouristAttraction","name":"Alpenblickloipe in Moosbach (S2)",'
        '"geo":{"latitude":47.638,"longitude":10.352},"description":"Aussichtsreiche leichte Loipe mit Blick zum Grünten bei Moosbach. \\n Gespurt wird skating und - bei ausreichender Schneelage - auch klassisch. \\n"}]</script>'
        '<h3>Anfahrt</h3><p>von der A980 über Sulzberg nach Moosbach, von dort rechts 300 m Richtung Waitzis</p>'
        '<h3>Parken</h3><p>am Wanderparkplatz Waitzis</p>'
        '<a href="https://www.outdooractive.com/download.tour.gpx?i=1531836&amp;key=x">GPX</a>'
    )
    t = at.parse_tour(seite, "alpenblickloipe-in-moosbach-s2")
    assert t["beschreibung"].startswith("Aussichtsreiche leichte Loipe") and "\n" not in t["beschreibung"]
    assert t["parken"] == "am Wanderparkplatz Waitzis"
    assert t["anfahrt"].startswith("von der A980")


def test_outdooractive_text():
    import importlib.util as iu
    sp_ = iu.spec_from_file_location("oat", BASIS.parent / "custom_components/langlauf_allgaeu/quellen/outdooractive_text.py")
    oat = iu.module_from_spec(sp_)
    sp_.loader.exec_module(oat)
    seite = ('<meta property="og:description" content="Das sch&ouml;ne Dorf Eglofs l&auml;dt nicht nur zum Verweilen ein." />'
             '<div class="oax_directions oax_marg_bottom_30">\n<div class="oax-full-text oax_pre_wrap">Mit leichtem Anstieg über Heuberg führt die Runde über Hofs.</div>')
    t = oat.parse(seite)
    assert t["kurz"] == "Das schöne Dorf Eglofs lädt nicht nur zum Verweilen ein."
    assert t["weg"].startswith("Mit leichtem Anstieg")
    assert oat.parse('<meta property="og:description" content="" />') == {"kurz": None, "weg": None}
