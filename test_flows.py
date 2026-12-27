"""python -m unittest discover -s tests -v"""
import re
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import create_app, services
from manage import ADMIN_PASSWORD, MEMBER_PASSWORD, init_database


class FlowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.seed_dir = tempfile.mkdtemp()
        cls.seed_db = Path(cls.seed_dir) / "seed.db"
        init_database(str(cls.seed_db))

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.seed_dir)

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        path = Path(self.tmp) / "test.db"
        src, dst = sqlite3.connect(self.seed_db), sqlite3.connect(path)
        src.backup(dst)
        src.close()
        dst.close()
        self.app = create_app({"DATABASE": str(path), "SECRET_KEY": "test-only", "TESTING": True})
        self.path = path

    def tearDown(self):
        shutil.rmtree(self.tmp)

    # helpers
    def sql(self, statement, *args):
        conn = sqlite3.connect(self.path)
        try:
            with conn:
                return conn.execute(statement, args).fetchall()
        finally:
            conn.close()

    def uid(self, username):
        return self.sql("SELECT id FROM users WHERE username=?", username)[0][0]

    def token(self, client, page):
        html = client.get(page).get_data(as_text=True)
        return re.search(r'name="csrf_token" value="([^"]+)"', html).group(1)

    def login(self, username, password=None):
        client = self.app.test_client()
        password = password or (ADMIN_PASSWORD if username == "admin" else MEMBER_PASSWORD)
        response = client.post("/login", data={
            "username": username, "password": password,
            "csrf_token": self.token(client, "/login")})
        return client, response

    def post(self, client, url, data, page):
        return client.post(url, data={**data, "csrf_token": self.token(client, page)})

    def confirmed(self, username):
        with self.app.app_context():
            return services.member_totals(self.uid(username))["confirmed"]

    def contribute(self, client, amount="75,000"):
        review = self.post(client, "/contribute", {"amount": amount, "note": ""}, "/contribute")
        pay = re.search(r'name="token" value="([^"]+)"', review.get_data(as_text=True)).group(1)
        data = {"amount": "75000", "note": "", "token": pay}
        return data, self.post(client, "/contribute/confirm", data, "/contribute")

    # tests
    def test_login_and_member_dashboard(self):
        client, response = self.login("grace")
        self.assertEqual(response.headers["Location"], "/dashboard")
        html = client.get("/dashboard").get_data(as_text=True)
        self.assertIn("Grace Nakato", html)
        self.assertIn("UGX 600,000", html)
        self.assertNotIn("Daniel Ssemakula", html)
        self.assertEqual(client.get("/history").status_code, 200)

    def test_passwords_are_hashed(self):
        for (stored,) in self.sql("SELECT password_hash FROM users"):
            self.assertTrue(stored.startswith(("scrypt:", "pbkdf2:")))
            self.assertNotIn("Demo-", stored)

    def test_wrong_password_and_lockout(self):
        for _ in range(5):
            _, response = self.login("grace", "wrong-password")
            self.assertIn("not correct", response.get_data(as_text=True))
        _, response = self.login("grace")
        self.assertIn("Too many failed attempts", response.get_data(as_text=True))

    def test_anonymous_is_redirected(self):
        client = self.app.test_client()
        for url in ("/dashboard", "/history", "/admin/", "/admin/reports/balances.csv"):
            self.assertEqual(client.get(url).headers["Location"], "/login")

    def test_member_cannot_use_admin_pages_or_see_others(self):
        client, _ = self.login("grace")
        for url in ("/admin/", "/admin/members", "/admin/audit",
                    "/admin/reports/balances.csv", "/admin/contributions"):
            self.assertEqual(client.get(url).status_code, 403, url)
        response = self.post(client, "/admin/contributions/1/status",
                             {"status": "reversed", "reason": "attack"}, "/contribute")
        self.assertEqual(response.status_code, 403)
        ref = self.sql("SELECT receipt_ref FROM contributions WHERE member_id=?",
                       self.uid("daniel"))[0][0]
        self.assertEqual(client.get(f"/receipt/{ref}").status_code, 404)
        html = client.get(f"/history?member_id={self.uid('daniel')}").get_data(as_text=True)
        self.assertNotIn(ref, html)

    def test_csrf_required(self):
        client, _ = self.login("admin")
        response = client.post("/admin/goal", data={"name": "x", "target": "1", "date": "2030-01-01"})
        self.assertEqual(response.status_code, 400)

    def test_contribution_pending_then_confirmed(self):
        member, _ = self.login("grace")
        before = self.confirmed("grace")
        data, response = self.contribute(member)
        receipt_url = response.headers["Location"]
        html = member.get(receipt_url).get_data(as_text=True)
        self.assertIn("DEMO RECEIPT", html)
        self.assertIn("Pending", html)
        self.assertEqual(self.confirmed("grace"), before)
        # resubmitting does not create a second record
        again = self.post(member, "/contribute/confirm", data, "/contribute")
        self.assertEqual(again.headers["Location"], receipt_url)
        ref = receipt_url.rsplit("/", 1)[1]
        self.assertEqual(len(self.sql("SELECT 1 FROM contributions WHERE receipt_ref=?", ref)), 1)

        admin, _ = self.login("admin")
        cid = self.sql("SELECT id FROM contributions WHERE receipt_ref=?", ref)[0][0]
        url = f"/admin/contributions/{cid}/status"
        self.post(admin, url, {"status": "confirmed"}, "/admin/goal")
        self.assertEqual(self.confirmed("grace"), before + 75_000)
        self.post(admin, url, {"status": "reversed", "reason": ""}, "/admin/goal")
        self.assertEqual(self.confirmed("grace"), before + 75_000)  # reason required
        self.post(admin, url, {"status": "reversed", "reason": "Entered twice"}, "/admin/goal")
        self.assertEqual(self.confirmed("grace"), before)
        self.post(admin, url, {"status": "confirmed"}, "/admin/goal")
        self.assertEqual(self.confirmed("grace"), before)  # reversed is final

    def test_bad_amounts_and_dates_rejected(self):
        member, _ = self.login("grace")
        count = len(self.sql("SELECT 1 FROM contributions"))
        for bad in ("", "-5000", "12.5", "abc", "100", "999999999"):
            page = self.post(member, "/contribute", {"amount": bad}, "/contribute")
            self.assertIn('role="alert"', page.get_data(as_text=True), bad)
        admin, _ = self.login("admin")
        page = self.post(admin, "/admin/contributions/new", {
            "member_id": self.uid("grace"), "amount": "50000", "date": "2999-01-01",
            "method": "Cash", "status": "confirmed"}, "/admin/goal")
        self.assertIn("future", page.get_data(as_text=True))
        self.assertEqual(len(self.sql("SELECT 1 FROM contributions")), count)

    def test_admin_add_edit_deactivate_and_audit(self):
        admin, _ = self.login("admin")
        self.post(admin, "/admin/members/new", {
            "full_name": "Test Person", "relationship": "Niece", "username": "testperson",
            "password": "Temporary-123", "role": "member"}, "/admin/members/new")
        uid = self.uid("testperson")
        member, response = self.login("testperson", "Temporary-123")
        self.assertEqual(member.get("/dashboard").headers["Location"], "/account/password")
        self.post(member, "/account/password", {
            "current": "Temporary-123", "new": "My-own-pass-99", "repeat": "My-own-pass-99"},
            "/account/password")
        self.assertEqual(member.get("/dashboard").status_code, 200)
        self.post(admin, f"/admin/members/{uid}/edit", {
            "full_name": "Test Renamed", "username": "testperson", "is_active": "0"},
            f"/admin/members/{uid}/edit")
        self.assertEqual(member.get("/dashboard").headers["Location"], "/login")
        actions = [a for (a,) in self.sql("SELECT action FROM audit_log")]
        self.assertIn("Added account", actions)
        self.assertIn("Edited account", actions)
        for statement in ("DELETE FROM audit_log", "UPDATE audit_log SET details=''",
                          "DELETE FROM contributions"):
            with self.assertRaises(sqlite3.DatabaseError):
                self.sql(statement)

    def test_public_demo_accounts_cannot_be_locked_out(self):
        self.app.config["PUBLIC_DEMO"] = True
        admin, _ = self.login("admin")
        self.post(admin, "/account/password", {
            "current": ADMIN_PASSWORD, "new": "Hijacked-123456", "repeat": "Hijacked-123456"},
            "/account/password")
        uid = self.uid("grace")
        self.post(admin, f"/admin/members/{uid}/edit", {
            "full_name": "Grace Nakato", "username": "grace", "is_active": "0"},
            f"/admin/members/{uid}/edit")
        self.assertEqual(self.login("admin")[1].status_code, 302)
        self.assertEqual(self.login("grace")[1].status_code, 302)

    def test_search_report_and_formula_safety(self):
        admin, _ = self.login("admin")
        self.post(admin, "/admin/contributions/new", {
            "member_id": self.uid("grace"), "amount": "10000", "date": "2026-01-05",
            "method": "Cash", "status": "confirmed", "note": "=HYPERLINK(1)"}, "/admin/goal")
        html = admin.get("/admin/contributions?q=hyperlink&status=confirmed").get_data(as_text=True)
        self.assertIn("Records: 1 ", html)
        text = admin.get("/admin/reports/contributions.csv?q=hyperlink").get_data(as_text=True)
        self.assertIn("DEMO DATA ONLY", text)
        self.assertIn("'=HYPERLINK(1)", text)
        total = self.sql("SELECT SUM(amount) FROM contributions WHERE status='confirmed'")[0][0]
        balances = admin.get("/admin/reports/balances.csv").get_data(as_text=True)
        self.assertIn(f"TOTAL,,,{total},", balances)


if __name__ == "__main__":
    unittest.main()
