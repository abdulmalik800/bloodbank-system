# ======================================================================
# الاختبارات الآلية: تتأكد أن قواعد القاعدة وصفحات الموقع تعمل بشكل صحيح.
# ======================================================================
"""اختبارات قواعد القاعدة ومسارات الموقع.

    python3 -m unittest discover -s tests -v
"""
import http.client
import re
import sqlite3
import sys
import tempfile
import threading
import unittest
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import app  # noqa: E402
import db  # noqa: E402
import seed  # noqa: E402

# مجلد مؤقت لقاعدة الاختبار حتى لا تتأثر القاعدة الحقيقية.
TMP = tempfile.TemporaryDirectory()


# ينشئ قاعدة اختبار قبل البدء.
def setUpModule():
    db.DB_PATH = Path(TMP.name) / "test.db"
    seed.seed(db.DB_PATH, 500)


# يحذف قاعدة الاختبار بعد الانتهاء.
def tearDownModule():
    TMP.cleanup()


# تاريخ قبل عدد من الأيام.
def days_ago(n):
    return (date.today() - timedelta(days=n)).isoformat()


# اختبارات قواعد قاعدة البيانات.
class DatabaseRules(unittest.TestCase):
    # يبدأ معاملة قبل كل اختبار.
    def setUp(self):
        self.con = db.connect()
        self.con.execute("BEGIN")

    # يلغي المعاملة بعد الاختبار.
    def tearDown(self):
        self.con.execute("ROLLBACK")
        self.con.close()

    # يضيف متبرع اختبار.
    def donor(self, blood=2, birth="1995-01-01", weight=70):
        number = self.con.execute("SELECT COUNT(*) FROM donors").fetchone()[0]
        return self.con.execute(
            "INSERT INTO donors (full_name,phone,gender,birth_date,weight_kg,blood_type_id,city_id)"
            " VALUES ('اختبار متبرع',?,'M',?,?,?,1)",
            ("079%08d" % number, birth, weight, blood)).lastrowid

    # يسجل تبرع اختبار.
    def donate(self, donor, day=None):
        return self.con.execute(
            "INSERT INTO donations (donor_id,bank_id,donated_on) VALUES (?,1,?)",
            (donor, day or days_ago(0))).lastrowid

    # يسجل نتيجة فحص.
    def screen(self, donation, hiv=0):
        self.con.execute("INSERT INTO screening_tests VALUES (?,?,0,0,0,?)",
                         (donation, hiv, days_ago(0)))

    # يجلب كيس التبرع.
    def unit(self, donation):
        return self.con.execute("SELECT * FROM blood_units WHERE donation_id = ?",
                                (donation,)).fetchone()

    # ينشئ طلب دم.
    def request(self, blood, units=1):
        return self.con.execute(
            "INSERT INTO blood_requests (hospital_id,blood_type_id,units_needed,urgency)"
            " VALUES (1,?,?,'urgent')", (blood, units)).lastrowid

    # يصرف كيساً لطلب.
    def allocate(self, unit, request):
        self.con.execute("INSERT INTO request_units (unit_id,request_id) VALUES (?,?)",
                         (unit, request))

    # يتأكد أن القاعدة ترفض العملية بالرسالة المتوقعة.
    def rejected(self, message, fn, *args):
        with self.assertRaisesRegex(sqlite3.IntegrityError, message):
            fn(*args)

    # البيانات المولدة سليمة.
    def test_seed_is_consistent(self):
        self.assertEqual(self.con.execute("PRAGMA integrity_check").fetchone()[0], "ok")
        self.assertEqual(self.con.execute("PRAGMA foreign_key_check").fetchall(), [])
        overfilled = self.con.execute(
            "SELECT 1 FROM blood_requests r WHERE (SELECT COUNT(*) FROM request_units a "
            "WHERE a.request_id = r.request_id) > r.units_needed").fetchall()
        self.assertEqual(overfilled, [])

    # رفض التبرع قبل 90 يوماً.
    def test_ninety_day_interval(self):
        donor = self.donor()
        self.donate(donor, days_ago(60))
        self.rejected("90", self.donate, donor)

    # السماح بعد 90 يوماً بالضبط.
    def test_interval_exactly_ninety_days_allowed(self):
        donor = self.donor()
        self.donate(donor, days_ago(90))
        self.donate(donor)

    # رفض العمر والوزن والتاريخ المخالف.
    def test_age_weight_and_future(self):
        self.rejected("عمر", self.donate, self.donor(birth=days_ago(365 * 15)))
        self.rejected("وزن", self.donate, self.donor(weight=45))
        self.rejected("المستقبل", self.donate, self.donor(), days_ago(-1))

    # الكيس يبدأ قيد الفحص ثم يصبح متوفراً.
    def test_unit_lifecycle(self):
        donation = self.donate(self.donor())
        self.assertEqual(self.unit(donation)["status"], "testing")
        self.screen(donation)
        self.assertEqual(self.unit(donation)["status"], "available")

    # الفحص الموجب يتلف ويستبعد.
    def test_positive_result_discards_and_defers(self):
        donor = self.donor()
        old = self.donate(donor, days_ago(90))
        self.screen(old)
        new = self.donate(donor)
        self.screen(new, hiv=1)
        self.assertEqual(self.unit(new)["status"], "discarded")
        self.assertEqual(self.unit(old)["status"], "discarded")
        self.rejected("مستبعد", self.donate, donor, days_ago(200))

    # لا يصرف كيس غير مفحوص.
    def test_untested_unit_cannot_be_issued(self):
        donation = self.donate(self.donor())
        self.rejected("غير متوفر", self.allocate, self.unit(donation)["unit_id"], self.request(2))

    # لا يصرف دم غير متوافق.
    def test_incompatible_blood_rejected(self):
        donation = self.donate(self.donor(blood=4))  # A+
        self.screen(donation)
        self.rejected("متوافقة", self.allocate, self.unit(donation)["unit_id"], self.request(1))

    # لا يصرف كيس منتهي.
    def test_expired_unit_rejected(self):
        donation = self.donate(self.donor(), days_ago(60))
        self.screen(donation)
        self.rejected("منتهي", self.allocate, self.unit(donation)["unit_id"], self.request(2))

    # الكيس يصرف مرة واحدة.
    def test_unit_issued_once_and_status_follows(self):
        donation = self.donate(self.donor())
        self.screen(donation)
        unit = self.unit(donation)["unit_id"]
        request = self.request(2, units=2)
        self.allocate(unit, request)
        status = self.con.execute("SELECT status FROM blood_requests WHERE request_id = ?",
                                  (request,)).fetchone()[0]
        self.assertEqual(status, "partial")
        self.rejected("غير متوفر", self.allocate, unit, self.request(2))

    # لا تتغير الفصيلة بعد التبرع.
    def test_blood_type_locked_after_donation(self):
        donor = self.donor()
        self.donate(donor)
        self.rejected("فصيلة", self.con.execute,
                      "UPDATE donors SET blood_type_id = 3 WHERE donor_id = %d" % donor)

    # جدول التوافق صحيح.
    def test_compatibility_table(self):
        count = dict(self.con.execute(
            "SELECT recipient_type_id, COUNT(*) FROM blood_compatibility GROUP BY 1").fetchall())
        self.assertEqual(count[1], 1)  # O- يستلم من O- فقط
        self.assertEqual(count[8], 8)  # AB+ يستلم من الجميع


# اختبار القاعدة النظيفة.
class CleanDatabase(unittest.TestCase):
    # القاعدة النظيفة بدون متبرعين.
    def test_empty_database_has_no_donors(self):
        path = Path(TMP.name) / "empty.db"
        seed.seed(path, 0)
        con = db.connect(path)
        for table in ("donors", "donations", "blood_units", "blood_requests", "emergency_calls"):
            self.assertEqual(con.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0], 0, table)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM users").fetchone()[0], 3)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM blood_compatibility").fetchone()[0], 27)
        self.assertEqual(sorted(app.default_password_users(con)), ["admin", "hospital", "staff"])
        con.close()
        self.assertFalse(seed.has_data(path))


# اختبارات صفحات الموقع.
class Website(unittest.TestCase):
    # يشغل خادم الاختبار.
    @classmethod
    def setUpClass(cls):
        app.Handler.log_message = lambda *args: None
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), app.Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    # يوقف خادم الاختبار.
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()

    # يرسل طلباً إلى الخادم.
    def call(self, method, path, cookie="", data=None, headers=None):
        con = http.client.HTTPConnection("127.0.0.1", self.server.server_port, timeout=10)
        sent = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"}
        sent.update(headers or {})
        con.request(method, path, urlencode(data or {}), sent)
        response = con.getresponse()
        body = response.read().decode()
        con.close()
        return response, body

    # يسجل الدخول بحساب تجريبي.
    def login(self, username):
        response, _ = self.call("POST", "/login", data={
            "username": username, "password": seed.DEMO_PASSWORD})
        self.assertEqual(response.status, 303)
        cookie = response.getheader("Set-Cookie").split(";")[0]
        _, body = self.call("GET", "/me" if username == "donor" else "/dashboard", cookie)
        return cookie, re.search(r'name="csrf" value="([^"]+)"', body).group(1)

    # كل الصفحات تفتح.
    def test_every_page_loads(self):
        pages = {
            "admin": ["/dashboard", "/donors", "/donors?q=%D8%B9%D9%84%D9%8A&blood=2&page=2",
                      "/donors/new", "/donors/1", "/tests", "/inventory", "/requests",
                      "/requests?status=all", "/requests/1", "/emergency?blood=1&city=1",
                      "/users", "/database", "/database/schema.sql", "/code"],
            "staff": ["/dashboard", "/tests", "/database"],
            "hospital": ["/dashboard", "/inventory", "/requests"],
            "donor": ["/me"],
        }
        for user, paths in pages.items():
            cookie, _ = self.login(user)
            for path in paths:
                response, _ = self.call("GET", path, cookie)
                self.assertEqual(response.status, 200, "%s %s" % (user, path))
        for path in ("/", "/login", "/register", "/static/style.css"):
            self.assertEqual(self.call("GET", path)[0].status, 200, path)

    # صفحة الكود للمدير فقط، وتعرض ملفات القائمة وحدها.
    def test_code_page(self):
        import codeview
        cookie, _ = self.login("admin")
        for index, (path, name, _points) in enumerate(codeview.FILES):
            response, body = self.call("GET", "/code?file=%d" % index, cookie)
            self.assertEqual(response.status, 200, path)
            self.assertIn(name, body)
            self.assertIn('id="L1"', body)
        self.assertEqual(self.call("GET", "/code?file=999", cookie)[0].status, 404)
        self.assertIn("schema.sql", self.call("GET", "/code?file=../data", cookie)[1])
        self.assertEqual(self.call("GET", "/code")[0].status, 303)
        for username in ("staff", "hospital", "donor"):
            other, _ = self.login(username)
            self.assertEqual(self.call("GET", "/code", other)[0].status, 403, username)

    # كل مستخدم يرى صلاحياته فقط.
    def test_permissions(self):
        self.assertEqual(self.call("GET", "/donors")[0].status, 303)
        cookie, _ = self.login("donor")
        self.assertEqual(self.call("GET", "/donors", cookie)[0].status, 403)
        cookie, _ = self.login("hospital")
        con = db.connect()
        other = con.execute(
            "SELECT request_id FROM blood_requests WHERE hospital_id <> 1").fetchone()[0]
        con.close()
        self.assertEqual(self.call("GET", "/requests/%d" % other, cookie)[0].status, 404)

    # رفض الطلبات المزورة.
    def test_csrf_origin_and_host(self):
        cookie, csrf = self.login("hospital")
        data = {"blood_type": 2, "units": 1, "urgency": "normal"}
        self.assertEqual(self.call("POST", "/requests", cookie, data)[0].status, 403)
        data["csrf"] = csrf
        self.assertEqual(self.call("POST", "/requests", cookie, data,
                                   {"Origin": "http://evil.example"})[0].status, 403)
        self.assertEqual(self.call("GET", "/", headers={"Host": "evil.example"})[0].status, 403)

    # قبول اسم الموقع المسموح.
    def test_allowed_host(self):
        app.ALLOWED_HOSTS.add("bank.example")
        try:
            response, _ = self.call("GET", "/", headers={"Host": "bank.example"})
            self.assertEqual(response.status, 200)
            self.assertTrue(app.is_public())
        finally:
            app.ALLOWED_HOSTS.discard("bank.example")

    # قفل الدخول بعد محاولات كثيرة.
    def test_login_lock(self):
        for _ in range(app.MAX_FAILURES):
            self.call("POST", "/login", data={"username": "locked", "password": "x"})
        _, body = self.call("POST", "/login", data={"username": "locked", "password": "x"})
        self.assertIn("محاولات كثيرة", body)

    # التسجيل يعمل ويمنع حقن الأكواد.
    def test_register_and_escaping(self):
        data = {"full_name": "<script>x</script>", "phone": "07811112222", "gender": "F",
                "birth_date": "1999-05-05", "weight": "60", "blood_type": 4, "city": 1,
                "username": "newdonor", "password": "test-pass-1"}
        response, _ = self.call("POST", "/register", data=data)
        self.assertEqual(response.status, 303)
        _, body = self.call("GET", "/me", response.getheader("Set-Cookie").split(";")[0])
        self.assertNotIn("<script>x", body)
        self.assertIn("&lt;script&gt;", body)
        _, body = self.call("POST", "/register", data=data)
        self.assertIn("مسجل مسبقا", body)

    # دورة الطوارئ كاملة.
    def test_full_emergency_flow(self):
        hospital, hospital_csrf = self.login("hospital")
        response, _ = self.call("POST", "/requests", hospital, {
            "csrf": hospital_csrf, "blood_type": 1, "units": 50, "urgency": "critical"})
        path = response.getheader("Location")
        request_id = int(path.rsplit("/", 1)[1])
        staff, staff_csrf = self.login("admin")
        self.call("POST", path + "/allocate", staff, {"csrf": staff_csrf})
        self.call("POST", path + "/notify", staff, {"csrf": staff_csrf})
        con = db.connect()
        status = con.execute("SELECT status FROM blood_requests WHERE request_id = ?",
                             (request_id,)).fetchone()[0]
        calls = con.execute("SELECT COUNT(*) FROM emergency_calls WHERE request_id = ?",
                            (request_id,)).fetchone()[0]
        con.execute("INSERT OR IGNORE INTO emergency_calls (request_id,donor_id) VALUES (?,1)",
                    (request_id,))
        self.assertIn(status, ("pending", "partial"))
        self.assertGreater(calls, 0)
        donor, donor_csrf = self.login("donor")
        self.call("POST", "/me/respond/%d" % request_id, donor,
                  {"csrf": donor_csrf, "answer": "accepted"})
        answer = con.execute(
            "SELECT response FROM emergency_calls WHERE request_id = ? AND donor_id = 1",
            (request_id,)).fetchone()[0]
        con.close()
        self.assertEqual(answer, "accepted")
        _, body = self.call("GET", path, hospital)
        self.assertIn("متبرع تجريبي", body)

    # التبرع والفحص من الموقع.
    def test_donation_and_screening_from_site(self):
        cookie, csrf = self.login("staff")
        form = {"csrf": csrf, "donated_on": days_ago(0), "volume": 450}
        self.call("POST", "/donors/1/donate", cookie, form)
        con = db.connect()
        donation = con.execute(
            "SELECT donation_id FROM donations WHERE donor_id = 1 AND donated_on = ?",
            (days_ago(0),)).fetchone()[0]
        self.call("POST", "/tests/%d" % donation, cookie, {"csrf": csrf})
        status = con.execute("SELECT status FROM blood_units WHERE donation_id = ?",
                             (donation,)).fetchone()[0]
        con.close()
        self.assertEqual(status, "available")
        self.call("POST", "/donors/1/donate", cookie, form)
        _, body = self.call("GET", "/donors/1", cookie)
        self.assertIn("يجب مرور 90", body)


if __name__ == "__main__":
    unittest.main()
