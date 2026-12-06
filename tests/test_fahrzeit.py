import importlib.util
import pathlib

_spec = importlib.util.spec_from_file_location(
    "fz", pathlib.Path(__file__).resolve().parent.parent / "custom_components/langlauf_allgaeu/quellen/fahrzeit.py")
fz = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fz)


def test_anfrage_und_auswertung():
    url, p = fz.anfrage((47.70, 10.34), [(47.69, 10.34), (47.50, 10.52)])
    assert url.endswith("10.34000,47.70000;10.34000,47.69000;10.52000,47.50000") and p["sources"] == "0"
    erg = fz.auswerten({"code": "Ok", "durations": [[0, 420.0, 2460.0]], "distances": [[0, 3100.0, 38400.0]]}, 2)
    assert erg == [(7, 3.1), (41, 38.4)]
    assert fz.auswerten({"code": "Ok", "durations": [[0, None]], "distances": [[0, None]]}, 1) == [(None, None)]
