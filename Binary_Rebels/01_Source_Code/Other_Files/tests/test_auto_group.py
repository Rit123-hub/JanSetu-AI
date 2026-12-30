import os,unittest
from unittest.mock import patch
from tests import test_duplicate_agent as fixture
from backend.services import duplicates,actions
from backend.schemas.action import ActionRequest
from backend.core.database import transaction


class GroupTests(unittest.TestCase):
    setUp=fixture.DuplicateAPITests.setUp
    tearDown=fixture.DuplicateAPITests.tearDown
    ticket=fixture.DuplicateAPITests.ticket
    scan=fixture.DuplicateAPITests.scan
    confirm=fixture.DuplicateAPITests.confirm

    def pair(self):
        a=self.ticket("Street light issue at pole 23",locality="Chaitanya Nagar, Nanded",category="C009")
        b=self.ticket("पोल २३ जवळ पथदिवा बंद आहे",locality="चैतन्य नगर, नांदेड",category="C009")
        return a,b

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_group_notice_undo_and_no_silent_regroup(self):
        a,b=self.pair()
        r=self.scan(b)
        self.assertEqual(r["run"]["status"],"grouped",r)
        self.assertFalse(r["candidates"])
        self.assertFalse(duplicates.alerts(self.path))
        g=duplicates.list_groups(self.path)["groups"][0]
        event=duplicates.audit(self.path)["group_events"][0]
        self.assertEqual(event.actor,"AI_SYSTEM")
        self.assertGreaterEqual(event.match_score,.95)
        for t in (a,b):
            v=self.client.get("/api/tickets/"+t).json()
            self.assertEqual(v["status"],"Awaiting review")
            self.assertIn("automatically",v["events"][-1]["note"])
            self.assertNotIn(b if t==a else a,v["events"][-1]["note"])
        duplicates.dissolve(self.path,g.group_id,True)
        self.assertEqual(self.scan(a)["run"]["status"],"matches")
        self.assertFalse(duplicates.list_groups(self.path)["groups"])

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_member_redirect_and_third_report(self):
        a,b=self.pair();self.scan(a)
        group=duplicates.list_groups(self.path)["groups"][0]
        member=a if group.representative_id==b else b
        c=self.ticket("Pole 23 light is off",locality="Chaitanya Nagar Nanded",category="C009")
        r=self.scan(member)
        self.assertEqual(r["run"]["ticket_id"],group.representative_id)
        self.assertEqual(r["run"]["status"],"grouped",r)
        self.assertEqual(len(duplicates.list_groups(self.path)["groups"][0].members),3)
        self.assertEqual(duplicates.scan(self.path,member,workflow=True).run.ticket_id,member)

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_broad_and_multiple_candidates(self):
        a=self.ticket();b=self.ticket()
        self.assertEqual(self.scan(a)["run"]["status"],"matches")
        c=self.ticket()
        self.assertEqual(len(self.scan(c)["candidates"]),2)
        self.assertFalse(duplicates.list_groups(self.path)["groups"])

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_conflicting_poles(self):
        a=self.ticket("Street light pole 21 missing")
        self.ticket("Street light pole 22 missing")
        self.assertEqual(self.scan(a)["run"]["status"],"matches")

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_lower_score_and_restricted(self):
        a,b=self.pair()
        self.ticket("Street light issue at pole 23",category="C017")
        original=duplicates.agent.score
        def moderate(*args):
            rows=original(*args)
            for row in rows:row["score"]=.9499
            return rows
        with patch.object(duplicates.agent,"score",side_effect=moderate):
            r=self.scan(a)
        self.assertEqual(r["run"]["status"],"matches")
        self.assertEqual([x["ticket_id"] for x in r["candidates"]],[b])

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_existing_assigned_order_kept(self):
        a,b=self.pair()
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE events SET created=datetime('now','-1 hour') WHERE ticket=?",(a,))
        before=actions.execute(self.path,a,ActionRequest(action="assign",confirm=True)).state.order
        self.assertEqual(self.scan(b)["run"]["status"],"grouped")
        state=actions.state(self.path,a)
        self.assertEqual(state.order.order_id,before.order_id)
        self.assertEqual(state.order.incident_id,state.incident_id)
        self.assertIn("complete",state.allowed_actions)
        duplicates.dissolve(self.path,state.incident_id,True)
        self.assertIn("complete",actions.state(self.path,a).allowed_actions)

from tests import test_autonomous_workflow as workflows

class WorkflowGrouping(unittest.TestCase):
    setUp=workflows.AutonomyTests.setUp
    ticket=workflows.AutonomyTests.ticket
    tick=workflows.AutonomyTests.tick
    status=workflows.AutonomyTests.status

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_automatic_workflow_one_shared_order(self):
        a=self.ticket(category="C009",complaint="Street light pole 23 is broken")
        b=self.ticket(category="C009",complaint="पोल २३ जवळ पथदिवा बंद आहे",locality="चैतन्य नगर, नांदेड")
        r=self.tick()
        self.assertEqual(r["steps"][3]["output_summary"]["scan_result"],"grouped",r)
        for _ in range(5):self.tick()
        self.assertEqual(actions.overview(self.path)["completed"],1)
        self.assertEqual(self.status(a),"Awaiting confirmation")
        self.assertEqual(self.status(b),"Awaiting confirmation")
        self.assertIsNone(self.tick())

    login=workflows.AutonomyTests.login
    v4=workflows.AutonomyTests.v4

    @patch.dict(os.environ,JANSETU_AUTO_GROUP="1")
    def test_v4_same_landmark_still_waits_for_evidence(self):
        self.v4()
        answers={"landmark":"Demo Library Gate 4","access_blocked":False}
        a=self.ticket(category="C009",complaint="Streetlight has stopped working",answers=answers)
        b=self.ticket(category="C009",complaint="पथदिवा बंद आहे",locality="चैतन्य नगर, नांदेड",answers=answers)
        r=self.tick()
        self.assertEqual(r["steps"][3]["output_summary"].get("scan_result"),"grouped",r)
        for _ in range(5):self.tick()
        self.assertEqual(actions.overview(self.path)["assigned"],1)
        self.assertEqual(actions.overview(self.path)["completed"],0)
        self.assertEqual(self.status(a),"Awaiting review")
        self.assertEqual(self.status(b),"Awaiting review")
