import importlib.util
import pathlib
from datetime import datetime, timezone

_spec = importlib.util.spec_from_file_location(
    "sonne", pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu/sonne.py")
so = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(so)


def test_sonnenstand_mittag_januar():
    az, h = so.sonnenstand(47.7, 10.3, datetime(2027, 1, 15, 11, 20, tzinfo=timezone.utc))
    assert 178 < az < 184
    assert 20 < h < 22.5


def test_freies_gelaende_ist_sonnig():
    hz = {az: 0.0 for az in so.RICHTUNGEN}
    erg = so.bewerten([(47.7, 10.3, hz)])
    assert erg["stufe"] == "sonnig" and erg["stunden"] >= 7


def test_berg_im_sueden_macht_schatten():
    hz = {az: 25.0 for az in so.RICHTUNGEN}
    erg = so.bewerten([(47.4, 10.3, hz)])
    assert erg["stufe"] == "schattig" and erg["stunden"] == 0


def test_horizont_aus_hoehen():
    n = len(so.RICHTUNGEN) * len(so.ENTFERNUNGEN_KM)
    hoehen = [800] + [800] * n
    hoehen[1 + len(so.ENTFERNUNGEN_KM) * 4 + 3] = 1300  # Richtung 180°, 1,5 km: 500 m höher
    hz = so.horizont(hoehen)
    assert hz[180] > 15 and hz[120] == 0
    assert len(so.messpunkte(47.5, 10.2)) == n + 1
