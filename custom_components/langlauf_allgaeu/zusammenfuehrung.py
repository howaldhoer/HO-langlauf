"""Zusammenführung von Meldungen mehrerer Quellen (ohne Home-Assistant-Abhängigkeit).

Grundsätze
----------
1. Jede Meldung bleibt mit Quelle, Meldezeitpunkt und Abrufzeitpunkt erhalten.
2. Es gewinnt die frischeste aussagekräftige Meldung; dabei bekommt jede Quelle
   einen Vertrauensabzug in Stunden (STRAFE_H). Eine weniger verlässliche Quelle
   muss also deutlich jünger sein, um eine verlässlichere zu überstimmen.
3. Widersprechen sich aussagekräftige Meldungen, die höchstens WIDERSPRUCH_H
   auseinanderliegen, wird das markiert und das Vertrauen sinkt.
4. Aus Alter, Quelle und Widerspruch ergibt sich ein Vertrauenswert 0..1.
5. Eine fehlende Meldung bedeutet nie „geschlossen“.

Zustände je Technik: "gespurt", "nicht", None (unbekannt).
"""

from __future__ import annotations

from datetime import datetime
from difflib import SequenceMatcher

from .geo import entfernung_km, namens_aehnlichkeit, normiere

QUELLEN = {
    "eigene": {"name": "Eigene Erfahrung", "strafe_h": -12, "faktor": 1.0},
    "loipenportal": {"name": "Loipenportal (SIS, Betreiber)", "strafe_h": 0, "faktor": 1.0},
    "loipen_allgaeu": {"name": "loipen-allgaeu.de", "strafe_h": 6, "faktor": 0.85},
    "allgaeu_de": {"name": "allgaeu.de (Schneebericht)", "strafe_h": 6, "faktor": 0.85},
    "intermaps": {"name": "Hörnerdörfer (Intermaps)", "strafe_h": 12, "faktor": 0.7},
    "oberstdorf": {"name": "Oberstdorf Tourismus (Wintersportbericht)", "strafe_h": 3, "faktor": 0.9},
}
WIDERSPRUCH_H = 24
MAX_ALTER_H = 7 * 24

# Zuordnung Ortsangaben der Quellen -> Gebiete (loipen-allgaeu.de)
ZENTRUM_GEBIET = {
    "Sonthofen": ["sonthofen"],
    "Blaichach": ["gunzesried"],
    "Immenstadt": ["immenstadt", "alpsee", "diepolz_knottenried"],
    "Oberstaufen": ["oberstaufen", "alpsee"],
    "Oberstdorf Sportstätten": ["oberstdorf", "tiefenbach"],
    "Balderschwang": ["balderschwang"],
    "Obermaiselstein": ["obermaiselstein", "fischen"],
    "Fischen": ["fischen", "obermaiselstein"],
    "Bolsterlang": ["bolsterlang"],
    "Ofterschwang": ["ofterschwang"],
}


# ------------------------------------------------------------------ Abgleich
_FUELL = ("loipe", "runde", "rundkurs", "rundloipe")


def kompakt(name: str, gebiet: str | None = None) -> str:
    """'Dorfloipe Balderschwang' (Gebiet balderschwang) -> 'dorf'."""
    t = normiere(name)
    for wort in (gebiet or "").split("_"):
        if len(wort) >= 4:
            t = t.replace(wort, " ")
    t = t.replace(" ", "")
    for f in _FUELL:
        t = t.replace(f, "")
    return t


def zuordnen(
    quell_loipen: list[dict],
    loipen: list[dict],
    korrekturen: dict[str, str] | None = None,
    quelle: str = "",
) -> dict[str, str | None]:
    """Quell-Loipen den eigenen Loipen zuordnen.

    quell_loipen: [{"key", "name", "gebiete": [...], "punkte": [[lat,lon],...] | None}]
    loipen:       [{"id", "gebiet", "name", "lat", "lon"}]
    Rückgabe: {quell_key: loipen_id | None}
    """
    korrekturen = korrekturen or {}
    nach_gebiet: dict[str, list[dict]] = {}
    for l in loipen:
        nach_gebiet.setdefault(l["gebiet"], []).append(l)
    ergebnis: dict[str, str | None] = {}
    for q in quell_loipen:
        k = f"{quelle}:{q['key']}"
        if k in korrekturen:
            ergebnis[q["key"]] = korrekturen[k] or None
            continue
        best, best_s = None, 0.0
        for g in q.get("gebiete") or []:
            for l in nach_gebiet.get(g, []):
                if normiere(l["name"]) == normiere(q["name"]):
                    s = 1.2
                else:
                    s = max(namens_aehnlichkeit(l["name"], q["name"]), namens_aehnlichkeit(q["name"], l["name"]))
                    a, b = kompakt(q["name"], g), kompakt(l["name"], g)
                    if len(a) >= 4 and len(b) >= 4:
                        r = SequenceMatcher(None, a, b).ratio()
                        if r >= 0.8:
                            s = max(s, r)
                # Länge als Indiz: deutlich verschieden -> Abzug, sehr ähnlich -> Bonus
                if q.get("km") and l.get("km"):
                    verh = max(q["km"], l["km"]) / max(0.1, min(q["km"], l["km"]))
                    if verh > 2.5:
                        s -= 0.3
                    elif verh < 1.2:
                        s += 0.1
                # Bonus, wenn der Startpunkt nah an der offiziellen Strecke liegt
                if q.get("punkte") and l.get("lat") is not None:
                    d = min(entfernung_km(l["lat"], l["lon"], p[0], p[1]) for p in q["punkte"][:: max(1, len(q["punkte"]) // 30)])
                    if d < 0.4:
                        s += 0.25
                if s > best_s:
                    best, best_s = l["id"], s
        ergebnis[q["key"]] = best if best_s >= 0.5 else None
    return ergebnis


# ---------------------------------------------------------------- Bewertung
def _alter_h(iso: str | None, jetzt: datetime) -> float | None:
    if not iso:
        return None
    try:
        return (jetzt - datetime.fromisoformat(iso)).total_seconds() / 3600
    except ValueError:
        return None


def _frische_faktor(alter_h: float) -> float:
    if alter_h <= 24:
        return 1.0
    if alter_h <= 48:
        return 0.85
    if alter_h <= MAX_ALTER_H:
        return 0.5
    return 0.15


def frische_stufe(alter_h: float | None) -> str:
    if alter_h is None:
        return "keine"
    if alter_h <= 48:
        return "aktuell"
    if alter_h <= MAX_ALTER_H:
        return "aelter"
    return "veraltet"


def _aussagekraeftig(m: dict) -> bool:
    return m.get("skating") is not None or m.get("klassisch") is not None


def _widerspricht(a: dict, b: dict) -> bool:
    if a.get("teilweise") or b.get("teilweise"):
        return False  # „teilweise gespurt“ und „nicht gespurt“ schließen sich nicht aus
    for t in ("skating", "klassisch"):
        if a.get(t) and b.get(t) and a[t] != b[t]:
            return True
    return False


def zusammenfuehren(meldungen: list[dict], jetzt: datetime) -> dict:
    """Meldungen einer Loipe zu einem Ergebnis zusammenführen.

    meldung: {"quelle", "skating", "klassisch", "gemeldet_am", "text", "zuletzt_gespurt", ...}
    """
    bewertet = []
    for m in meldungen:
        alter = _alter_h(m.get("gemeldet_am"), jetzt)
        q = QUELLEN.get(m["quelle"], {"strafe_h": 12, "faktor": 0.6})
        bewertet.append({**m, "alter_h": alter, "rang": (alter if alter is not None else 1e9) + q["strafe_h"]})
    bewertet.sort(key=lambda m: m["rang"])

    kandidaten = [m for m in bewertet if _aussagekraeftig(m) and m["alter_h"] is not None]
    sieger = kandidaten[0] if kandidaten else None
    widerspruch = []
    if sieger:
        for m in kandidaten[1:]:
            if abs((m["alter_h"] or 0) - sieger["alter_h"]) <= WIDERSPRUCH_H and _widerspricht(sieger, m):
                widerspruch.append(m["quelle"])

    if not sieger:
        juengste = min((m["alter_h"] for m in bewertet if m["alter_h"] is not None), default=None)
        return {
            "skating": None,
            "klassisch": None,
            "quelle": None,
            "alter_h": juengste,
            "frische": frische_stufe(juengste),
            "vertrauen": 0.0,
            "widerspruch": [],
            "meldungen": bewertet,
        }

    alter = sieger["alter_h"]
    vertrauen = _frische_faktor(alter) * QUELLEN.get(sieger["quelle"], {"faktor": 0.6})["faktor"]
    if widerspruch:
        vertrauen *= 0.6
    veraltet = alter > MAX_ALTER_H
    return {
        "skating": None if veraltet else sieger.get("skating"),
        "klassisch": None if veraltet else sieger.get("klassisch"),
        "quelle": sieger["quelle"],
        "alter_h": alter,
        "frische": frische_stufe(alter),
        "vertrauen": round(vertrauen, 2),
        "widerspruch": widerspruch,
        "zuletzt_gespurt": next((m.get("zuletzt_gespurt") for m in bewertet if m.get("zuletzt_gespurt")), None),
        "hinweis": sieger.get("text"),
        "teilweise": bool(sieger.get("teilweise")) and not veraltet,
        "km_praepariert": sieger.get("km_praepariert"),
        "meldungen": bewertet,
    }


def teil_zusatz(ergebnis: dict, status: str) -> str:
    """„ – teilweise (2,0 km)“, wenn die entscheidende Meldung nur einen Teil gespurt meldet."""
    if not ergebnis.get("teilweise") or status not in ("skating_gespurt", "nur_klassisch"):
        return ""
    km = ergebnis.get("km_praepariert")
    return f" – teilweise ({str(km).replace('.', ',')} km)" if km else " – teilweise"


def status_schluessel(ergebnis: dict, hat_skating: bool, hat_klassisch: bool) -> str:
    """Ergebnis -> Kartenstatus (skating_gespurt, nur_klassisch, nicht_gespurt, unbekannt, keine_meldung)."""
    if ergebnis["frische"] == "keine":
        return "keine_meldung"
    sk, kl = ergebnis["skating"], ergebnis["klassisch"]
    if sk == "gespurt" and hat_skating:
        return "skating_gespurt"
    if kl == "gespurt" and hat_klassisch:
        return "nur_klassisch"
    if sk == "nicht" or kl == "nicht":
        return "nicht_gespurt"
    return "unbekannt"


def sammelmeldung(teile: list[dict]) -> dict:
    """Mehrere Teilstrecken einer Quelle zu einer Meldung für die Sammel-Loipe verdichten."""
    zeiten = [t["gemeldet_am"] for t in teile if t.get("gemeldet_am")]

    def verdichte(tech):
        werte = [t.get(tech) for t in teile if t.get(tech)]
        if not werte:
            return None
        return "gespurt" if "gespurt" in werte else "nicht"

    offen = sum(1 for t in teile if "gespurt" in (t.get("skating"), t.get("klassisch")))
    return {
        **teile[0],
        "skating": verdichte("skating"),
        "klassisch": verdichte("klassisch"),
        "gemeldet_am": max(zeiten) if zeiten else None,
        "ebene": "Sammelmeldung aus Teilstrecken",
        "text": f"{offen} von {len(teile)} Teilstrecken laut Quelle gespurt/offen",
        "quell_name": ", ".join(t.get("quell_name") or "?" for t in teile),
        "zuletzt_gespurt": max((t.get("zuletzt_gespurt") for t in teile if t.get("zuletzt_gespurt")), default=None),
    }


# --------------------------------------------------- Meldungen je Quelle bauen
def meldung_loipen_allgaeu(loipe: dict, gebiet_meldung: dict | None) -> dict | None:
    if not gebiet_meldung or not gebiet_meldung.get("gemeldet_am"):
        return None

    def wert(v):
        return "gespurt" if v is True else "nicht" if v is False else None

    return {
        "quelle": "loipen_allgaeu",
        "ebene": "loipe (Zeitstempel je Gebiet)",
        "skating": wert(loipe.get("skating_gespurt")) if (loipe.get("skating_km") or loipe.get("hat_skating")) else None,
        "klassisch": wert(loipe.get("klassisch_gespurt")) if loipe.get("klassisch_km") else None,
        "gemeldet_am": gebiet_meldung["gemeldet_am"],
        "abgerufen_am": gebiet_meldung.get("abgerufen_am"),
        "text": None,
    }


def meldung_loipenportal(q: dict, abgerufen_am: str | None) -> dict:
    sk = kl = None
    if q["status"] in ("offen", "hinweis"):
        hinweis = q.get("technik_hinweis") or {}
        sk = "gespurt" if q["skating"] and not hinweis.get("nur_klassisch") else ("nicht" if q["skating"] else None)
        kl = "gespurt" if q["klassisch"] and not hinweis.get("nur_skating") else ("nicht" if q["klassisch"] else None)
    elif q["status"] == "geschlossen":
        sk = "nicht" if q["skating"] else None
        kl = "nicht" if q["klassisch"] else None
    elif q.get("zuletzt_gespurt") and q.get("bemerkung"):
        # "Status unbekannt", aber mit Präparierungshinweis: nur Hinweis, keine Statusaussage
        pass
    return {
        "quelle": "loipenportal",
        "ebene": "loipe",
        "skating": sk,
        "klassisch": kl,
        "gemeldet_am": q.get("gemeldet_am"),
        "abgerufen_am": abgerufen_am,
        "zuletzt_gespurt": q.get("zuletzt_gespurt"),
        "text": " ".join(x for x in (q.get("status_text"),) if x) or None,
        "quell_name": q["name"],
    }


def meldung_intermaps(q: dict, seitenstand: str | None, abgerufen_am: str | None, hat_skating: bool, hat_klassisch: bool) -> dict:
    wert = {"offen": "gespurt", "geschlossen": "nicht"}.get(q["status"])
    return {
        "quelle": "intermaps",
        "ebene": "loipe (nur Seitenzeitstempel)",
        "skating": wert if hat_skating else None,
        "klassisch": wert if hat_klassisch else None,
        "gemeldet_am": seitenstand,
        "abgerufen_am": abgerufen_am,
        "text": None,
        "quell_name": q["name"],
    }


def meldung_oberstdorf(q: dict, seitenstand: str | None, abgerufen_am: str | None, hat_skating: bool, hat_klassisch: bool,
                       info_technik: tuple[bool | None, bool | None] = (None, None)) -> dict:
    """Oberstdorfer Wintersportbericht: offen/teilweise -> gespurt, zu -> nicht; „keine“ = ohne Aussage.

    Steht im INFO-Text die Technik (FT/KT), gilt sie für die gespurte Teilstrecke.
    """
    wert = {"offen": "gespurt", "teilweise": "gespurt", "geschlossen": "nicht"}.get(q["status"])
    sk_info, kl_info = info_technik
    sk = hat_skating if sk_info is None or wert != "gespurt" else sk_info
    kl = hat_klassisch if kl_info is None or wert != "gespurt" else kl_info
    teil = q["status"] == "teilweise"
    text = q.get("info")
    if teil and not text:
        text = "Teilweise präpariert"
    return {
        "quelle": "oberstdorf",
        "ebene": "loipe (Berichtszeitpunkt)",
        "skating": (wert if sk else ("nicht" if wert == "gespurt" and hat_skating else None)) if wert else None,
        "klassisch": (wert if kl else ("nicht" if wert == "gespurt" and hat_klassisch else None)) if wert else None,
        "gemeldet_am": seitenstand,
        "abgerufen_am": abgerufen_am,
        "text": text,
        "teilweise": teil,
        "km_praepariert": q.get("km_praepariert") if teil else None,
        "quell_name": q["name"],
    }


def meldung_allgaeu_de(q: dict, abgerufen_am: str | None) -> dict:
    """allgaeu.de: Status je Loipe; Zeitpunkt = letzte Änderung des Eintrags (Ortszeit)."""
    wert = {"offen": "gespurt", "geschlossen": "nicht"}.get(q["status"])
    return {
        "quelle": "allgaeu_de",
        "ebene": "loipe",
        "skating": wert if q.get("skating") else None,
        "klassisch": wert if q.get("klassisch") else None,
        "gemeldet_am": q.get("aktualisiert"),
        "abgerufen_am": abgerufen_am,
        "zuletzt_gespurt": q.get("gespurt_am"),
        "text": q.get("hinweis"),
        "quell_name": q["name"],
    }


_TECHNIK_WORTE = {"klassisch", "classic", "skating", "skate", "kl", "sk", "und"}


def technik_basis(name: str) -> str:
    """'Grän Rundloipe Klassisch' / '… [kl + sk]' -> 'gran rundloipe' (ohne Technikangaben)."""
    return " ".join(w for w in normiere(name).split() if w not in _TECHNIK_WORTE)


def technik_kombiniert(teile: list[dict]) -> dict:
    """Je Technik getrennt gemeldete Varianten derselben Loipe zu einer Meldung vereinen."""
    def juengste(feld: str) -> dict | None:
        mit = [t for t in teile if t.get(feld) is not None]
        return max(mit, key=lambda t: t.get("gemeldet_am") or "") if mit else None

    sk, kl = juengste("skating"), juengste("klassisch")
    basis = max(teile, key=lambda t: t.get("gemeldet_am") or "")
    texte = [t["text"] for t in teile if t.get("text")]
    return {
        **basis,
        "skating": sk["skating"] if sk else None,
        "klassisch": kl["klassisch"] if kl else None,
        "gemeldet_am": max((t.get("gemeldet_am") or "" for t in teile), default="") or None,
        "zuletzt_gespurt": max((t.get("zuletzt_gespurt") for t in teile if t.get("zuletzt_gespurt")), default=None),
        "text": " · ".join(dict.fromkeys(texte)) or None,
        "quell_name": ", ".join(t.get("quell_name") or "?" for t in teile),
        "ebene": "loipe (je Technik getrennt gemeldet)",
    }
