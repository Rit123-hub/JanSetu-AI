import tempfile
import unittest
from pathlib import Path

from backend.core.database import initialize
from backend.schemas.grievance import Decision
from backend.services import grievances, tasks

class DepartmentTasks(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.db = Path(self.dir.name) / "t.db"
        initialize(self.db)
        data = tasks.seed_demo(self.db)
        self.ticket = data["ticket"]
        self.pipe, self.light, self.road = (t["id"] for t in data["tasks"])

    def tearDown(self):
        self.dir.cleanup()

    def states(self):
        return [t["state"] for t in tasks.view(self.db, self.ticket)["tasks"]]

    def test_dependency_and_closure(self):
        self.assertEqual(self.states(), ["can_start", "can_start", "waiting"])
        with self.assertRaises(grievances.InvalidTransition):
            tasks.update(self.db, self.road, "start", "")
        resolve = Decision(action="resolve", note="All repairs done")
        with self.assertRaises(grievances.InvalidTransition):
            grievances.decide(self.db, self.ticket, resolve)
        tasks.update(self.db, self.pipe, "complete", "Leak fixed and pressure tested")
        self.assertEqual(self.states()[2], "can_start")
        tasks.update(self.db, self.light, "complete", "Streetlight inspected and working")
        tasks.update(self.db, self.road, "complete", "Road surface relaid")
        self.assertEqual(grievances.decide(self.db, self.ticket, resolve)["status"], "Awaiting confirmation")

    def test_loop_escalates_and_keeps_history(self):
        tasks.transfer(self.db, self.light, "Public Works Department", "Road supervisor", "Pole is on the road")
        data = tasks.transfer(self.db, self.light, "Electricity Distribution Department", "Line inspector", "Wiring is electrical")
        task = data["tasks"][1]
        self.assertEqual((task["state"], task["owner"], task["department"]), ("escalated", tasks.senior(), "Public Works Department"))
        self.assertEqual([h["outcome"] for h in task["transfers"]], ["moved", "blocked_loop"])
        with self.assertRaises(grievances.InvalidTransition):
            tasks.transfer(self.db, self.light, "Water Supply Department", "Engineer", "Try elsewhere")
        data = tasks.resolve_escalation(self.db, self.light, "Electricity Distribution Department", "Line inspector",
                                        task["deadline"], "Electricity owns this inspection")
        self.assertEqual(data["tasks"][1]["state"], "can_start")
        self.assertEqual(len(data["tasks"][1]["transfers"]), 3)

    def test_progress_allows_return(self):
        tasks.transfer(self.db, self.light, "Public Works Department", "Road supervisor", "Pole is on the road")
        tasks.update(self.db, self.light, "progress", "Pole base made safe by road crew")
        data = tasks.transfer(self.db, self.light, "Electricity Distribution Department", "Line inspector", "Ready for wiring check")
        self.assertEqual(data["tasks"][1]["state"], "can_start")

    def test_plan_on_registered_grievance_and_optional(self):
        with tasks.transaction(self.db, write=True) as db:
            db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES ('JS-X','Nanded','Fictional burst pipe damaged the road and a streetlight.','Awaiting review')")
        data = tasks.auto_plan(self.db, "JS-X")
        self.assertEqual([t["state"] for t in data["tasks"]], ["can_start", "can_start", "waiting"])
        self.assertEqual(len(tasks.auto_plan(self.db, "JS-X")["tasks"]), 3)
        data = tasks.add(self.db, "JS-X", title="Repaint kerb", department="Public Works Department", owner="Painter",
                         deadline="2099-01-01", required=False)
        self.assertEqual(data["remaining"], 3)

    def test_tasks_follow_the_complaint(self):
        cases = {
            "The roadside drain is blocked. The road edge is breaking.": ["Clear the drain", "Repair road surface"],
            "A tree fell and pulled down a streetlight cable. The footpath is damaged.":
                ["Make the cable safe", "Remove the fallen tree", "Repair road surface"],
            "Water collects beside the road. Unclear if it is from a pipe or a drain.": [],
            "My certificate is delayed.": [],
        }
        for number, (text, titles) in enumerate(cases.items()):
            ticket = f"JS-T{number}"
            with tasks.transaction(self.db, write=True) as db:
                db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES (?,'Nanded',?,'Awaiting review')", (ticket, text))
            self.assertEqual([t["title"] for t in tasks.auto_plan(self.db, ticket)["tasks"]], titles)

    def test_board_lists_only_multi_department_complaints(self):
        with tasks.transaction(self.db, write=True) as db:
            for ticket, text in (("JS-ONE", "A water pipe is leaking."), ("JS-TWO", "A burst pipe damaged the road.")):
                db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES (?,'Nanded',?,'Awaiting review')", (ticket, text))
        ids = {g["id"] for g in tasks.board(self.db)}
        self.assertEqual(ids, {self.ticket, "JS-TWO"})

    def test_wording_negation_and_closed(self):
        cases = {"JS-A": "The water supply line has burst and the road is broken.",
                 "JS-B": "पाईप फुटला आहे आणि रस्ता खराब झाला आहे.",
                 "JS-C": "A pipe is leaking. No damage to the road."}
        with tasks.transaction(self.db, write=True) as db:
            for ticket, text in cases.items():
                db.execute("INSERT INTO tickets(id,locality,complaint,status) VALUES (?,'Nanded',?,'Awaiting review')", (ticket, text))
        self.assertEqual({g["id"] for g in tasks.board(self.db)}, {self.ticket, "JS-A", "JS-B"})
        with tasks.transaction(self.db, write=True) as db:
            db.execute("UPDATE tickets SET status='Closed' WHERE id='JS-A'")
        self.assertNotIn("JS-A", {g["id"] for g in tasks.board(self.db)})

    def test_case_history_names_departments(self):
        from backend.services import grievances
        data = tasks.seed_demo(self.db)
        ticket, task = data["ticket"], data["tasks"][1]
        first = task["department"]
        tasks.transfer(self.db, task["id"], "Public Works Department", "Demo Engineer", "Not our equipment")
        tasks.transfer(self.db, task["id"], first, "Demo Engineer", "Sending it back")
        notes = [e["note"] for e in grievances.get(self.db, ticket)["events"]]
        self.assertFalse(any("TK-" in n for n in notes))
        self.assertIn(f"{first} was assigned: {task['title']}.", notes)
        self.assertIn(f"{first} transferred “{task['title']}” to Public Works Department.", notes)
        self.assertTrue(any(n.startswith("Public Works Department tried to return") for n in notes))

if __name__ == "__main__":
    unittest.main()
