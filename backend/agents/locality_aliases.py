"""Conservative public-locality aliases for the Nanded fictional demo.

The aliases are NOT a geocoder, transliterator or verified government gazetteer.
Only reviewed whole-token phrases are equivalent. Unknown words are retained,
not guessed, removed or fuzzy-matched across scripts. No cloud calls.
"""
import unicodedata

VERSION = "nanded_demo_aliases_v1"

# Keys are canonical public place labels, not citizen identifiers.
# Keep area names distinct even within a city. Extend with reviewed spellings
# when other demo locations are needed; never equate nearby but different sites.
SETTLEMENTS = {
    "nanded": ("नांदेड", "नांदेड़", "नांदेड़", "नान्देड़", "nanded"),
    "ardhapur": ("अर्धापूर", "अर्धापुर"),
    "bhokar": ("भोकर",),
    "biloli": ("बिलोली",),
    "degloor": ("देगलूर", "देगलुर", "deglur"),
    "dharmabad": ("धर्माबाद",),
    "hadgaon": ("हदगाव", "हदगांव"),
    "himayatnagar": ("हिमायतनगर", "हिमायत नगर", "himayat nagar"),
    "kandhar": ("कंधार",),
    "kinwat": ("किनवट",),
    "loha": ("लोहा",),
    "mahur": ("माहूर", "माहुर"),
    "mudkhed": ("मुदखेड",),
    "mukhed": ("मुखेड",),
    "naigaon": ("नायगाव", "नायगांव"),
    "umri": ("उमरी",),
}
AREAS = {
    "chaitanya nagar": ("चैतन्य नगर", "चैतन्यनगर", "chaitanyanagar"),
    "shivaji nagar": ("शिवाजी नगर", "शिवाजीनगर", "shivajinagar"),
    "cidco": ("सिडको", "सीडको"),
    "itwara": ("इतवारा", "इटवारा"),
    "taroda": ("तरोडा", "तरौडा"),
    "vazirabad": ("वजिराबाद", "वझीराबाद", "वजीराबाद", "वज़ीराबाद", "wazirabad"),
    "pathrad": ("पाथरड", "पाथराड"),
}
LABELS = {
    "ward": ("वॉर्ड", "वार्ड", "प्रभाग"),
    "demo": ("डेमो",),
    "sector": ("सेक्टर",),
    "east": ("पूर्व",),
    "west": ("पश्चिम",),
    "north": ("उत्तर",),
    "south": ("दक्षिण",),
}


def raw_tokens(value):
    # Preserve Unicode combining marks and normalize decimal digits.
    normalized = unicodedata.normalize("NFKC", value).casefold()
    chars = []
    for ch in normalized:
        kind = unicodedata.category(ch)[0]
        if ch.isdecimal():
            chars.append(str(unicodedata.decimal(ch)))
        else:
            chars.append(ch if kind in "LMN" else " ")
    return tuple("".join(chars).split())


def _alias_index():
    index = {}
    for kind, table in (("settlement", SETTLEMENTS), ("area", AREAS), ("label", LABELS)):
        for canonical, aliases in table.items():
            target = (raw_tokens(canonical), kind, canonical)
            for alias in (canonical, *aliases):
                key = raw_tokens(alias)
                if key in index and index[key] != target:
                    raise ValueError("Ambiguous locality alias: " + alias)
                index[key] = target
    return index


_INDEX = _alias_index()
_MAX_WORDS = max(map(len, _INDEX))


def normalize(value):
    """Return canonical token set and explicit recognized place-name sets."""
    words = raw_tokens(value)
    result, settlements, areas = [], set(), set()
    i = 0
    while i < len(words):
        # Longest whole phrase first; do not match parts of unknown words.
        for size in range(min(_MAX_WORDS, len(words)-i), 0, -1):
            match = _INDEX.get(words[i:i+size])
            if match is None:
                continue
            canonical, kind, name = match
            result.extend(canonical)
            if kind == "settlement":
                settlements.add(name)
            elif kind == "area":
                areas.add(name)
            i += size
            break
        else:
            result.append(words[i])
            i += 1
    return set(result), settlements, areas
