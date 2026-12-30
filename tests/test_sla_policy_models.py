"""Policy-aware SLA cache: no stale model after switching, no ticket data training."""
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.agents import predictive_agent as agent
from backend.core.database import initialize,transaction
from backend.main import create_app
from backend.services import datasets,live_policy,predictive


class PolicyModelCacheTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.database=self.root/"demo.db"
        self.legacy=self.root/"model.json"
        env=patch.dict(os.environ,{"JANSETU_DB":str(self.database),"JANSETU_SLA_MODEL":str(self.legacy),
                                  "JANSETU_NOTIFICATION_MODE":"off","JANSETU_LANGFUSE_EXPORT":"0","GEMINI_API_KEY":""})
        env.start();self.addCleanup(env.stop)
        initialize(self.database)

    def dump(self):
        with transaction(self.database) as db:
            return list(db.iterdump())

    def switch(self,v):
        state=live_policy.status(self.database)
        live_policy.switch(self.database,v,state["active_version"],state["revision"],True)

    def activate_all(self):
        for v in ("V2","V3","V4"):
            live_policy.activate(self.database,v)

    def test_prepare_from_v1_and_switch_without_retraining(self):
        old=self.dump()
        result=agent.prepare_all(self.database)
        self.assertEqual(old,self.dump(),"Preparation must not activate or alter any database records")
        self.assertTrue(result["ready"],result)
        self.assertEqual([r["policy_version"] for r in result["models"]],["V1","V2","V3","V4"])
        ids={r["policy_version"]:r["fingerprint"] for r in result["models"]}
        self.assertEqual(len(set(ids.values())),4)
        self.assertFalse(self.legacy.exists(),"Startup must not overwrite the legacy file")
        with patch.object(agent,"train",side_effect=AssertionError("Policy switch must not retrain")):
            self.activate_all()
            for v in ("V4","V1","V3","V2","V4","V1"):
                self.switch(v)
                ds=datasets.load_datasets(path=self.database)
                artifact=agent.load(ds)
                self.assertEqual(artifact["fingerprint"],ids[v])
                rule,_=ds.effective("C001","Nanded")
                days,risk=agent.predict(artifact,rule)
                self.assertGreaterEqual(days,0)
                self.assertTrue(0<=risk<=1)
                self.assertTrue(predictive.overview(self.database)["model"]["ready"])
            repeat=agent.prepare_all(self.database)
        self.assertTrue(all(r["action"]=="reused" for r in repeat["models"]))

    def test_legacy_migration_and_single_file_repair(self):
        ds=datasets.load_datasets()
        legacy=agent.train(ds,self.legacy)
        a,action=agent.ensure_cached(ds)
        self.assertEqual(action,"migrated")
        self.assertEqual(a["trained_at"],legacy["trained_at"])
        self.assertTrue(agent.prepare_all(self.database)["ready"])
        self.activate_all()
        active=datasets.load_datasets(path=self.database)
        bad=agent.cached_artifact_path(active)
        bad.write_text("{}",encoding="utf-8")
        with self.assertRaises(agent.PredictionUnavailable):agent.load(active)
        result=agent.prepare_all(self.database)
        self.assertTrue(result["ready"])
        actions={x["policy_version"]:x["action"] for x in result["models"]}
        self.assertEqual(actions,{"V1":"reused","V2":"reused","V3":"reused","V4":"trained"})
        self.assertEqual(agent.load(active)["fingerprint"],agent.fingerprint(active))
        self.assertEqual(agent.load(ds)["trained_at"],legacy["trained_at"])
        self.assertEqual(agent.load(ds,self.legacy)["trained_at"],legacy["trained_at"])

    def test_corrupt_stored_snapshot_not_replaced_by_packaged_snapshot(self):
        self.activate_all()
        with transaction(self.database,write=True) as db:
            db.execute("UPDATE policy_snapshots SET digest='invalid' WHERE version='V4'")
        r=agent.prepare_all(self.database)
        self.assertFalse(r["ready"])
        self.assertEqual(r["active_version"],"V4")
        self.assertFalse(r["models"][-1]["ready"])
        self.assertTrue(all(x["ready"] for x in r["models"][:-1]))

    def test_normal_server_startup_prepares_models(self):
        self.activate_all()
        with TestClient(create_app(enforce_auth=False,monitor_enabled=False)) as client:
            r=client.get("/api/predictive/overview")
            self.assertEqual(r.status_code,200)
            self.assertTrue(r.json()["model"]["ready"])
            self.switch("V2")
            self.assertTrue(client.get("/api/predictive/overview").json()["model"]["ready"])
        with patch.object(agent,"train",side_effect=AssertionError("Restart must reuse cached models")):
            with TestClient(create_app(enforce_auth=False,monitor_enabled=False)) as client:
                self.assertTrue(client.get("/api/predictive/overview").json()["model"]["ready"])
