import os
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.core.database import transaction, initialize
from backend.core import citizen_auth

PASSWORD = "demo-long-password-123"
OFFICER = "test-officer-password"
REPORT = {"locality": "Synthetic ward", "complaint": "A fictional streetlight is not working."}


class CitizenAccountsTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name)/"accounts.db"
        self.env = patch.dict(os.environ, {"JANSETU_OFFICER_PASSWORD":OFFICER,
            "JANSETU_LANGFUSE_EXPORT":"0", "JANSETU_NOTIFICATION_MODE":"off"})
        self.env.start()
        self.addCleanup(self.env.stop)
        app = create_app(self.path, monitor_enabled=False)
        self.a = TestClient(app)
        self.a.__enter__()
        self.addCleanup(self.a.__exit__, None, None, None)
        self.b = TestClient(app)
        self.guest = TestClient(app)
        self.officer = TestClient(app)
        for client in (self.b, self.guest, self.officer):
            self.addCleanup(client.close)

    def register(self, client, name):
        response = client.post("/api/citizen/auth/register", json={
            "username":name, "full_name":"Fictional "+name, "email":name+"@example.test",
            "phone":"+919999999999", "password":PASSWORD})
        self.assertEqual(response.status_code, 201, response.text)
        self.assertIn("httponly", response.headers["set-cookie"].lower())
        self.assertIn("samesite=strict", response.headers["set-cookie"].lower())
        self.assertEqual(response.headers["cache-control"], "no-store")
        self.assertNotIn(PASSWORD, response.text)
        return response.json()["account"]

    def create(self, client, key=None):
        response=client.post("/api/tickets", json=REPORT, headers={"Idempotency-Key":key} if key else {})
        self.assertIn(response.status_code,(200,201),response.text)
        return response.json()

    def sign_in_officer(self):
        self.assertEqual(self.officer.post("/api/auth/login",json={"password":OFFICER}).status_code,200)

    def test_registration_hash_and_login_unique(self):
        account=self.register(self.a,"alice")
        self.assertEqual(self.a.get("/api/citizen/auth/status").json()["account"],account)
        self.assertEqual(self.a.get("/api/auth/status").json()["authenticated"],False)
        self.assertEqual(self.a.get("/api/overview").status_code,401)
        with transaction(self.path) as db:
            row=db.execute("SELECT * FROM citizen_users").fetchone()
            self.assertEqual(row["email"],"alice@example.test")
            self.assertEqual(row["phone"],"+919999999999")
            self.assertNotIn(PASSWORD,row["password_hash"])
            self.assertTrue(citizen_auth.password_matches(PASSWORD,row["password_hash"]))
            self.assertNotEqual(db.execute("SELECT token_hash FROM citizen_sessions").fetchone()[0],
                                self.a.cookies.get(citizen_auth.COOKIE))
        duplicate=self.b.post("/api/citizen/auth/register",json={"username":"ALICE","full_name":"Other","email":"other@example.test","password":PASSWORD})
        self.assertEqual(duplicate.status_code,409)
        invalid=self.b.post("/api/citizen/auth/register",json={"username":"root","full_name":"Other","email":"other@example.test","password":PASSWORD,"role":"officer"})
        self.assertEqual(invalid.status_code,422)
        self.assertEqual(self.b.post("/api/citizen/auth/login",json={"username":"alice","password":"wrong"}).status_code,401)
        self.assertEqual(self.b.post("/api/citizen/auth/login",json={"username":"ALICE","password":PASSWORD}).status_code,200)
        self.assertEqual(self.b.get("/api/citizen/auth/status").json()["account"]["id"],account["id"])

    def test_ownership_access_and_old_key_replay(self):
        a=self.register(self.a,"alice")
        b=self.register(self.b,"bob")
        key="a"*64
        first=self.create(self.a,key)
        second=self.create(self.b)
        self.assertTrue(first["account_owned"])
        self.assertEqual(self.create(self.a,key)["id"],first["id"])
        for client in (self.b,self.guest):
            for suffix in ("","/progress","/department-tasks"):
                self.assertEqual(client.get("/api/tickets/"+first["id"]+suffix).status_code,404)
            self.assertEqual(client.post("/api/tickets/"+first["id"]+"/decisions",json={"action":"confirm","verification_code":first["verification_code"]}).status_code,403)
            self.assertEqual(client.post("/api/tickets/"+first["id"]+"/policy-details",json={"answers":{},"verification_code":first["verification_code"]}).status_code,403)
            self.assertEqual(client.post("/api/tickets/"+first["id"]+"/notification-preferences",json={"action":"read","verification_code":first["verification_code"]}).status_code,403)
            self.assertEqual(client.post("/api/tickets",json=REPORT,headers={"Idempotency-Key":key}).status_code,409)
        self.assertEqual([r["id"] for r in self.a.get("/api/citizen/tickets").json()],[first["id"]])
        self.assertEqual([r["id"] for r in self.b.get("/api/citizen/tickets").json()],[second["id"]])
        self.assertEqual(self.guest.get("/api/citizen/tickets").status_code,401)
        self.assertEqual(self.b.get("/api/citizen/tickets",headers={"X-JanSetu-Citizen":a["id"]}).status_code,401)
        self.assertEqual(self.a.get("/api/tickets/"+first["id"]).json()["account_owned"],True)
        self.sign_in_officer()
        self.assertEqual(self.officer.get("/api/tickets/"+first["id"]).status_code,200)
        self.assertEqual(self.officer.get("/api/citizen/tickets").status_code,401)
        self.assertEqual(self.officer.post("/api/tickets/"+first["id"]+"/decisions",json={"action":"confirm","verification_code":first["verification_code"]}).status_code,403)

    def test_cross_device_and_legacy_claim(self):
        legacy=self.create(self.guest)
        self.assertEqual(self.guest.get("/api/tickets/"+legacy["id"]).status_code,200)
        account=self.register(self.a,"alice")
        self.register(self.b,"bob")
        body={"ticket_id":legacy["id"],"verification_code":legacy["verification_code"]}
        self.assertEqual(self.a.post("/api/citizen/claim",json={**body,"verification_code":"x"*64}).status_code,403)
        self.assertEqual(self.a.post("/api/citizen/claim",json=body).status_code,200)
        self.assertEqual(self.a.post("/api/citizen/claim",json=body).status_code,200)
        self.assertEqual(self.b.post("/api/citizen/claim",json=body).status_code,403)
        self.assertEqual(self.guest.get("/api/tickets/"+legacy["id"]).status_code,404)
        self.assertEqual(self.a.post("/api/citizen/auth/logout").status_code,200)
        self.assertEqual(self.a.get("/api/citizen/tickets").status_code,401)
        self.assertEqual(self.guest.post("/api/citizen/auth/login",json={"username":"alice","password":PASSWORD}).status_code,200)
        self.assertEqual(self.guest.get("/api/citizen/tickets").json()[0]["id"],legacy["id"])
        self.assertTrue(self.guest.get("/api/tickets/"+legacy["id"]).json()["account_owned"])
        # Reinitialization is additive, does not alter ownership or existing tickets.
        initialize(self.path)
        with transaction(self.path) as db:
            self.assertEqual(citizen_auth.owner(db,legacy["id"]),account["id"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],1)

    def test_session_rotation_expiry_and_cross_origin(self):
        a=self.register(self.a,"alice")
        old=self.a.cookies.get(citizen_auth.COOKIE)
        self.assertEqual(self.a.post("/api/citizen/auth/login",json={"username":"alice","password":PASSWORD}).status_code,200)
        self.assertNotEqual(old,self.a.cookies.get(citizen_auth.COOKIE))
        self.b.cookies.set(citizen_auth.COOKIE,old)
        self.assertFalse(self.b.get("/api/citizen/auth/status").json()["authenticated"])
        self.assertEqual(self.a.post("/api/citizen/auth/logout",headers={"Origin":"https://unrelated.test"}).status_code,403)
        self.assertEqual(self.a.post("/api/auth/login",json={"username":"wrong-admin","password":OFFICER}).status_code,401)
        self.assertEqual(self.a.post("/api/auth/login",json={"username":"admin","password":OFFICER}).status_code,200)
        self.assertFalse(self.a.get("/api/citizen/auth/status").json()["authenticated"])
        self.assertTrue(self.a.get("/api/auth/status").json()["authenticated"])
        self.assertEqual(self.a.post("/api/citizen/auth/login",json={"username":"alice","password":PASSWORD}).status_code,200)
        self.assertFalse(self.a.get("/api/auth/status").json()["authenticated"])
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE citizen_sessions SET expires=?",(time.time()-1,))
        self.assertEqual(self.a.get("/api/citizen/tickets").status_code,401)
        self.assertEqual(self.a.post("/api/tickets",json=REPORT).status_code,401)
        self.assertEqual(self.a.post("/api/tickets",json=REPORT,headers={"X-JanSetu-Citizen":a["id"]}).status_code,401)
        with transaction(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM tickets").fetchone()[0],0)

    def test_account_owner_can_confirm_without_device_code(self):
        self.register(self.a,"alice")
        ticket=self.create(self.a)
        # Isolate the closure authorization gate from the field evidence workflow.
        with transaction(self.path,write=True) as db:
            db.execute("UPDATE tickets SET status='Awaiting confirmation' WHERE id=?",(ticket["id"],))
            db.execute("INSERT INTO events(ticket,actor,note) VALUES (?,'Officer','Awaiting confirmation — fictional repair')",(ticket["id"],))
        r=self.a.post("/api/tickets/"+ticket["id"]+"/decisions",json={"action":"confirm"})
        self.assertEqual(r.status_code,200,r.text)
        self.assertEqual(r.json()["status"],"Closed")
        self.assertTrue(r.json()["account_owned"])


    def test_additive_migration_and_rate_limit(self):
        old=Path(self.dir.name)/"old.db"
        with sqlite3.connect(old) as db:
            db.execute("CREATE TABLE tickets(id TEXT PRIMARY KEY, locality TEXT NOT NULL, complaint TEXT NOT NULL, status TEXT NOT NULL)")
            db.execute("INSERT INTO tickets VALUES ('JS-legacy','Original ward','Original complaint','Closed')")
        initialize(old)
        initialize(old)
        with transaction(old) as db:
            self.assertEqual(tuple(db.execute("SELECT * FROM tickets").fetchone()),("JS-legacy","Original ward","Original complaint","Closed"))
            self.assertEqual(db.execute("SELECT COUNT(*) FROM citizen_users").fetchone()[0],0)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM citizen_ticket_owners").fetchone()[0],0)
        with transaction(self.path,write=True) as db:
            db.executemany("INSERT INTO citizen_auth_attempts(kind,subject_hash,attempted_at) VALUES ('login',?,?)",
                           [(citizen_auth.digest("blocked"),time.time())]*10)
        self.assertEqual(self.a.post("/api/citizen/auth/login",json={"username":"blocked","password":PASSWORD}).status_code,429)
