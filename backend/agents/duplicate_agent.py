"""Agent 04 — local semantic, broad-locality and time-window comparison.
Similarity values are heuristics, not probabilities. Human confirmation is required.
"""
from datetime import datetime, timezone
import unicodedata
from backend.agents import memory_agent as memory

MODEL = memory.MODEL
WINDOW_DAYS = 7
SEMANTIC_MIN = .80
LOCALITY_MIN = .75
COMBINED_MIN = .80
WEIGHTS = {"semantic": .65, "locality": .25, "temporal": .10}
MAX_COMPARE = 100
TOP_K = 5
REVIEW_MINUTES = 30


def parse_time(value):
    dt = datetime.fromisoformat(value)
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def tokens(value):
    """Preserve multilingual letter/combining-mark tokens and normalize digits."""
    normalized = unicodedata.normalize("NFKC", value).casefold()
    chars = []
    for ch in normalized:
        kind = unicodedata.category(ch)[0]
        if ch.isdecimal():
            chars.append(str(unicodedata.decimal(ch)))
        else:
            chars.append(ch if kind in "LMN" else " ")
    return set("".join(chars).split())


def locality_similarity(a, b):
    aa, bb = tokens(a), tokens(b)
    if not aa or not bb:
        return 0.
    # Conflicting ward/street numbers mean text alone cannot establish a match.
    digits_a = {t for t in aa if any(c.isdecimal() for c in t)}
    digits_b = {t for t in bb if any(c.isdecimal() for c in t)}
    if digits_a != digits_b and (digits_a or digits_b):
        return 0.
    # A one-word town name alone is too broad to establish same-locality evidence.
    if min(len(aa), len(bb)) < 2:
        return 0.
    return len(aa & bb) / len(aa | bb)


def prefilter(source, candidates):
    shortlist = []
    for candidate in candidates:
        if candidate["id"] == source["id"] or candidate["category_id"] != source["category_id"]:
            continue
        try:
            gap = abs((parse_time(source["submitted_at"]) - parse_time(candidate["submitted_at"])).total_seconds()) / 3600
        except (ValueError, TypeError):
            continue
        geo = locality_similarity(source["locality"], candidate["locality"])
        if gap > WINDOW_DAYS * 24 or geo < LOCALITY_MIN:
            continue
        shortlist.append((candidate, geo, gap))
    shortlist.sort(key=lambda t: (-t[1], t[2], t[0]["id"]))
    return shortlist


def score(source, shortlist, *, embed=None):
    if not shortlist:
        return []
    embed = embed or memory.encode
    # E5 uses the query prefix on both sides of symmetric similarity tasks.
    rows = shortlist[:MAX_COMPARE]
    texts = [source["complaint"], *[x[0]["complaint"] for x in rows]]
    vectors = memory.normalized(embed(texts, "query"), len(texts))
    values = (vectors[1:] @ vectors[0]).tolist()
    result = []
    for (candidate, geo, gap), raw in zip(rows, values):
        semantic = max(-1., min(1., float(raw)))
        temporal = max(0., 1. - gap / (WINDOW_DAYS*24))
        combined = WEIGHTS["semantic"]*semantic+WEIGHTS["locality"]*geo+WEIGHTS["temporal"]*temporal
        if semantic < SEMANTIC_MIN or combined < COMBINED_MIN:
            continue
        result.append({"ticket_id": candidate["id"], "policy_run_id":candidate["policy_run_id"],
                       "semantic":round(semantic,4), "locality":round(geo,4), "temporal":round(temporal,4),
                       "gap_hours":round(gap,2), "score":round(min(1., combined),4)})
    result.sort(key=lambda c: (-c["score"],-c["semantic"],c["ticket_id"]))
    return result[:TOP_K]
