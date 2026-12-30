"""Extension 06: recurring hotspots. Deterministic, explainable, recomputed on every read.

Report clusters are inferred from time and confirmed incident-group membership.
A recurrence signal requires a later same-family report after a citizen-confirmed
closure. Time gaps alone do not establish a repair or a distinct recurrence.
Synthetic history is context, not citizen-confirmed repair evidence.
"""
import difflib
import hashlib
import json
import re
from datetime import date, datetime, timedelta, timezone

from backend.core.database import transaction

SAME_INCIDENT_DAYS, MAX_INCIDENT_DAYS, PERSISTENCE_GAP_DAYS = 7, 14, 14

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


def _moment(stamp):
    value = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    return value.astimezone(timezone.utc) if value.tzinfo else value.replace(tzinfo=timezone.utc)


def _before(first, second):
    """Do not invent within-day ordering for date-only historical evidence."""
    if not first or not second:
        return False
    if (len(first) == 10 or len(second) == 10) and _day(first) == _day(second):
        return False
    return _moment(first) < _moment(second)


def _confirmed_repair(report):
    # Only explicit citizen-confirmed closure of a live workflow case qualifies.
    # Historic resolution dates and officer completion claims are context only.
    stamp = report.get("repaired")
    return stamp if (report["source"] == "live"
                     and report.get("repair_status") == "citizen_confirmed"
                     and stamp and _moment(report["submitted"]) <= _moment(stamp)) else None


def episodes(reports):
    """Split report clusters; a fresh report after closure overrides stale groups."""
    result, seen = [], []
    for r in sorted(reports, key=lambda x: (_moment(x["submitted"]), x["id"])):
        current = result[-1] if result else None
        if current:
            same_group = r["group"] and any(x["group"] == r["group"] for x in current)
            distinct_groups = (r["group"] and any(x["group"] for x in current)
                               and not same_group)
            # A confirmed closure between the last report and this one is a
            # boundary even if the earlier incident group is still active.
            repaired = any(
                (stamp := _confirmed_repair(x))
                and _moment(current[-1]["submitted"]) <= _moment(stamp)
                and _before(stamp, r["submitted"])
                for x in seen
            )
            near = ((_day(r["submitted"]) - _day(current[-1]["submitted"])).days <= SAME_INCIDENT_DAYS
                    and (_day(r["submitted"]) - _day(current[0]["submitted"])).days <= MAX_INCIDENT_DAYS)
            if not repaired and (same_group or (near and not distinct_groups)):
                current.append(r)
            else:
                result.append([r])
        else:
            result.append([r])
        seen.append(r)
    return result


def assess(area, theme, reports, today):
    groups = episodes(reports)
    returns, earlier, consumed = [], [], set()
    for index, group in enumerate(groups):
        # A repaired road alone is not evidence that an earlier water leak
        # was fixed. Require a same-family return. One link per family/cluster.
        for family in sorted({r["family"] for r in group if r["source"] == "live"}):
            later = next(r for r in group if r["family"] == family and r["source"] == "live")
            candidates = [(stamp, r, prior_index) for prior_index, r in earlier
                          if r["family"] == family
                          and (stamp := _confirmed_repair(r))
                          and _before(stamp, later["submitted"])]
            if candidates:
                stamp, prior, prior_index = max(candidates, key=lambda pair: (_moment(pair[0]), pair[1]["id"]))
                # Further reports after the same repair are not additional returns.
                episode_key = (prior_index, family)
                if episode_key in consumed:
                    continue
                consumed.add(episode_key)
                returns.append({"earlier_id": prior["id"], "confirmed_on": stamp[:10],
                                "later_id": later["id"], "reported_on": later["submitted"][:10],
                                "family": family})
        earlier.extend((index, r) for r in group)
    recurring = bool(returns)
    elapsed = (_day(groups[-1][-1]["submitted"]) - _day(groups[0][0]["submitted"])).days
    classification = ("recurring" if recurring else "persistent_or_unverified"
                      if len(groups) > 1 or elapsed >= PERSISTENCE_GAP_DAYS else "repeat_reports")
    label, department, action = THEMES[theme]
    # A review belongs to the exact evidence, not just the first report of each cluster.
    signature_data = [[{k: x.get(k) for k in ("id", "submitted", "locality", "family", "source",
                                              "repaired", "reported_repair", "repair_status", "group")}
                       for x in g] for g in groups]
    base = {
        "key": f"{area}|{theme}", "area": area.title(), "theme": theme, "recurring": recurring,
        "classification": classification, "report_count": len(reports), "incident_count": len(groups),
        "return_evidence": returns,
        "incidents": [{"first": g[0]["submitted"][:10], "last": g[-1]["submitted"][:10],
                       "repaired": max((stamp[:10] for x in g if (stamp := _confirmed_repair(x))), default=None),
                       "cases": [{k: x[k] for k in ("id", "locality", "family", "source")} |
                                 {"date": x["submitted"][:10],
                                  "confirmed_repair": stamp[:10] if (stamp := _confirmed_repair(x)) else None,
                                  "reported_repair": x["reported_repair"][:10] if x.get("reported_repair") else None,
                                  "repair_status": x.get("repair_status", "not_recorded")} for x in g]} for g in groups],
        "signature": hashlib.sha256(json.dumps(signature_data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16],
    }
    doubts = ["Locality is free text; the exact spots may differ (no verified GPS).",
              "Issue type is inferred from wording and needs officer confirmation."]
    if not recurring:
        if classification == "repeat_reports":
            return base | {"title": "One likely incident, multiple reports",
                           "why": f"{len(reports)} closely grouped reports; no confirmed repair followed by a new report."}
        return base | {
            "title": "Possible persistent or unverified repeat problem",
            "why": (f"Reports span {elapsed} days across {len(groups)} report cluster(s). "
                    "No citizen-confirmed earlier repair followed by a same-type report was found. "
                    "The original issue may still be unfixed; time alone does not prove recurrence."),
            "uncertainty": doubts + ["Officer completion, silence, disputed repairs and historical resolution dates "
                                     "do not establish citizen confirmation."],
        }
    confirmed_clusters = sum(any(_confirmed_repair(r) for r in g) for g in groups)
    score = (confirmed_clusters >= 2) + bool(returns) + (theme == "underground")
    return base | {
        "title": label, "confidence": "High" if score == 3 else "Medium" if score else "Low",
        "why": (f"{len(groups)} report clusters over {elapsed} days; "
                f"{len(returns)} later same-type report cluster(s) follow a citizen-confirmed closure."),
        "uncertainty": doubts + ["Citizen confirmation is a workflow record, not independent physical proof of repair.",
                                  "A shared root cause is a hypothesis until a field inspection.",
                                  "Confidence is a rule-based evidence indicator, not a calibrated probability."],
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
    rows = db.execute("""SELECT t.id,t.locality,t.complaint,t.status,
        (SELECT MIN(created) FROM events WHERE ticket=t.id AND note='Complaint submitted') AS submitted,
        (SELECT created FROM events WHERE ticket=t.id AND note LIKE 'Awaiting confirmation%' ORDER BY seq DESC LIMIT 1) AS reported_repair,
        (SELECT CASE WHEN note='Closed' OR note LIKE 'Closed — %' THEN created END
         FROM events WHERE ticket=t.id AND actor='Citizen'
         AND (note='Closed' OR note LIKE 'Closed — %' OR note='Reopened' OR note LIKE 'Reopened — %')
         ORDER BY seq DESC LIMIT 1) AS citizen_closed,
        (SELECT group_id FROM incident_members m JOIN incident_groups g ON g.id=m.group_id
          WHERE m.ticket=t.id AND g.state='active') AS grp
        FROM tickets t WHERE NOT EXISTS
        (SELECT 1 FROM policy_runs p WHERE p.ticket=t.id AND p.restricted=1)""").fetchall()
    reports = []
    for r in rows:
        if not r["submitted"] or not (family := classify(r["complaint"])):
            continue
        repaired = r["citizen_closed"] if r["status"] == "Closed" else None
        status = ("citizen_confirmed" if repaired else "disputed" if r["status"] == "Reopened"
                  else "awaiting_confirmation" if r["status"] == "Awaiting confirmation"
                  else "not_recorded")
        reports.append({"id": r["id"], "locality": r["locality"], "family": family,
                        "submitted": r["submitted"], "repaired": repaired,
                        "reported_repair": r["reported_repair"], "repair_status": status,
                        "group": r["grp"], "source": "live"})
    return reports


def _history():
    """Synthetic organiser history as context; not verified citizen closure."""
    try:
        from backend.services import datasets
        rows = datasets.load_datasets().history
    except Exception:
        return []
    return [{"id": r["grievance_id"], "locality": r["broad_location_locality"], "family": family,
             "submitted": r["submission_date"], "repaired": None,
             "reported_repair": r["resolution_date"] or None,
             "repair_status": "historical_reported" if r["resolution_date"] else "not_recorded",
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
    samples += [("JS-DEMO-H08", "Demo Market Lane", leak, 95, None),
                ("JS-DEMO-H09", "Demo Market Lane", leak, 3, None)]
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
