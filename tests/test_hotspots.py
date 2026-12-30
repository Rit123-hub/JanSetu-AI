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


if __name__ == "__main__":
    unittest.main()
