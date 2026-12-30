"""Controlled dense-vector tests; no Gemini calls or real model download."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import os
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from fastapi.testclient import TestClient
from backend.agents import duplicate_agent as agent, memory_agent
from backend.core.database import transaction
from backend.main import create_app
from backend.services import duplicates,policy
from tests.test_policy_agent import response


def stub_embedding(texts,kind):
    # Deliberately controlled vector directions, never used in production.
    vectors=np.zeros((len(texts),memory_agent.DIMENSION),dtype=np.float32)
    for i,t in enumerate(texts):
        vectors[i,1 if "UNRELATED" in t else 0]=1
    return vectors


class ScoreTests(unittest.TestCase):
    def test_unicode_normalization_and_ward_numbers(self):
        self.assertEqual(agent.locality_similarity("Chaitanya Nagar, Nanded","NANDED Chaitanya Nagar"),1)
        self.assertEqual(agent.locality_similarity("प्रभाग ०४, नांदेड","नांदेड प्रभाग 04"),1)
        self.assertEqual(agent.locality_similarity("Demo Ward 04","Demo Ward 07"),0)
        self.assertEqual(agent.locality_similarity("Nanded","Nanded"),0)
        self.assertEqual(agent.locality_similarity("Demo Ward East","Demo Ward West"),.5)

    def test_multilingual_locality_aliases_are_symmetric(self):
        cases = [
            ("Chaitanya Nagar, Nanded", "चैतन्य नगर, नांदेड"),
            ("Chaitanyanagar, Nanded", "चैतन्यनगर, नांदेड़"),
            ("चैतन्य नगर, नांदेड", "चैतन्यनगर, नांदेड़"),
            ("Shivaji Nagar, Nanded", "शिवाजीनगर, नांदेड"),
            ("Ward 04, Nanded", "प्रभाग ०४, नांदेड"),
            ("Ward 04, Nanded", "वार्ड ०४, Nanded"),
            ("Wazirabad, Nanded", "वज़ीराबाद, नांदेड़"),
        ]
        for a,b in cases:
            with self.subTest(a=a,b=b):
                self.assertEqual(agent.locality_similarity(a,b),1)
                self.assertEqual(agent.locality_similarity(b,a),1)

    def test_multilingual_locality_rejects_conflicts_and_unknown_aliases(self):
        cases = [
            ("Chaitanya Nagar, Nanded", "शिवाजी नगर, नांदेड"),
            ("Ward 04, Nanded", "प्रभाग ०७, नांदेड"),
            ("Ward 04, Nanded", "प्रभाग, नांदेड"),
            ("Chaitanya Nagar, Nanded", "चैतन्य नगर, भोकर"),
            ("Nanded", "नांदेड"),
            ("Unknown Place, Nanded", "अज्ञात ठिकाण, नांदेड"),
            ("Chaitanya Nagar, Nanded East", "चैतन्य नगर, नांदेड पश्चिम"),
            ("Demo Ward 04, Nanded East", "डेमो प्रभाग ०४, नांदेड पश्चिम"),
            ("Chaitanya Nagar Nanded Ward 04 Main Road East", "शिवाजी नगर Nanded Ward 04 Main Road East"),
            ("Chaitanya Nagar, Nanded", "चैतन्य नगरवाडी, नांदेड"),
        ]
        for a,b in cases:
            with self.subTest(a=a,b=b):
                self.assertLess(agent.locality_similarity(a,b), agent.LOCALITY_MIN)
        # Extra unknown words are retained and still affect the score.
        self.assertIn("नगरवाडी",agent.tokens("चैतन्य नगरवाडी, नांदेड"))

    def test_multilingual_alias_prefilter_still_requires_semantic_match(self):
        s={"id":"EN", "category_id":"C001", "locality":"Chaitanya Nagar, Nanded",
           "submitted_at":"2026-12-30 10:00:00", "complaint":"Pothole", "policy_run_id":"POL-1"}
        mr={**s,"id":"MR","locality":"चैतन्य नगर, नांदेड","complaint":"रस्त्यावर खड्डा पडला आहे"}
        unrelated={**mr,"id":"OTHER","complaint":"UNRELATED"}
        diagnostics={}
        shortlist=agent.prefilter(s,[mr,unrelated],diagnostics=diagnostics)
        self.assertEqual(diagnostics["within_window"],2)
        self.assertEqual(len(shortlist),2)
        self.assertEqual([m["ticket_id"] for m in agent.score(s,shortlist,embed=stub_embedding)],["MR"])

    def test_scoring_hard_gates_and_weights(self):
        source={"id":"JS-a","category_id":"C001","locality":"Demo Ward 04","submitted_at":"2026-12-22 03:00:00","complaint":"Potholes","policy_run_id":"POL-1"}
        matching={**source,"id":"JS-b","policy_run_id":"POL-2","complaint":"A damaged road"}
        unrelated={**matching,"id":"JS-c","complaint":"UNRELATED"}
        wrong_place={**matching,"id":"JS-d","locality":"Demo Ward 07"}
        old={**matching,"id":"JS-e","submitted_at":"2026-12-14 03:00:00"}
        wrong_category={**matching,"id":"JS-f","category_id":"C009"}
        shortlist=agent.prefilter(source,[source,matching,unrelated,wrong_place,old,wrong_category])
        self.assertEqual(len(shortlist),2)
        matches=agent.score(source,shortlist,embed=stub_embedding)
        self.assertEqual([m["ticket_id"] for m in matches],["JS-b"])
        self.assertEqual(matches[0]["score"],1)


class DuplicateAPITests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.path=Path(self.temp.name)/"test.sqlite"
        self.client=TestClient(create_app(self.path,enforce_auth=False))
        self.client.__enter__()
        self.env=patch.dict(os.environ,{"GEMINI_API_KEY":"fake-test-key","JANSETU_POLICY_THRESHOLD":"0.85"})
        self.env.start()
        self.enc=patch("backend.agents.memory_agent.encode",side_effect=stub_embedding)
        self.encoder=self.enc.start()

    def tearDown(self):
        self.enc.stop()
        self.env.stop()
        self.client.__exit__(None,None,None)
        self.temp.cleanup()

    def ticket(self,complaint="Fictional potholes on demo street",locality="Demo Ward 04",category="C001",confidence=.96,consent=True):
        with patch("backend.agents.policy_agent.httpx.post",return_value=response(category,confidence)):
            r=self.client.post("/api/tickets",json={"complaint":complaint,"locality":locality,"policy_consent":consent})
        self.assertEqual(r.status_code,201)
        return r.json()["id"]

    def scan(self,ticket):
        r=self.client.post(f"/api/duplicates/tickets/{ticket}/scan")
        self.assertEqual(r.status_code,200)
        return r.json()

    def confirm(self,source,target,run,consent=True):
        return self.client.post(f"/api/duplicates/tickets/{source}/confirm",json={"run_id":run,"candidate_id":target,"confirm":consent})

    def pair(self):
        a=self.ticket("Fictional potholes on demo street UNIQUE_A")
        b=self.ticket("Fictional damaged road and potholes UNIQUE_B",locality="Ward 04, Demo")
        return a,b

    def test_scan_two_tickets_and_persist_candidate_alert_without_cloud_or_history_index(self):
        a,b=self.pair()
        with patch("backend.agents.policy_agent.httpx.post") as post:
            result=self.scan(a)
            post.assert_not_called()
        self.assertEqual(result["run"]["status"],"matches")
        self.assertEqual([c["ticket_id"] for c in result["candidates"]],[b])
        self.assertGreaterEqual(result["candidates"][0]["score"],agent.COMBINED_MIN)
        self.assertEqual(len(self.client.get("/api/duplicates/alerts").json()),1)
        audit=self.client.get("/api/duplicates/audit").json()
        self.assertEqual(audit["runs"][0]["actor"],"AI_SYSTEM")
        self.assertNotIn("UNIQUE_A",json.dumps(audit))
        self.assertNotIn("UNIQUE_B",json.dumps(audit))
        self.assertEqual(self.client.get("/api/duplicates/groups").json()["groups"],[])
        self.assertEqual(self.client.get("/api/overview").json()["total"],2)

    def test_marathi_english_and_hindi_aliases_reach_embeddings_without_gemini(self):
        a=self.ticket("A pothole on the main road in Chaitanya Nagar",locality="Chaitanya Nagar, Nanded")
        b=self.ticket("चैतन्य नगरमध्ये मुख्य रस्त्यावर खड्डा पडला आहे",locality="चैतन्य नगर, नांदेड")
        c=self.ticket("चैतन्य नगर की मुख्य सड़क पर गड्ढा है",locality="चैतन्यनगर, नांदेड़")
        before=[self.client.get(f"/api/tickets/{t}").json() for t in (a,b,c)]
        with patch("backend.agents.policy_agent.httpx.post") as post:
            for source,targets in ((a,{b,c}),(b,{a,c}),(c,{a,b})):
                result=self.scan(source)
                self.assertEqual(result["run"]["status"],"matches")
                self.assertEqual(result["run"]["compared"],2)
                self.assertEqual(result["run"]["criteria"]["locality_normalization"],"nanded_demo_aliases_v1")
                self.assertEqual({x["ticket_id"] for x in result["candidates"]},targets)
                self.assertTrue(all(x["locality"]==1 for x in result["candidates"]))
            post.assert_not_called()
        self.assertEqual(self.client.get("/api/duplicates/groups").json()["groups"],[])
        result=self.scan(a)
        self.assertEqual(self.confirm(a,b,result["run"]["run_id"],False).status_code,409)
        group=self.confirm(a,b,result["run"]["run_id"])
        self.assertEqual(group.status_code,200)
        self.assertEqual({m["ticket_id"] for m in group.json()["members"]},{a,b})
        self.assertEqual([self.client.get(f"/api/tickets/{t}").json() for t in (a,b,c)],before)

    def test_aliases_do_not_bypass_safety_or_other_matching_gates(self):
        a=self.ticket(locality="Ward 04, Nanded")
        self.ticket(locality="प्रभाग ०७, नांदेड")
        self.ticket(locality="प्रभाग ०४, नांदेड",category="C009")
        self.ticket(locality="प्रभाग ०४, नांदेड",category="C017")
        closed=self.ticket(locality="प्रभाग ०४, नांदेड")
        old=self.ticket(locality="प्रभाग ०४, नांदेड")
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE events SET created=? WHERE ticket=?",
                ((datetime.now(timezone.utc)-timedelta(days=9)).isoformat(),old))
            db.execute("UPDATE tickets SET status='Closed' WHERE id=?",(closed,))
        self.encoder.reset_mock()
        result=self.scan(a)
        self.assertEqual(result["run"]["status"],"no_match")
        self.assertEqual(result["run"]["prefiltered"],0)
        self.assertIn("locality overlap",result["run"]["decision"])
        self.encoder.assert_not_called()

    def test_low_semantic_similarity_has_distinct_diagnostic(self):
        a=self.ticket(locality="Ward 04, Nanded")
        self.ticket("UNRELATED",locality="प्रभाग ०४, नांदेड")
        result=self.scan(a)
        self.assertEqual(result["run"]["status"],"no_match")
        self.assertEqual(result["run"]["compared"],1)
        self.assertIn("semantic and combined",result["run"]["decision"])

    def test_group_confirmation_preserves_all_states_and_events_then_dissolve(self):
        a,b=self.pair()
        before=[self.client.get(f"/api/tickets/{t}").json() for t in (a,b)]
        run=self.scan(a)["run"]["run_id"]
        self.assertEqual(self.confirm(a,b,run,False).status_code,409)
        rep=self.confirm(a,b,run)
        self.assertEqual(rep.status_code,200)
        group=rep.json()
        self.assertEqual({m["ticket_id"] for m in group["members"]},{a,b})
        self.assertTrue(group["group_id"].startswith("INC-"))
        self.assertEqual(self.client.get("/api/duplicates/alerts").json(),[])
        self.assertEqual(self.confirm(a,b,run).status_code,409)
        self.assertEqual([self.client.get(f"/api/tickets/{t}").json() for t in (a,b)],before)
        self.assertEqual(self.client.get("/api/overview").json()["total"],2)
        self.assertEqual(self.client.post(f"/api/duplicates/groups/{group['group_id']}/dissolve",json={"confirm":False}).status_code,409)
        result=self.client.post(f"/api/duplicates/groups/{group['group_id']}/dissolve",json={"confirm":True})
        self.assertEqual(result.status_code,200)
        self.assertEqual(self.client.get("/api/duplicates/groups").json()["groups"],[])
        self.assertEqual([self.client.get(f"/api/tickets/{t}").json() for t in (a,b)],before)
        self.assertEqual([x["action"] for x in self.client.get("/api/duplicates/audit").json()["group_events"]],["dissolved","created"])

    def test_restrict_sensitive_unknown_low_confidence_and_no_consent_before_embedding(self):
        a=self.ticket()
        for kwargs in ({"category":"C017"},{"category":"UNKNOWN"},{"confidence":.5},{"consent":False}):
            b=self.ticket(**kwargs)
            self.encoder.reset_mock()
            result=self.scan(b)
            self.assertEqual(result["run"]["status"],"blocked")
            self.assertEqual(result["candidates"],[])
            self.encoder.assert_not_called()
        self.encoder.reset_mock()
        self.assertEqual(self.scan(a)["run"]["status"],"no_match")
        self.encoder.assert_not_called()

    def test_filters_category_location_time_and_closed_cases(self):
        a=self.ticket()
        self.ticket(locality="Demo Ward 07")
        self.ticket(category="C009")
        old=self.ticket()
        closed=self.ticket()
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE events SET created=? WHERE ticket=?",((datetime.now(timezone.utc)-timedelta(days=9)).isoformat(),old))
            db.execute("UPDATE tickets SET status='Closed' WHERE id=?",(closed,))
        result=self.scan(a)
        self.assertEqual(result["run"]["status"],"no_match")
        self.encoder.assert_not_called()

    def test_bad_candidate_and_expired_scan_cannot_confirm(self):
        a,b=self.pair()
        outsider=self.ticket(locality="Demo Ward 07")
        scan=self.scan(a)
        run=scan["run"]["run_id"]
        self.assertEqual(self.confirm(a,outsider,run).status_code,409)
        self.assertEqual(self.confirm(b,a,run).status_code,409)
        with patch("backend.services.duplicates.now",return_value=duplicates.now()+timedelta(minutes=31)):
            self.assertEqual(self.confirm(a,b,run).status_code,409)
            self.assertEqual(self.client.get("/api/duplicates/alerts").json(),[])
        self.assertEqual(self.client.get("/api/duplicates/groups").json()["groups"],[])

    def test_sensitive_reclassification_between_scan_and_confirm(self):
        a,b=self.pair()
        run=self.scan(a)["run"]["run_id"]
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.99)):
            policy.assess(self.path,b,True)
        self.assertEqual(self.confirm(a,b,run).status_code,409)
        self.assertEqual(self.client.get("/api/duplicates/alerts").json(),[])
        audit=self.client.get("/api/duplicates/audit").json()
        self.assertEqual(audit["runs"][0]["candidates"],[])

    def test_sensitive_reclassification_withholds_confirmed_group_links(self):
        a,b=self.pair()
        run=self.scan(a)["run"]["run_id"]
        self.assertEqual(self.confirm(a,b,run).status_code,200)
        with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.99)):
            policy.assess(self.path,b,True)
        groups=self.client.get("/api/duplicates/groups").json()
        self.assertEqual(groups["groups"],[])
        self.assertEqual(groups["withheld"],1)
        audit=self.client.get("/api/duplicates/audit").json()
        self.assertEqual(audit["group_events"][0]["involved_ids"],[])
        self.assertEqual(audit["runs"][0]["candidates"],[])
        self.assertEqual(self.client.get("/api/overview").json()["total"],2)

    def test_add_third_only_with_direct_representative_match(self):
        a,b=self.pair()
        run=self.scan(a)["run"]["run_id"]
        group=self.confirm(a,b,run).json()
        rep=group["representative_id"]
        secondary=next(t for t in (a,b) if t!=rep)
        third=self.ticket()
        run=self.scan(secondary)["run"]["run_id"]
        self.assertEqual(self.confirm(secondary,third,run).status_code,409)
        run=self.scan(rep)["run"]["run_id"]
        result=self.confirm(rep,third,run)
        self.assertEqual(result.status_code,200)
        self.assertEqual(result.json()["group_id"],group["group_id"])
        self.assertEqual(len(result.json()["members"]),3)
        self.assertEqual(self.client.get("/api/overview").json()["total"],3)

    def test_reclassification_during_model_score_drops_candidate(self):
        a,b=self.pair()
        original=agent.score
        def changed(*args,**kwargs):
            result=original(*args,**kwargs)
            with patch("backend.agents.policy_agent.httpx.post",return_value=response("C017",.99)):
                policy.assess(self.path,b,True)
            return result
        with patch("backend.agents.duplicate_agent.score",side_effect=changed):
            r=self.scan(a)
        self.assertEqual(r["run"]["status"],"blocked")
        self.assertEqual(r["candidates"],[])

    def test_missing_model_reports_error_and_unknown_ticket_404(self):
        a,b=self.pair()
        self.encoder.side_effect=memory_agent.MemoryUnavailable("Local model unavailable.")
        result=self.scan(a)
        self.assertEqual(result["run"]["status"],"error")
        self.assertTrue("unavailable" in result["run"]["decision"])
        self.assertEqual(self.client.post("/api/duplicates/tickets/unknown/scan").status_code,404)
