"""Extension 06: recurring hotspots. Deterministic, explainable, recomputed on every read.

Incident = reports close in time (or in one officer-confirmed group) with no repair between.
Recurring = two or more separate incidents that returned after a repair or 14+ days apart.
"""
import difflib
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone

from backend.core.database import transaction

SAME_INCIDENT_DAYS, MAX_INCIDENT_DAYS, RECURRENCE_GAP_DAYS = 7, 14, 14

# Order matters: "drainage leakage" is drainage, not water supply.
FAMILIES = (
    ("streetlight", r"street ?light|street ?lamp|lamp ?post"),
    ("drainage", r"drain|sewer|sewage|flooding|water ?logg|गटार|नाली"),
    ("water", r"water.{0,20}(leak|pipe|burst)|(leak|burst).{0,20}(water|pipe)|pipe ?line|burst pipe|पाणी.{0,20}गळ|पानी.{0,20}(रिस|लीक)"),
    ("road", r"pot ?hole|road.{0,20}(damag|broken|cav|sink)|(damag|broken|sunk).{0,20}road|खड्ड|गड्ढ"),
    ("garbage", r"garbage|rubbish|waste|कचरा"),
    ("electricity", r"electric|transformer|power ?(cut|outage)"),
)
THEMES = {
    "underground": ("Possible damaged underground pipe", "Water Supply Department",
                    "Leak-detection and pressure test of the pipe before the road is patched again."),
    "water": ("Repeated water leakage", "Water Supply Department", "Inspect pipe joints and pressure along the stretch."),
    "drainage": ("Repeated drainage failure", "Sanitation Department", "Desilt and check the drain line for collapse or undersizing."),
    "road": ("Repeated road damage", "Public Works Department", "Check the road sub-base and water run-off before resurfacing."),
    "streetlight": ("Repeated streetlight failure", "Electricity Department", "Inspect feeder cable, earthing and fittings."),
    "garbage": ("Repeated garbage accumulation", "Sanitation Department", "Review collection route, frequency and bin capacity."),
    "electricity": ("Repeated electrical fault", "Electricity Department", "Inspect poles, lines and transformer loading."),
}
NOISE = r"\b(nanded|maharashtra|india|area|my|in|near|the|colony)\b"


class StaleProposal(Exception):
    pass


def classify(text):
    low = text.casefold()
    return next((name for name, pattern in FAMILIES if re.search(pattern, low)), None)


def area_name(locality):
    for part in locality.casefold().split(","):
        cleaned = " ".join(re.sub(r"[^\w\s\u0900-\u097f]", " ", re.sub(NOISE, " ", part)).split())
        if cleaned:
            return cleaned
    return None  # Only a city name: too broad to call a hotspot.


def match_area(name, known):
    digits = re.findall(r"\d+", name)
    for other in known:
        # "Ward 04" must never merge with "Ward 07".
        if digits == re.findall(r"\d+", other) and difflib.SequenceMatcher(None, name, other).ratio() >= .85:
            return other
    return name


def _day(stamp):
    return date.fromisoformat(stamp[:10])


def episodes(reports):
    """Split time-ordered reports into distinct incidents."""
    result = []
    for r in sorted(reports, key=lambda x: (x["submitted"], x["id"])):
        current = result[-1] if result else None
        if current:
            same_group = r["group"] and any(x["group"] == r["group"] for x in current)
            repaired = any(x["repaired"] and x["repaired"] < r["submitted"] for x in current)
            near = ((_day(r["submitted"]) - _day(current[-1]["submitted"])).days <= SAME_INCIDENT_DAYS
                    and (_day(r["submitted"]) - _day(current[0]["submitted"])).days <= MAX_INCIDENT_DAYS)
            if same_group or (near and not repaired):
                current.append(r)
                continue
        result.append([r])
    return result


def assess(area, theme, reports, today):
    groups = episodes(reports)
    gaps, returns = [], 0
    for before, after in zip(groups, groups[1:]):
        gaps.append((_day(after[0]["submitted"]) - _day(before[-1]["submitted"])).days)
        returns += any(x["repaired"] and x["repaired"] < after[0]["submitted"] for x in before)
    recurring = len(groups) > 1 and bool(returns or max(gaps) >= RECURRENCE_GAP_DAYS)
    label, department, action = THEMES[theme]
    ids = [r["id"] for r in reports]
    base = {
        "key": f"{area}|{theme}", "area": area.title(), "theme": theme, "recurring": recurring,
        "report_count": len(reports), "incident_count": len(groups),
        "incidents": [{"first": g[0]["submitted"][:10], "last": g[-1]["submitted"][:10],
                       "repaired": max((x["repaired"][:10] for x in g if x["repaired"]), default=None),
                       "cases": [{k: x[k] for k in ("id", "locality", "family", "source")} |
                                 {"date": x["submitted"][:10]} for x in g]} for g in groups],
        "signature": hashlib.sha256("|".join(g[0]["id"] for g in groups).encode()).hexdigest()[:16],
    }
    if not recurring:
        why = (f"{len(ids)} reports within {SAME_INCIDENT_DAYS}-day windows with no repair between them: "
               "one incident reported several times, not a recurring problem."
               if len(groups) == 1 else "Separate reports, but too close together and no repair recorded between them.")
        return base | {"title": "One incident, multiple reports", "why": why}
    score = (len(groups) >= 3) + bool(returns) + (theme == "underground")
    doubts = ["Locality is free text; the exact spots may differ (no verified GPS).",
              "Issue type is inferred from wording and needs officer confirmation.",
              "A shared root cause is a hypothesis until a field inspection."]
    if not returns:
        doubts.append("No repair is recorded between incidents, so an old fault may simply be unfixed.")
    else:
        doubts.append("A recorded repair does not prove the work was physically done.")
    return base | {
        "title": label, "confidence": "High" if score == 3 else "Medium" if score else "Low",
        "why": f"{len(groups)} separate incidents, {max(gaps)} days apart at most; {returns} came back after a recorded repair.",
        "uncertainty": doubts,
        "proposal": {"department": department, "action": action, "inspect_by": (today + timedelta(days=7)).isoformat()},
    }


def analyse(reports, today):
    """reports: dicts with id, locality, family, submitted, repaired, group, source."""
    areas, broad = {}, 0
    for r in sorted(reports, key=lambda x: x["source"] != "live"):
        name = area_name(r["locality"])
        if not name:
            broad += r["source"] == "live"
            continue
        if r["source"] != "live":
            name = match_area(name, areas)
            if name not in areas:  # history only supports areas with a current report
                continue
        areas.setdefault(match_area(name, areas), []).append(r)
    found = []
    for area, rows in areas.items():
        families = {r["family"] for r in rows}
        linked = {"water", "road", "drainage"} & families
        underground = "water" in linked and len(linked) > 1
        themed = {}
        for r in rows:
            themed.setdefault("underground" if underground and r["family"] in linked else r["family"], []).append(r)
        found += [assess(area, t, rs, today) for t, rs in themed.items() if len(rs) > 1]
    rank = {"High": 0, "Medium": 1, "Low": 2}
    return {"hotspots": sorted((f for f in found if f["recurring"]), key=lambda f: (rank[f["confidence"]], -f["incident_count"])),
            "not_recurring": [f for f in found if not f["recurring"]], "too_broad": broad}


def _live(db):
    rows = db.execute("""SELECT t.id,t.locality,t.complaint,
        (SELECT MIN(created) FROM events WHERE ticket=t.id AND note='Complaint submitted') AS submitted,
        (SELECT MIN(created) FROM events WHERE ticket=t.id AND note LIKE 'Awaiting confirmation%') AS repaired,
        (SELECT group_id FROM incident_members m JOIN incident_groups g ON g.id=m.group_id
          WHERE m.ticket=t.id AND g.state='active') AS grp
        FROM tickets t WHERE NOT EXISTS
        (SELECT 1 FROM policy_runs p WHERE p.ticket=t.id AND p.restricted=1)""").fetchall()
    return [{"id": r["id"], "locality": r["locality"], "family": family, "submitted": r["submitted"],
             "repaired": r["repaired"], "group": r["grp"], "source": "live"}
            for r in rows if r["submitted"] and (family := classify(r["complaint"]))]


def _history():
    """Synthetic organiser history as supporting evidence; protected rows never included."""
    try:
        from backend.services import datasets
        rows = datasets.load_datasets().history
    except Exception:
        return []
    return [{"id": r["grievance_id"], "locality": r["broad_location_locality"], "family": family,
             "submitted": r["submission_date"], "repaired": r["resolution_date"] or None,
             "group": None, "source": "history"}
            for r in rows if r["sensitive"] == "False" and r["identity_hiding"] == "False"
            and (family := classify(r["complaint_text"]))]


def overview(path):
    now = datetime.now(timezone.utc)
    with transaction(path) as db:
        result = analyse(_live(db) + _history(), now.date())
        reviews = {(r["key"], r["signature"]): dict(r) for r in db.execute("SELECT * FROM hotspot_reviews")}
    for item in result["hotspots"]:
        item["review"] = reviews.get((item["key"], item["signature"]))
        item["new_evidence"] = not item["review"] and any(k == item["key"] for k, _ in reviews)
    result["pending"] = sum(not item["review"] for item in result["hotspots"])
    return result


def review(path, key, signature, decision, note):
    """Officer decision. Repeating it never creates a second inspection."""
    item = next((h for h in overview(path)["hotspots"] if h["key"] == key and h["signature"] == signature), None)
    if not item:
        raise StaleProposal("The evidence changed. Reload and review the updated proposal.")
    with transaction(path, write=True) as db:
        db.execute("INSERT OR IGNORE INTO hotspot_reviews(key,signature,decision,note,proposal) VALUES (?,?,?,?,?)",
                   (key, signature, decision, note.strip(), json.dumps(item["proposal"])))
    return overview(path)


def seed_demo(path):
    now = datetime.now(timezone.utc)
    stamp = lambda days: (now - timedelta(days=days)).strftime("%Y-%m-%d %H:%M:%S")
    leak, hole = "Fictional water pipe leaking on the road.", "Fictional pothole and damaged road."
    # id, locality, complaint, reported days ago, repaired days ago
    samples = [(f"JS-DEMO-H0{i}", "Demo Lake Road", leak, days, None) for i, days in enumerate((3, 3, 2, 2), 1)]
    samples += [("JS-DEMO-H05", "Demo Temple Street", leak, 150, 147),
                ("JS-DEMO-H06", "Demo Temple Street", hole, 80, 76),
                ("JS-DEMO-H07", "Demo Temple Street", leak, 4, None)]
    with transaction(path, write=True) as db:
        for tid, locality, text, reported, repaired in samples:
            added = db.execute("INSERT OR IGNORE INTO tickets(id,locality,complaint,status) VALUES (?,?,?,?)",
                               (tid, locality, text, "Closed" if repaired else "Awaiting review")).rowcount
            if not added:
                continue
            events = [("Citizen", "Complaint submitted", reported)]
            if repaired:
                events += [("Officer", "Awaiting confirmation — Demo repair recorded", repaired), ("Citizen", "Closed", repaired)]
            db.executemany("INSERT INTO events(ticket,actor,note,created) VALUES (?,?,?,?)",
                           [(tid, actor, note, stamp(days)) for actor, note, days in events])
    return overview(path)
