"""Synthetic gazetteer of well-known Dubai / Abu Dhabi areas (public landmarks, no personal data)."""
import difflib
from .models import Place

_PLACES = [
    Place("Dubai Healthcare City", 25.2330, 55.3200, "Umm Hurair"),
    Place("DIFC Gate Village", 25.2140, 55.2796, "DIFC"),
    Place("DIFC", 25.2140, 55.2796, "DIFC"),
    Place("Jumeirah Beach Road, Jumeirah 1", 25.2300, 55.2640, "Jumeirah"),
    Place("Jumeirah", 25.2300, 55.2640, "Jumeirah"),
    Place("Dubai Mall", 25.1972, 55.2744, "Downtown"),
    Place("Dubai Marina", 25.0800, 55.1403, "Marina"),
    Place("Dubai Internet City", 25.0970, 55.1640, "Al Sufouh"),
    Place("Dubai Airport Terminal 3", 25.2480, 55.3590, "Garhoud"),
    Place("Business Bay", 25.1850, 55.2630, "Business Bay"),
    Place("Al Quoz", 25.1420, 55.2330, "Al Quoz"),
    Place("Deira City Centre", 25.2530, 55.3310, "Deira"),
    Place("Yas Island", 24.4672, 54.6030, "Abu Dhabi"),
    Place("Abu Dhabi Corniche", 24.4800, 54.3370, "Abu Dhabi"),
    Place("ADGM Al Maryah Island", 24.5010, 54.3900, "Abu Dhabi"),
    Place("Synthetic Home (demo)", 25.1100, 55.2000, "Al Barsha"),
    Place("Synthetic Office (demo)", 25.1850, 55.2600, "Business Bay"),
]
GAZETTEER = {p.name.lower(): p for p in _PLACES}


def resolve(query: str):
    """Return (best_place_or_None, candidates). Exact/contains match wins; otherwise fuzzy candidates
    which the caller should confirm with the user ("Do you mean ...?")."""
    q = query.strip().lower()
    if not q:
        return None, []
    if q in GAZETTEER:
        return GAZETTEER[q], []
    contains = [p for k, p in GAZETTEER.items() if q in k or k in q]
    uniq = list({p.name: p for p in contains}.values())
    if len(uniq) == 1:
        return uniq[0], []
    if len(uniq) > 1:
        # prefer the one whose name is the shortest superset match; still ask the user
        return None, uniq[:3]
    names = difflib.get_close_matches(q, list(GAZETTEER), n=3, cutoff=0.6)
    if not names:  # token-level typo match, e.g. "marnia" ~ "marina"
        qt = q.split()
        for k in GAZETTEER:
            if any(difflib.SequenceMatcher(None, a, b).ratio() >= 0.75 for a in qt for b in k.split() if len(b) > 3):
                names.append(k)
    return None, [GAZETTEER[n] for n in names[:3]]
