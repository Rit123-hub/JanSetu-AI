from datetime import date
import tempfile
import unittest
from pathlib import Path

from backend.core.database import initialize
from backend.services import hotspots


class HotspotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db = Path(self.temp.name) / "t.db"
        initialize(self.db)
        self.result = hotspots.seed_demo(self.db)

    def tearDown(self):
        self.temp.cleanup()

    def test_one_leak_many_reports_is_not_recurring(self):
        item = next(x for x in self.result["not_recurring"] if x["area"] == "Demo Lake Road")
        self.assertEqual((item["report_count"], item["incident_count"]), (4, 1))

    def test_leaks_months_apart_are_recurring(self):
        item = next(x for x in self.result["hotspots"] if x["area"] == "Demo Temple Street")
        self.assertEqual((item["incident_count"], item["theme"], item["confidence"]), (3, "underground", "High"))

    def test_review_is_idempotent_and_wards_stay_separate(self):
        h = self.result["hotspots"][0]
        for _ in range(2):
            after = hotspots.review(self.db, h["key"], h["signature"], "approved", "")
        self.assertEqual(after["pending"], 0)
        self.assertNotEqual(hotspots.match_area("demo ward 07", ["demo ward 04"]), "demo ward 04")
        self.assertEqual(hotspots.match_area("chaitnaya nagar", ["chaitanya nagar"]), "chaitanya nagar")


    def _case(self, tid, when, status="Awaiting review", repair=None, actor="Officer",
              locality="Demo Regression Avenue", complaint="Fictional water pipeline leakage",
              group=None):
        with hotspots.transaction(self.db, write=True) as db:
            db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES (?,?,?,?)",
                       (tid, locality, complaint, status))
            db.execute("INSERT INTO events(ticket,actor,note,created) VALUES (?,'Citizen','Complaint submitted',?)",
                       (tid, when))
            if repair:
                db.execute("INSERT INTO events(ticket,actor,note,created) VALUES (?,?,?,?)",
                           (tid, actor, "Awaiting confirmation — Fictional repair recorded", repair))
                if status == "Closed":
                    db.execute("INSERT INTO events(ticket,actor,note,created) VALUES (?,'Citizen','Closed — Citizen confirmed',?)",
                               (tid, repair))
                elif status == "Reopened":
                    db.execute("INSERT INTO events(ticket,actor,note,created) VALUES (?,'Citizen','Reopened — Still unresolved',?)",
                               (tid, repair))
            if group:
                db.execute("INSERT OR IGNORE INTO incident_groups(id,representative,category_id,created,state) VALUES (?,?, 'C003',?,'active')",
                           (group, tid, when))
                db.execute("INSERT INTO incident_members(group_id,ticket) VALUES (?,?)", (group,tid))

    def _pattern(self, locality="Demo Regression Avenue"):
        current = hotspots.overview(self.db)
        return next(h for h in current["hotspots"]+current["not_recurring"] if h["area"] == locality)

    def test_unfixed_months_apart_never_establishes_recurrence(self):
        demo = next(h for h in self.result["not_recurring"] if h["area"] == "Demo Market Lane")
        self.assertEqual(demo["classification"], "persistent_or_unverified")
        self.assertFalse(demo["return_evidence"])
        self.assertNotIn("proposal", demo)
        self._case("JS-OLD", "2026-01-01 10:00:00", group="same")
        self._case("JS-NEW", "2026-04-01 10:00:00", group="same")
        item = self._pattern()
        self.assertEqual(item["incident_count"], 1)
        self.assertEqual(item["classification"], "persistent_or_unverified")
        self.assertFalse(item["recurring"])
        with self.assertRaises(hotspots.StaleProposal):
            hotspots.review(self.db, item["key"], item["signature"], "approved", "")

    def test_pending_or_disputed_repair_not_confirmed(self):
        for status in ("Awaiting confirmation", "Reopened"):
            locality = "Demo Pending Street" if status == "Awaiting confirmation" else "Demo Disputed Street"
            self._case("JS-OLD-"+status, "2026-01-01 10:00:00", status,
                       "2026-01-02 10:00:00", locality=locality)
            self._case("JS-NEW-"+status, "2026-04-01 10:00:00", locality=locality)
            item = self._pattern(locality)
            self.assertFalse(item["recurring"])
            first = item["incidents"][0]["cases"][0]
            self.assertIsNone(first["confirmed_repair"])
            self.assertEqual(first["reported_repair"], "2026-01-02")
            self.assertEqual(first["repair_status"], "awaiting_confirmation" if status == "Awaiting confirmation" else "disputed")

    def test_confirmed_repair_overrides_old_duplicate_group(self):
        self._case("JS-OLD", "2026-01-01 10:00:00", "Closed", "2026-01-02 10:00:00", group="same")
        # Recurrence can be the very next day; no arbitrary 14-day minimum after closure.
        self._case("JS-NEW", "2026-01-03 10:00:00", group="same")
        item = self._pattern()
        self.assertTrue(item["recurring"])
        self.assertEqual(item["incident_count"], 2)
        self.assertEqual(item["return_evidence"], [{"earlier_id": "JS-OLD", "confirmed_on": "2026-01-02",
            "later_id": "JS-NEW", "reported_on": "2026-01-03", "family": "water"}])
        self.assertIsNone(item["incidents"][1]["cases"][0]["confirmed_repair"])

    def test_same_second_of_submission_and_confirmed_repair(self):
        self._case("JS-OLD", "2026-01-01 10:00:00", "Closed", "2026-01-01 10:00:00")
        self._case("JS-NEW", "2026-01-01 10:00:01")
        self.assertTrue(self._pattern()["recurring"])

    def test_road_repair_alone_does_not_establish_water_recurrence(self):
        self._case("JS-ROAD", "2026-01-01 10:00:00", "Closed", "2026-01-02 10:00:00",
                   complaint="Fictional pothole and damaged road")
        self._case("JS-WATER", "2026-04-01 10:00:00")
        self.assertFalse(self._pattern()["recurring"])

    def test_history_resolution_dates_are_context_not_confirmation(self):
        older = {"id":"H", "locality":"Demo Avenue", "family":"water",
                 "submitted":"2026-01-01","repaired":"2026-01-02","reported_repair":"2026-01-02",
                 "repair_status":"historical_reported","group":None,"source":"history"}
        newer = dict(older, id="L", submitted="2026-04-01", repaired=None,
                     reported_repair=None, repair_status="not_recorded", source="live")
        result = hotspots.assess("demo avenue", "water", [older,newer], date(2026,4,2))
        self.assertFalse(result["recurring"])
        self.assertEqual(result["incidents"][0]["cases"][0]["reported_repair"],"2026-01-02")
        self.assertIsNone(result["incidents"][0]["cases"][0]["confirmed_repair"])

    def test_no_double_count_of_return_without_another_repair(self):
        self._case("JS-OLD", "2026-01-01 10:00:00", "Closed", "2026-01-02 10:00:00")
        self._case("JS-NEW", "2026-02-01 10:00:00")
        self._case("JS-LATER", "2026-04-01 10:00:00")
        item = self._pattern()
        self.assertTrue(item["recurring"])
        self.assertEqual(len(item["return_evidence"]), 1)

    def test_review_becomes_stale_when_cited_evidence_changes(self):
        # Additional report within an existing cluster changes the evidence,
        # even though the number of clusters has not changed.
        item = next(h for h in self.result["hotspots"] if h["area"] == "Demo Temple Street")
        hotspots.review(self.db, item["key"], item["signature"], "approved", "")
        when = item["incidents"][-1]["last"] + " 23:59:59"
        self._case("JS-ADDITIONAL", when, locality="Demo Temple Street")
        updated = self._pattern("Demo Temple Street")
        self.assertEqual(updated["incident_count"], item["incident_count"])
        self.assertNotEqual(updated["signature"], item["signature"])
        self.assertTrue(updated["new_evidence"])
        self.assertIsNone(updated["review"])
        with self.assertRaises(hotspots.StaleProposal):
            hotspots.review(self.db, item["key"], item["signature"], "approved", "")



if __name__ == "__main__":
    unittest.main()
