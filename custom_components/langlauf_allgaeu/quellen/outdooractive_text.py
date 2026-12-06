"""Kurztext und Wegbeschreibung einer Outdooractive-Tour (Freigabe des Anbieters liegt vor)."""
from __future__ import annotations

import html as html_lib
import re

SEITE = "https://www.outdooractive.com/de/r/{oa}"
_OG = re.compile(r'<meta\s+property="og:description"\s+content="([^"]*)"', re.I)
_WEG = re.compile(r'class="oax_directions[^"]*"[^>]*>\s*<div class="oax-full-text[^"]*"[^>]*>(.*?)</div>', re.S)


def _kurz(text: str | None, max_zeichen: int) -> str | None:
    if not text:
        return None
    t = html_lib.unescape(re.sub(r"<[^>]+>", " ", text))
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) <= max_zeichen:
        return t or None
    schnitt = t[:max_zeichen]
    satz = max(schnitt.rfind(". "), schnitt.rfind("! "), schnitt.rfind("? "))
    return (schnitt[: satz + 1] if satz > max_zeichen * 0.5 else schnitt.rsplit(" ", 1)[0] + " …").strip()


def parse(seite: str) -> dict:
    og = _OG.search(seite)
    weg = _WEG.search(seite)
    return {"kurz": _kurz(og.group(1) if og else None, 300), "weg": _kurz(weg.group(1) if weg else None, 450)}
