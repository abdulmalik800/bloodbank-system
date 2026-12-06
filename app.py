# ======================================================================
# قسم التنفيذ (الخادم): يستقبل طلبات المتصفح، يتحقق من الصلاحيات، يقرأ ويكتب في القاعدة، ويعيد الصفحة.
# ======================================================================
"""الموقع: خادم بسيط بمكتبات Python القياسية فقط.

    python3 app.py      ثم افتح http://127.0.0.1:8000

إعدادات السيرفر (متغيرات البيئة، التفاصيل في DEPLOY.md):
    BLOODBANK_HOST            عنوان الاستماع (الافتراضي 127.0.0.1)
    BLOODBANK_ALLOWED_HOSTS   الدومين أو عنوان IP المسموح، مفصولة بفواصل
    BLOODBANK_HTTPS=1         عند التشغيل خلف HTTPS
    PORT                      المنفذ (الافتراضي 8000)
"""
import os
import re
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from http import cookies
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import codeview
import db
import erd
import seed
import views as v

# مدة بقاء المستخدم مسجلاً دخوله بالساعات.
SESSION_HOURS = 8
# عدد المتبرعين في كل صفحة.
PAGE_SIZE = 25
# أقصى عدد متبرعين يبلغون في النداء الواحد.
NOTIFY_LIMIT = 20
# رسائل النجاح أو الخطأ التي تظهر مرة واحدة في الصفحة التالية.
FLASH = {}
# قائمة كل روابط الموقع والدالة المسؤولة عن كل رابط.
ROUTES = []
# الأدوار التي تعتبر من كادر مصرف الدم.
STAFF = ("admin", "staff")
# عناوين الجهاز المحلي.
LOCAL_HOSTS = ("127.0.0.1", "localhost")
# العنوان الذي يستمع عليه الخادم.
HOST = os.environ.get("BLOODBANK_HOST", "127.0.0.1")
# أسماء المواقع المسموح استقبال الطلبات عليها (حماية).
ALLOWED_HOSTS = set(LOCAL_HOSTS) | {
    h.strip().lower() for h in os.environ.get("BLOODBANK_ALLOWED_HOSTS", "").split(",")
    if h.strip()} | ({os.environ["RENDER_EXTERNAL_HOSTNAME"].lower()} if os.environ.get("RENDER_EXTERNAL_HOSTNAME") else set())
# هل الموقع يعمل عبر اتصال مشفر.
HTTPS = os.environ.get("BLOODBANK_HTTPS") == "1"
MAX_FAILURES, LOCK_SECONDS = 5, 60
# عدّاد محاولات الدخول الفاشلة لقفل الحساب مؤقتاً.
FAILURES = {}      # اسم المستخدم -> (عدد المحاولات الفاشلة، وقت آخرها)
# تحويل الأرقام العربية إلى إنكليزية عند الإدخال.
ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")


# خطأ يظهر كصفحة برقم (مثل 404 أو 403).
class HttpError(Exception):
    # يحفظ رقم الخطأ ورسالته.
    def __init__(self, status, message):
        super().__init__(message)
        self.status, self.message = status, message


# خطأ في بيانات أدخلها المستخدم في نموذج.
class FormError(Exception):
    pass


# يطلب من المتصفح الانتقال إلى صفحة أخرى.
class Redirect:
    # يحفظ العنوان الجديد وملف تعريف الجلسة إن وجد.
    def __init__(self, to, cookie=None):
        self.to, self.cookie = to, cookie


# يربط رابطاً بدالة ويحدد من يحق له فتحه.
def route(method, pattern, roles=None):
    """roles=None صفحة عامة، وإلا يجب أن يكون المستخدم بأحد هذه الأدوار."""
    # يضيف الدالة إلى قائمة الروابط.
    def register(fn):
        ROUTES.append((method, re.compile("^%s$" % pattern), roles, fn))
        return fn
    return register


# كل ما يخص الطلب الحالي: القاعدة والمستخدم والبيانات المرسلة.
class Request:
    # يجهز معلومات الطلب والمستخدم الحالي.
    def __init__(self, con, path, query, form, session_row):
        self.con, self.path, self.query, self.form = con, path, query, form
        self.user = session_row
        self.token = session_row["token"] if session_row else None
        self.csrf = session_row["csrf_token"] if session_row else ""

    # ينفذ استعلاماً ويعيد كل الصفوف.
    def all(self, sql, args=()):
        return self.con.execute(sql, args).fetchall()

    # ينفذ استعلاماً ويعيد صفاً واحداً.
    def one(self, sql, args=()):
        return self.con.execute(sql, args).fetchone()

    # ينفذ استعلاماً ويعيد قيمة واحدة مثل العدد.
    def value(self, sql, args=()):
        return self.con.execute(sql, args).fetchone()[0]

    # يحفظ رسالة لتظهر في الصفحة التالية.
    def flash(self, kind, message):
        if self.token:
            FLASH[self.token] = (kind, message)

    # يبني صفحة كاملة داخل القالب العام.
    def page(self, title, body, flash=None):
        flash = flash or FLASH.pop(self.token, None)
        return v.layout(title, body, self.user, flash, self.path, self.csrf)

    # ---------- قراءة الحقول والتحقق ----------
    # يقرأ حقلاً نصياً ويتحقق من طوله.
    def text(self, name, label, minimum=1, maximum=100):
        value = self.form.get(name, "").strip()
        if not minimum <= len(value) <= maximum:
            raise FormError("%s: يجب أن يكون الطول بين %d و %d" % (label, minimum, maximum))
        return value

    # يقرأ رقماً ويتحقق أنه ضمن الحدود.
    def number(self, name, label, low, high, kind=int):
        try:
            value = kind(self.form.get(name, "").strip().translate(ARABIC_DIGITS))
        except ValueError:
            raise FormError("%s: أدخل رقماً صحيحا" % label)
        if not low <= value <= high:
            raise FormError("%s: القيمة بين %s و %s" % (label, low, high))
        return value

    # يقرأ تاريخاً من قوائم اليوم والشهر والسنة ويتحقق من صحته.
    def day(self, name, label):
        value = self.form.get(name, "")
        if name + "_year" in self.form:  # التاريخ قادم من قوائم اليوم والشهر والسنة
            value = "-".join(self.form.get(name + "_" + part, "").strip()
                             for part in ("year", "month", "day"))
        try:
            return datetime.strptime(value, "%Y-%m-%d").date()
        except ValueError:
            raise FormError("%s: تاريخ غير صالح" % label)

    # يتأكد أن القيمة المختارة من القيم المسموحة.
    def choice(self, name, label, allowed):
        value = self.form.get(name, "")
        if value not in allowed:
            raise FormError("%s: اختر قيمة" % label)
        return value


# يقرأ رقماً من عنوان الصفحة (مثل رقم الصفحة).
def query_int(request, name):
    value = request.query.get(name, "")
    return int(value) if re.match(r"^[0-9]{1,9}$", value) else None


# يجلب خيارات القوائم المنسدلة: الفصائل والمحافظات والمصارف والمستشفيات.
def lookup(request, kind):
    sql = {
        "types": "SELECT blood_type_id, code FROM blood_types ORDER BY blood_type_id",
        "cities": "SELECT city_id, name FROM cities ORDER BY city_id",
        "banks": "SELECT bank_id, name FROM blood_banks ORDER BY bank_id",
        "hospitals": "SELECT hospital_id, name FROM hospitals ORDER BY hospital_id",
    }[kind]
    # علامة LRM تمنع انعكاس رمز الفصيلة (O-) داخل النص العربي
    mark = "\u200e" if kind == "types" else ""
    return [(r[0], mark + r[1] + mark) for r in request.all(sql)]


# يحسب المخزون الصالح لكل فصيلة.
def stock_by_type(request):
    return request.all(
        "SELECT t.code, COALESCE(SUM(i.units), 0) AS units FROM blood_types t "
        "LEFT JOIN v_inventory i ON i.blood_type_id = t.blood_type_id "
        "GROUP BY t.blood_type_id ORDER BY t.blood_type_id")


# يحول طلبات الدم إلى صفوف جدول.
def request_rows(rows):
    return [[
        '<a href="/requests/%d">#%d</a>' % (r["request_id"], r["request_id"]),
        v.e(r["hospital_name"]), v.blood(r["blood_type"]),
        v.ltr("%d / %d" % (r["units_needed"] - r["units_left"], r["units_needed"])),
        v.badge(r["urgency"], v.URGENCY), v.badge(r["status"]), v.ltr(r["requested_at"][:16]),
    ] for r in rows]


# عناوين أعمدة جدول الطلبات.
REQUEST_HEAD = ["الرقم", "المستشفى", "الفصيلة", "المصروف", "الأهمية", "الحالة", "التاريخ"]
# الاستعلام الأساسي لقراءة طلبات الدم مع اسم المستشفى والمتبقي.
REQUEST_SQL = (
    "SELECT r.*, h.name AS hospital_name, h.city_id, t.code AS blood_type, "
    "r.units_needed - (SELECT COUNT(*) FROM request_units a WHERE a.request_id = r.request_id)"
    " AS units_left FROM blood_requests r "
    "JOIN hospitals h ON h.hospital_id = r.hospital_id "
    "JOIN blood_types t ON t.blood_type_id = r.blood_type_id ")
# ترتيب الطلبات: الحرج ثم المستعجل ثم الاعتيادي.
URGENCY_ORDER = "CASE r.urgency WHEN 'critical' THEN 0 WHEN 'urgent' THEN 1 ELSE 2 END"


# =====================================================================
#  الصفحات العامة والدخول
# =====================================================================
# الصفحة الرئيسية العامة.
@route("GET", "/")
def home(rq):
    if rq.user:
        return Redirect("/me" if rq.user["role"] == "donor" else "/dashboard")
    tiles = "".join(
        '<div class="tile">%s<strong>%d</strong><span>كيس متوفر</span></div>'
        % (v.blood(r["code"]), r["units"]) for r in stock_by_type(rq))
    body = (
        '<div class="hero"><h1>تبرعك اليوم ينقذ حياة</h1>'
        '<p>نظام يربط المتبرعين بمصارف الدم والمستشفيات، ويصل للمتبرع المناسب وقت الطوارئ.</p>'
        '<a class="button" href="/register">سجّل كمتبرع</a> '
        '<a class="button light" href="/login">تسجيل الدخول</a></div>'
        + v.stats([("متبرع مسجل", rq.value("SELECT COUNT(*) FROM donors")),
                   ("عملية تبرع", rq.value("SELECT COUNT(*) FROM donations")),
                   ("مستشفى", rq.value("SELECT COUNT(*) FROM hospitals")),
                   ("مصرف دم", rq.value("SELECT COUNT(*) FROM blood_banks"))])
        + v.card('<div class="tiles">%s</div>' % tiles, "المخزون الحالي"))
    return rq.page("الرئيسية", body)


# يعرض نموذج تسجيل الدخول.
def login_form(rq, flash=None):
    form = ('<form method="post" action="/login" class="stack">%s%s<button>دخول</button></form>'
            % (v.field("اسم المستخدم", v.inp("username", extra="required autofocus dir=ltr")),
               v.field("كلمة المرور", v.inp("password", "password", extra="required dir=ltr"))))
    return rq.page("تسجيل الدخول", '<div class="narrow">%s</div>'
                   % v.card(form, "تسجيل الدخول"), flash)


# فتح صفحة الدخول.
@route("GET", "/login")
def login_page(rq):
    return login_form(rq)


# ينشئ جلسة بعد الدخول الناجح ويرسل ملف تعريفها للمتصفح.
def start_session(rq, user_id):
    token = secrets.token_urlsafe(32)
    expires = datetime.now() + timedelta(hours=SESSION_HOURS)
    rq.con.execute("DELETE FROM sessions WHERE expires_at < datetime('now','localtime')")
    rq.con.execute("INSERT INTO sessions VALUES (?,?,?,?)",
                   (token, user_id, secrets.token_urlsafe(32),
                    expires.strftime("%Y-%m-%d %H:%M:%S")))
    return token, "sid=%s; Path=/; HttpOnly; SameSite=Strict; Max-Age=%d%s" % (
        token, SESSION_HOURS * 3600, "; Secure" if HTTPS else "")


# يتحقق من اسم المستخدم وكلمة المرور.
@route("POST", "/login")
def login(rq):
    username = rq.form.get("username", "").strip()[:30]
    key = username.lower()
    failed, last = FAILURES.get(key, (0, 0.0))
    if time.time() - last > LOCK_SECONDS:
        failed = 0
    if failed >= MAX_FAILURES:
        return login_form(rq, ("error", "محاولات كثيرة، انتظر دقيقة ثم حاول مجدداً"))
    row = rq.one("SELECT * FROM users WHERE username = ?", (username,))
    if not row or not db.check_password(rq.form.get("password", ""), row["password_hash"]):
        FAILURES[key] = (failed + 1, time.time())
        time.sleep(0.5)
        return login_form(rq, ("error", "اسم المستخدم أو كلمة المرور غير صحيحة"))
    FAILURES.pop(key, None)
    _token, cookie = start_session(rq, row["user_id"])
    return Redirect("/", cookie)


# تسجيل الخروج وحذف الجلسة.
@route("POST", "/logout", ("admin", "staff", "hospital", "donor"))
def logout(rq):
    rq.con.execute("DELETE FROM sessions WHERE token = ?", (rq.token,))
    return Redirect("/", "sid=; Path=/; Max-Age=0")


# ---------- تسجيل المتبرعين ----------
# حقول نموذج المتبرع (تستخدم في التسجيل وفي إضافة متبرع).
def donor_fields(rq):
    f = rq.form
    return (
        v.field("الاسم الثلاثي", v.inp("full_name", value=f.get("full_name", "")))
        + v.field("رقم الهاتف (11 رقماً)", v.inp(
            "phone", "tel", f.get("phone", ""),
            'required dir="ltr" placeholder="07XXXXXXXXX"'))
        + v.field("الجنس", v.select("gender", [("M", "ذكر"), ("F", "أنثى")], f.get("gender")))
        + v.date_fields(
            "تاريخ الميلاد", "birth_date",
            (f.get("birth_date_day"), f.get("birth_date_month"), f.get("birth_date_year")),
            range(date.today().year - 18, date.today().year - 67, -1))
        + v.field("الوزن (كغم)", v.inp("weight", "number", f.get("weight", ""),
                                       'required min="30" max="250" step="0.1"'))
        + v.field("فصيلة الدم", v.select("blood_type", lookup(rq, "types"),
                                         f.get("blood_type"), "اختر"))
        + v.field("المحافظة", v.select("city", lookup(rq, "cities"), f.get("city"), "اختر")))


# يقرأ بيانات المتبرع من النموذج ويتحقق منها.
def read_donor(rq):
    name = rq.text("full_name", "الاسم", 3, 80)
    phone = rq.form.get("phone", "").strip().translate(ARABIC_DIGITS)
    if not re.match(r"^07[0-9]{9}$", phone):
        raise FormError("رقم الهاتف يجب أن يبدأ بـ 07 ويتكون من 11 رقماً")
    gender = rq.choice("gender", "الجنس", ("M", "F"))
    birth = rq.day("birth_date", "تاريخ الميلاد")
    today = date.today()
    age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
    if not 18 <= age <= 65:
        raise FormError("عمر المتبرع يجب أن يكون بين 18 و 65 سنة")
    weight = rq.number("weight", "الوزن", 30, 250, float)
    return (name, phone, gender, birth.isoformat(), weight,
            rq.number("blood_type", "الفصيلة", 1, 8),
            rq.number("city", "المحافظة", 1, 100000))


# جملة SQL لإضافة متبرع جديد.
INSERT_DONOR = ("INSERT INTO donors (full_name,phone,gender,birth_date,weight_kg,"
                "blood_type_id,city_id,user_id) VALUES (?,?,?,?,?,?,?,?)")


# يعرض صفحة تسجيل متبرع جديد.
def register_form(rq, flash=None):
    form = (
        '<form method="post" action="/register" class="grid">'
        + donor_fields(rq)
        + v.field("اسم المستخدم (إنكليزي)", v.inp(
            "username", value=rq.form.get("username", ""),
            extra='required dir="ltr" minlength="3" maxlength="30"'))
        + v.field("كلمة المرور (8 أحرف أو أكثر)", v.inp(
            "password", "password", extra='required dir="ltr" minlength="8"'))
        + '<button class="wide">إنشاء الحساب</button></form>')
    return rq.page("تسجيل متبرع", v.card(form, "سجّل كمتبرع"), flash)


# فتح صفحة التسجيل.
@route("GET", "/register")
def register_page(rq):
    return register_form(rq)


# ينشئ حساب المتبرع وملفه معاً في معاملة واحدة.
@route("POST", "/register")
def register(rq):
    if rq.user:
        return Redirect("/")
    try:
        donor = read_donor(rq)
        username = rq.text("username", "اسم المستخدم", 3, 30)
        if not re.match(r"^[A-Za-z0-9_.]+$", username):
            raise FormError("اسم المستخدم: أحرف إنكليزية وأرقام فقط")
        password = rq.form.get("password", "")
        if not 8 <= len(password) <= 128:
            raise FormError("كلمة المرور يجب أن تكون 8 أحرف على الأقل")
        hashed = db.hash_password(password)
        with db.transaction(rq.con):
            user_id = rq.con.execute(
                "INSERT INTO users (username,password_hash,full_name,role) VALUES (?,?,?,'donor')",
                (username, hashed, donor[0])).lastrowid
            rq.con.execute(INSERT_DONOR, donor + (user_id,))
    except FormError as err:
        return register_form(rq, ("error", str(err)))
    except sqlite3.IntegrityError:
        return register_form(rq, ("error", "اسم المستخدم أو رقم الهاتف مسجل مسبقاً"))
    token, cookie = start_session(rq, user_id)
    FLASH[token] = ("ok", "تم إنشاء حسابك. شكراً لانضمامك للمتبرعين")
    return Redirect("/me", cookie)


# =====================================================================
#  لوحة التحكم
# =====================================================================
# لوحة التحكم: الإحصائيات والمخزون والطلبات العاجلة.
@route("GET", "/dashboard", ("admin", "staff", "hospital"))
def dashboard(rq):
    db.expire_units(rq.con)
    stock = v.card(v.bars([(v.blood(r["code"]), r["units"]) for r in stock_by_type(rq)]),
                   "المخزون الصالح حسب الفصيلة")
    if rq.user["role"] == "hospital":
        mine = (rq.user["hospital_id"],)
        rows = rq.all(REQUEST_SQL + "WHERE r.hospital_id = ? ORDER BY r.requested_at DESC "
                      "LIMIT 10", mine)
        body = (
            v.title("لوحة المستشفى", action='<a class="button" href="/requests#new">طلب دم جديد</a>')
            + v.stats([
                ("طلب مفتوح", rq.value("SELECT COUNT(*) FROM v_open_requests WHERE hospital_id = ?",
                                       mine)),
                ("كل الطلبات", rq.value(
                    "SELECT COUNT(*) FROM blood_requests WHERE hospital_id = ?", mine)),
                ("كيس استلمناه", rq.value(
                    "SELECT COUNT(*) FROM request_units a JOIN blood_requests r "
                    "ON r.request_id = a.request_id WHERE r.hospital_id = ?", mine))])
            + stock + v.card(v.table(REQUEST_HEAD, request_rows(rows)), "آخر طلباتنا"))
        return rq.page("الرئيسية", body)

    months = rq.all(
        "SELECT substr(donated_on, 1, 7) AS m, COUNT(*) AS n FROM donations "
        "WHERE donated_on >= date('now','localtime','start of month','-11 months') "
        "GROUP BY m ORDER BY m")
    urgent = rq.all(
        REQUEST_SQL + "WHERE r.status IN ('pending','partial') ORDER BY " + URGENCY_ORDER
        + ", r.requested_at LIMIT 8")
    body = (
        v.title("لوحة التحكم", "نظرة سريعة على حالة النظام")
        + v.stats([
            ("متبرع مسجل", rq.value("SELECT COUNT(*) FROM donors")),
            ("متبرع مؤهل اليوم", rq.value("SELECT COUNT(*) FROM v_eligible_donors")),
            ("كيس صالح", rq.value("SELECT COALESCE(SUM(units),0) FROM v_inventory")),
            ("ينتهي خلال 7 أيام", rq.value(
                "SELECT COUNT(*) FROM blood_units WHERE status = 'available' AND expires_on "
                "BETWEEN date('now','localtime') AND date('now','localtime','+7 days')")),
            ("كيس قيد الفحص", rq.value(
                "SELECT COUNT(*) FROM blood_units WHERE status = 'testing'")),
            ("طلب مفتوح", rq.value("SELECT COUNT(*) FROM v_open_requests"))])
        + '<div class="two">' + stock
        + v.card(v.bars([(v.ltr(r["m"]), r["n"]) for r in months]), "التبرعات خلال 12 شهراً")
        + "</div>"
        + v.card(v.table(REQUEST_HEAD, request_rows(urgent), "لا توجد طلبات مفتوحة"),
                 "الطلبات المفتوحة الأكثر أهمية"))
    return rq.page("الرئيسية", body)


# =====================================================================
#  المتبرعون
# =====================================================================
# قائمة المتبرعين مع البحث والتصفية وتقسيم الصفحات.
@route("GET", "/donors", STAFF)
def donors(rq):
    where, args = [], []
    search = rq.query.get("q", "").strip()[:60]
    if search:
        pattern = "%" + re.sub(r"([\\%_])", r"\\\1", search.translate(ARABIC_DIGITS)) + "%"
        where.append("(d.full_name LIKE ? ESCAPE '\\' OR d.phone LIKE ? ESCAPE '\\')")
        args += [pattern, pattern]
    chosen_type, chosen_city = query_int(rq, "blood"), query_int(rq, "city")
    if chosen_type:
        where.append("d.blood_type_id = ?")
        args.append(chosen_type)
    if chosen_city:
        where.append("d.city_id = ?")
        args.append(chosen_city)
    clause = ("WHERE " + " AND ".join(where)) if where else ""
    total = rq.value("SELECT COUNT(*) FROM donors d " + clause, args)
    pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
    page = min(max(query_int(rq, "page") or 1, 1), pages)
    rows = rq.all(
        "SELECT d.*, t.code, c.name AS city FROM donors d "
        "JOIN blood_types t ON t.blood_type_id = d.blood_type_id "
        "JOIN cities c ON c.city_id = d.city_id " + clause
        + " ORDER BY d.donor_id DESC LIMIT ? OFFSET ?",
        args + [PAGE_SIZE, (page - 1) * PAGE_SIZE])
    filters = (
        '<form class="filters">'
        + v.inp("q", "search", search, 'placeholder="اسم أو رقم هاتف"')
        + v.select("blood", lookup(rq, "types"), chosen_type, "كل الفصائل", False)
        + v.select("city", lookup(rq, "cities"), chosen_city, "كل المحافظات", False)
        + "<button>بحث</button></form>")

    # يبني زر السابق أو التالي مع الحفاظ على خيارات البحث.
    def link(number, label):
        params = {"q": search, "blood": chosen_type or "", "city": chosen_city or "",
                  "page": number}
        return '<a class="button light" href="/donors?%s">%s</a>' % (v.e(urlencode(params)), label)

    pager = '<div class="pager">%s<span>صفحة %d من %d — %s متبرع</span>%s</div>' % (
        link(page - 1, "السابق") if page > 1 else "<i></i>", page, pages, format(total, ","),
        link(page + 1, "التالي") if page < pages else "<i></i>")
    listing = v.table(
        ["الاسم", "الفصيلة", "المحافظة", "الهاتف", "الحالة"],
        [['<a href="/donors/%d">%s</a>' % (r["donor_id"], v.e(r["full_name"])),
          v.blood(r["code"]), v.e(r["city"]), v.ltr(r["phone"]),
          '<span class="badge discarded">مستبعد</span>' if r["is_deferred"] else
          '<span class="badge available">نشط</span>' if r["is_available"] else
          '<span class="badge expired">غير متاح</span>'] for r in rows],
        "لا يوجد متبرعون بهذه المواصفات")
    return rq.page("المتبرعون", v.title(
        "المتبرعون", action='<a class="button" href="/donors/new">متبرع جديد</a>')
        + v.card(filters + listing + pager))


# نموذج إضافة متبرع من قبل الموظف.
def new_donor_form(rq, flash=None):
    form = ('<form method="post" action="/donors/new" class="grid">%s%s'
            '<button class="wide">حفظ</button></form>' % (v.token(rq.csrf), donor_fields(rq)))
    return rq.page("متبرع جديد", v.card(form, "إضافة متبرع جديد"), flash)


# فتح صفحة إضافة متبرع.
@route("GET", "/donors/new", STAFF)
def new_donor_page(rq):
    return new_donor_form(rq)


# يحفظ المتبرع الجديد في القاعدة.
@route("POST", "/donors/new", STAFF)
def new_donor(rq):
    try:
        donor_id = rq.con.execute(INSERT_DONOR, read_donor(rq) + (None,)).lastrowid
    except FormError as err:
        return new_donor_form(rq, ("error", str(err)))
    except sqlite3.IntegrityError:
        return new_donor_form(rq, ("error", "رقم الهاتف مسجل مسبقاً"))
    rq.flash("ok", "تمت إضافة المتبرع")
    return Redirect("/donors/%d" % donor_id)


# يجلب ملف متبرع واحد مع أهليته.
def donor_record(rq, donor_id):
    row = rq.one(
        "SELECT d.*, t.code, c.name AS city, "
        "(SELECT MAX(donated_on) FROM donations x WHERE x.donor_id = d.donor_id) AS last_donation,"
        "EXISTS(SELECT 1 FROM v_eligible_donors g WHERE g.donor_id = d.donor_id) AS eligible "
        "FROM donors d JOIN blood_types t ON t.blood_type_id = d.blood_type_id "
        "JOIN cities c ON c.city_id = d.city_id WHERE d.donor_id = ?", (donor_id,))
    if not row:
        raise HttpError(404, "المتبرع غير موجود")
    return row


# يوضح هل المتبرع مؤهل اليوم ولماذا.
def eligibility(donor):
    if donor["eligible"]:
        return '<div class="state ok">مؤهل للتبرع اليوم</div>'
    reason = "غير مؤهل حالياً (العمر أو الوزن)"
    if donor["is_deferred"]:
        reason = "مستبعد صحياً"
    elif donor["last_donation"] and (
            date.fromisoformat(donor["last_donation"]) + timedelta(days=90) > date.today()):
        reason = "يمكنه التبرع بعد %s" % (
            date.fromisoformat(donor["last_donation"]) + timedelta(days=90))
    elif not donor["is_available"]:
        reason = "أوقف استقبال التبليغات"
    return '<div class="state no">%s</div>' % v.e(reason)


# يعرض معلومات المتبرع.
def donor_details(donor):
    return '<dl>%s</dl>' % "".join(
        "<div><dt>%s</dt><dd>%s</dd></div>" % (k, value) for k, value in [
            ("الفصيلة", v.blood(donor["code"])), ("المحافظة", v.e(donor["city"])),
            ("الهاتف", v.ltr(donor["phone"])),
            ("الجنس", "ذكر" if donor["gender"] == "M" else "أنثى"),
            ("تاريخ الميلاد", v.ltr(donor["birth_date"])),
            ("الوزن", "%g كغم" % donor["weight_kg"])])


# جدول تبرعات المتبرع السابقة.
def donation_history(rq, donor_id):
    rows = rq.all(
        "SELECT x.*, b.name AS bank, u.status FROM donations x "
        "JOIN blood_banks b ON b.bank_id = x.bank_id "
        "JOIN blood_units u ON u.donation_id = x.donation_id "
        "WHERE x.donor_id = ? ORDER BY x.donated_on DESC", (donor_id,))
    return v.table(["التاريخ", "مصرف الدم", "الكمية", "حالة الكيس"],
                   [[v.ltr(r["donated_on"]), v.e(r["bank"]), "%d مل" % r["volume_ml"],
                     v.badge(r["status"])] for r in rows], "لا توجد تبرعات سابقة")


# صفحة ملف المتبرع مع نموذج تسجيل تبرع.
@route("GET", r"/donors/(\d{1,9})", STAFF)
def donor_page(rq, donor_id):
    donor = donor_record(rq, int(donor_id))
    bank = ""
    if rq.user["role"] == "admin":
        bank = v.field("مصرف الدم", v.select("bank", lookup(rq, "banks"), donor["city_id"]))
    form = ""
    if not donor["is_deferred"]:
        form = v.card(
            '<form method="post" action="/donors/%d/donate" class="grid">%s%s%s%s'
            '<button class="wide">تسجيل التبرع</button></form>' % (
                donor["donor_id"], v.token(rq.csrf), bank,
                v.date_fields(
                    "تاريخ التبرع", "donated_on",
                    (date.today().day, date.today().month, date.today().year),
                    range(date.today().year, date.today().year - 4, -1)),
                v.field("الكمية", v.select("volume", [(450, "450 مل"), (350, "350 مل")], 450))),
            "تسجيل تبرع جديد")
    body = (v.title(donor["full_name"], "متبرع رقم %d" % donor["donor_id"])
            + v.card(eligibility(donor) + donor_details(donor)) + form
            + v.card(donation_history(rq, donor["donor_id"]), "سجل التبرعات"))
    return rq.page("ملف متبرع", body)


# يسجل تبرعاً جديداً، وقواعد القاعدة ترفض المخالف.
@route("POST", r"/donors/(\d{1,9})/donate", STAFF)
def donate(rq, donor_id):
    donor = donor_record(rq, int(donor_id))
    try:
        bank = (rq.user["bank_id"] if rq.user["role"] == "staff"
                else rq.number("bank", "مصرف الدم", 1, 100000))
        rq.con.execute(
            "INSERT INTO donations (donor_id,bank_id,donated_on,volume_ml) VALUES (?,?,?,?)",
            (donor["donor_id"], bank, rq.day("donated_on", "التاريخ").isoformat(),
             rq.number("volume", "الكمية", 350, 500)))
        rq.flash("ok", "تم تسجيل التبرع، والكيس الآن قيد الفحص")
    except (FormError, sqlite3.IntegrityError) as err:
        rq.flash("error", str(err))   # رسائل القواعد تأتي من الـ triggers
    return Redirect("/donors/%d" % donor["donor_id"])


# =====================================================================
#  الفحوصات
# =====================================================================
# قائمة الأكياس التي تنتظر الفحص.
@route("GET", "/tests", STAFF)
def tests(rq):
    where, args = "WHERE u.status = 'testing' ", []
    if rq.user["role"] == "staff":
        where += "AND u.bank_id = ? "
        args.append(rq.user["bank_id"])
    total = rq.value("SELECT COUNT(*) FROM blood_units u " + where, args)
    rows = rq.all(
        "SELECT u.unit_id, x.donation_id, x.donated_on, d.full_name, t.code, b.name AS bank "
        "FROM blood_units u JOIN donations x ON x.donation_id = u.donation_id "
        "JOIN donors d ON d.donor_id = x.donor_id "
        "JOIN blood_types t ON t.blood_type_id = u.blood_type_id "
        "JOIN blood_banks b ON b.bank_id = u.bank_id " + where
        + "ORDER BY x.donated_on, x.donation_id LIMIT 50", args)
    cells = []
    for r in rows:
        boxes = "".join(
            '<label class="check"><input type="checkbox" name="%s" value="1">%s</label>' % (n, n.upper())
            for n in ("hiv", "hbv", "hcv", "syphilis"))
        cells.append([
            str(r["unit_id"]), v.e(r["full_name"]), v.blood(r["code"]), v.e(r["bank"]),
            v.ltr(r["donated_on"]),
            '<form method="post" action="/tests/%d" class="inline" dir="ltr">%s%s'
            '<button>حفظ النتيجة</button></form>' % (r["donation_id"], v.token(rq.csrf), boxes)])
    body = (v.title("فحوصات الدم", "%d كيس بانتظار الفحص. علّم على الفحص الموجب فقط، "
                    "وإذا كانت كلها سالبة اضغط حفظ مباشرة." % total)
            + v.card(v.table(["الكيس", "المتبرع", "الفصيلة", "المصرف", "تاريخ التبرع",
                              "النتيجة"], cells, "لا توجد أكياس بانتظار الفحص")))
    return rq.page("الفحوصات", body)


# يحفظ نتيجة الفحص، فيصبح الكيس متوفراً أو متلفاً.
@route("POST", r"/tests/(\d{1,9})", STAFF)
def save_test(rq, donation_id):
    unit = rq.one("SELECT * FROM blood_units WHERE donation_id = ?", (int(donation_id),))
    if not unit:
        raise HttpError(404, "التبرع غير موجود")
    if rq.user["role"] == "staff" and unit["bank_id"] != rq.user["bank_id"]:
        raise HttpError(403, "هذا الكيس يتبع مصرفا آخر")
    flags = [1 if rq.form.get(n) == "1" else 0 for n in ("hiv", "hbv", "hcv", "syphilis")]
    try:
        rq.con.execute(
            "INSERT INTO screening_tests VALUES (?,?,?,?,?,date('now','localtime'))",
            [int(donation_id)] + flags)
        if any(flags):
            rq.flash("error", "نتيجة موجبة: أتلف الكيس واستبعد المتبرع تلقائياً")
        else:
            rq.flash("ok", "النتيجة سليمة وأصبح الكيس متوفرا في المخزون")
    except sqlite3.IntegrityError:
        rq.flash("error", "نتيجة هذا الكيس مسجلة مسبقاً")
    return Redirect("/tests")


# =====================================================================
#  المخزون
# =====================================================================
# جدول المخزون لكل مصرف وفصيلة، والأكياس القريبة من الانتهاء.
@route("GET", "/inventory", ("admin", "staff", "hospital"))
def inventory(rq):
    db.expire_units(rq.con)
    types = lookup(rq, "types")
    counts = {(r["bank_id"], r["blood_type_id"]): r["units"]
              for r in rq.all("SELECT * FROM v_inventory")}
    rows = []
    for bank_id, name in lookup(rq, "banks"):
        values = [counts.get((bank_id, t), 0) for t, _ in types]
        rows.append([v.e(name)] + [
            '<span class="cell %s">%d</span>' % (
                "zero" if n == 0 else "low" if n < 3 else "good", n) for n in values
        ] + ["<b>%d</b>" % sum(values)])
    soon = rq.all(
        "SELECT u.unit_id, u.expires_on, t.code, b.name FROM blood_units u "
        "JOIN blood_types t ON t.blood_type_id = u.blood_type_id "
        "JOIN blood_banks b ON b.bank_id = u.bank_id WHERE u.status = 'available' "
        "AND u.expires_on BETWEEN date('now','localtime') AND date('now','localtime','+7 days') "
        "ORDER BY u.expires_on LIMIT 30")
    body = (
        v.title("مخزون الدم", "الأكياس الصالحة فقط (مفحوصة وغير منتهية)")
        + v.card(v.table(["مصرف الدم"] + [c for _, c in types] + ["المجموع"], rows))
        + v.card(v.table(["رقم الكيس", "الفصيلة", "المصرف", "ينتهي في"],
                         [[str(r["unit_id"]), v.blood(r["code"]), v.e(r["name"]),
                           v.ltr(r["expires_on"])] for r in soon],
                         "لا توجد أكياس قريبة الانتهاء"), "تنتهي صلاحيتها خلال 7 أيام"))
    return rq.page("المخزون", body)


# =====================================================================
#  طلبات الدم
# =====================================================================
# قائمة طلبات الدم ونموذج طلب جديد.
@route("GET", "/requests", ("admin", "staff", "hospital"))
def requests_page(rq):
    status = rq.query.get("status", "open")
    where, args = [], []
    if rq.user["role"] == "hospital":
        where.append("r.hospital_id = ?")
        args.append(rq.user["hospital_id"])
    if status == "open":
        where.append("r.status IN ('pending','partial')")
    elif status in ("fulfilled", "cancelled"):
        where.append("r.status = ?")
        args.append(status)
    order = (URGENCY_ORDER + ", r.requested_at") if status == "open" else "r.requested_at DESC"
    rows = rq.all(REQUEST_SQL + ("WHERE " + " AND ".join(where) if where else "")
                  + " ORDER BY " + order + " LIMIT 100", args)
    tabs = '<div class="tabs">%s</div>' % "".join(
        '<a href="/requests?status=%s"%s>%s</a>' % (key, ' class="on"' if key == status else "", label)
        for key, label in [("open", "المفتوحة"), ("fulfilled", "المكتملة"),
                           ("cancelled", "الملغاة"), ("all", "الكل")])
    body = v.title("طلبات الدم") + v.card(tabs + v.table(REQUEST_HEAD, request_rows(rows)))
    if rq.user["role"] in ("admin", "hospital"):
        hospital = ""
        if rq.user["role"] == "admin":
            hospital = v.field("المستشفى", v.select("hospital", lookup(rq, "hospitals"), None, "اختر"))
        form = (
            '<form method="post" action="/requests" class="grid" id="new">' + v.token(rq.csrf)
            + hospital
            + v.field("فصيلة المريض", v.select("blood_type", lookup(rq, "types"), None, "اختر"))
            + v.field("عدد الأكياس", v.inp("units", "number", "1", 'required min="1" max="50"'))
            + v.field("درجة الأهمية", v.select("urgency", list(v.URGENCY.items()), "normal"))
            + v.field("ملاحظات", v.inp("notes", extra='maxlength="200"'))
            + '<button class="wide">إرسال الطلب</button></form>')
        body += v.card(form, "طلب دم جديد")
    return rq.page("الطلبات", body)


# يحفظ طلب دم جديداً.
@route("POST", "/requests", ("admin", "hospital"))
def create_request(rq):
    try:
        hospital = (rq.user["hospital_id"] if rq.user["role"] == "hospital"
                    else rq.number("hospital", "المستشفى", 1, 100000))
        request_id = rq.con.execute(
            "INSERT INTO blood_requests (hospital_id,blood_type_id,units_needed,urgency,notes)"
            " VALUES (?,?,?,?,?)",
            (hospital, rq.number("blood_type", "الفصيلة", 1, 8),
             rq.number("units", "عدد الأكياس", 1, 50),
             rq.choice("urgency", "الأهمية", v.URGENCY),
             rq.form.get("notes", "").strip()[:200] or None)).lastrowid
    except (FormError, sqlite3.IntegrityError) as err:
        rq.flash("error", str(err))
        return Redirect("/requests")
    rq.flash("ok", "تم إرسال الطلب")
    return Redirect("/requests/%d" % request_id)


# يجلب طلباً ويمنع المستشفى من رؤية طلبات غيرها.
def blood_request(rq, request_id):
    row = rq.one(REQUEST_SQL + "WHERE r.request_id = ?", (int(request_id),))
    if not row:
        raise HttpError(404, "الطلب غير موجود")
    if rq.user["role"] == "hospital" and row["hospital_id"] != rq.user["hospital_id"]:
        raise HttpError(404, "الطلب غير موجود")
    return row


# البحث الطارئ: متبرعون مؤهلون ومتوافقون في نفس المحافظة.
def matching_donors(rq, blood_type, city, limit, exclude_request=0):
    """المتبرعون المؤهلون والمتوافقون في المحافظة: نفس الفصيلة أولاً ثم الأقدم تبرعاً."""
    return rq.all(
        "SELECT g.*, t.code FROM v_eligible_donors g "
        "JOIN blood_compatibility k ON k.donor_type_id = g.blood_type_id "
        "JOIN blood_types t ON t.blood_type_id = g.blood_type_id "
        "WHERE k.recipient_type_id = ? AND g.city_id = ? AND NOT EXISTS "
        "(SELECT 1 FROM emergency_calls c WHERE c.request_id = ? AND c.donor_id = g.donor_id) "
        "ORDER BY (g.blood_type_id <> ?), g.last_donation LIMIT ?",
        (blood_type, city, exclude_request, blood_type, limit))


# يعرض نتائج البحث الطارئ في جدول.
def donor_matches(rows):
    return v.table(
        ["الاسم", "الفصيلة", "الهاتف", "آخر تبرع"],
        [['<a href="/donors/%d">%s</a>' % (r["donor_id"], v.e(r["full_name"])),
          v.blood(r["code"]), v.ltr(r["phone"]), v.ltr(r["last_donation"] or "لم يتبرع بعد")]
         for r in rows], "لا يوجد متبرعون مؤهلون")


# زر يرسل نموذجاً محمياً.
def button(rq, action, label, cls=""):
    return ('<form method="post" action="%s">%s<button class="%s">%s</button></form>'
            % (action, v.token(rq.csrf), cls, label))


# تفاصيل الطلب: الأكياس المصروفة والتبليغ والمتبرعين المناسبين.
@route("GET", r"/requests/(\d{1,9})", ("admin", "staff", "hospital"))
def request_page(rq, request_id):
    row = blood_request(rq, request_id)
    rid, staff = row["request_id"], rq.user["role"] in STAFF
    is_open = row["status"] in ("pending", "partial")
    actions = ""
    if is_open and staff:
        actions += button(rq, "/requests/%d/allocate" % rid, "صرف الأكياس المتوافقة")
    if is_open and rq.user["role"] in ("admin", "hospital"):
        actions += button(rq, "/requests/%d/cancel" % rid, "إلغاء الطلب", "light")
    info = '<dl>%s</dl>' % "".join(
        "<div><dt>%s</dt><dd>%s</dd></div>" % pair for pair in [
            ("المستشفى", v.e(row["hospital_name"])), ("فصيلة المريض", v.blood(row["blood_type"])),
            ("المطلوب", "%d كيس" % row["units_needed"]), ("المتبقي", "%d كيس" % row["units_left"]),
            ("الأهمية", v.badge(row["urgency"], v.URGENCY)), ("الحالة", v.badge(row["status"])),
            ("وقت الطلب", v.ltr(row["requested_at"][:16])),
            ("ملاحظات", v.e(row["notes"] or "—"))])
    units = rq.all(
        "SELECT a.unit_id, a.allocated_at, t.code, b.name FROM request_units a "
        "JOIN blood_units u ON u.unit_id = a.unit_id "
        "JOIN blood_types t ON t.blood_type_id = u.blood_type_id "
        "JOIN blood_banks b ON b.bank_id = u.bank_id WHERE a.request_id = ? ORDER BY a.unit_id",
        (rid,))
    body = (v.title("طلب دم #%d" % rid, action='<div class="actions">%s</div>' % actions)
            + v.card(info)
            + v.card(v.table(["رقم الكيس", "الفصيلة", "من مصرف", "وقت الصرف"],
                             [[str(u["unit_id"]), v.blood(u["code"]), v.e(u["name"]),
                               v.ltr(u["allocated_at"][:16])] for u in units],
                             "لم يصرف أي كيس بعد"), "الأكياس المصروفة"))
    # المستشفى يرى بيانات المتبرع فقط بعد موافقته
    calls = rq.all(
        "SELECT c.*, d.full_name, d.phone FROM emergency_calls c "
        "JOIN donors d ON d.donor_id = c.donor_id WHERE c.request_id = ? "
        "ORDER BY (c.response <> 'accepted'), c.notified_at", (rid,))
    if calls:
        shown = calls if staff else [c for c in calls if c["response"] == "accepted"]
        summary = "<p>تم تبليغ %d متبرع، وافق منهم %d.</p>" % (
            len(calls), sum(c["response"] == "accepted" for c in calls))
        body += v.card(summary + v.table(
            ["المتبرع", "الهاتف", "الرد"],
            [[v.e(c["full_name"]), v.ltr(c["phone"]), v.badge(c["response"])] for c in shown],
            "لم يوافق أحد بعد"), "التبليغ الطارئ")
    if is_open and staff:
        matches = matching_donors(rq, row["blood_type_id"], row["city_id"], NOTIFY_LIMIT, rid)
        notify = ""
        if matches:
            notify = button(rq, "/requests/%d/notify" % rid,
                            "تبليغ هؤلاء (%d)" % len(matches), "urgent")
        body += v.card(donor_matches(matches) + notify,
                       "متبرعون مناسبون في محافظة المستشفى")
    return rq.page("طلب دم", body)


# يصرف الأكياس المتوافقة للطلب داخل معاملة واحدة.
@route("POST", r"/requests/(\d{1,9})/allocate", STAFF)
def allocate(rq, request_id):
    try:
        with db.transaction(rq.con):
            row = blood_request(rq, request_id)
            if row["status"] not in ("pending", "partial"):
                raise FormError("الطلب مغلق")
            sql = ("SELECT u.unit_id FROM blood_units u "
                   "JOIN blood_compatibility k ON k.donor_type_id = u.blood_type_id "
                   "JOIN blood_banks b ON b.bank_id = u.bank_id "
                   "WHERE k.recipient_type_id = ? AND u.status = 'available' "
                   "AND u.expires_on >= date('now','localtime') ")
            args = [row["blood_type_id"]]
            if rq.user["role"] == "staff":
                sql += "AND u.bank_id = ? "
                args.append(rq.user["bank_id"])
            # نفس المحافظة، ثم نفس الفصيلة، ثم الأقرب انتهاء
            sql += "ORDER BY (b.city_id <> ?), (u.blood_type_id <> ?), u.expires_on LIMIT ?"
            args += [row["city_id"], row["blood_type_id"], row["units_left"]]
            units = rq.all(sql, args)
            for unit in units:
                rq.con.execute("INSERT INTO request_units (unit_id, request_id) VALUES (?,?)",
                               (unit["unit_id"], row["request_id"]))
        if not units:
            rq.flash("error", "لا توجد أكياس متوافقة. استخدم التبليغ الطارئ للمتبرعين")
        elif len(units) < row["units_left"]:
            rq.flash("ok", "صرف %d كيس، وبقي %d" % (len(units), row["units_left"] - len(units)))
        else:
            rq.flash("ok", "صرف %d كيس واكتمل الطلب" % len(units))
    except (FormError, sqlite3.IntegrityError) as err:
        rq.flash("error", str(err))
    return Redirect("/requests/%d" % int(request_id))


# إلغاء طلب مفتوح.
@route("POST", r"/requests/(\d{1,9})/cancel", ("admin", "hospital"))
def cancel(rq, request_id):
    row = blood_request(rq, request_id)
    changed = rq.con.execute(
        "UPDATE blood_requests SET status = 'cancelled' WHERE request_id = ? "
        "AND status IN ('pending','partial')", (row["request_id"],)).rowcount
    rq.flash("ok" if changed else "error", "تم إلغاء الطلب" if changed else "الطلب مغلق")
    return Redirect("/requests/%d" % row["request_id"])


# يسجل نداءً طارئاً للمتبرعين المناسبين.
@route("POST", r"/requests/(\d{1,9})/notify", STAFF)
def notify(rq, request_id):
    with db.transaction(rq.con):
        row = blood_request(rq, request_id)
        matches = []
        if row["status"] in ("pending", "partial"):
            matches = matching_donors(rq, row["blood_type_id"], row["city_id"], NOTIFY_LIMIT,
                                      row["request_id"])
        rq.con.executemany("INSERT INTO emergency_calls (request_id, donor_id) VALUES (?,?)",
                           [(row["request_id"], m["donor_id"]) for m in matches])
    rq.flash("ok", "تم تسجيل تبليغ %d متبرع (يظهر لهم داخل حساباتهم)" % len(matches))
    return Redirect("/requests/%d" % row["request_id"])


# صفحة البحث الطارئ بالفصيلة والمحافظة.
@route("GET", "/emergency", STAFF)
def emergency(rq):
    chosen_type, chosen_city = query_int(rq, "blood"), query_int(rq, "city")
    form = (
        '<form class="filters">'
        + v.select("blood", lookup(rq, "types"), chosen_type, "فصيلة المريض")
        + v.select("city", lookup(rq, "cities"), chosen_city, "المحافظة")
        + '<button class="urgent">بحث عاجل</button></form>')
    body = v.title("البحث الطارئ", "أدخل فصيلة المريض ليظهر المخزون المتوافق والمتبرعون المؤهلون")
    body += v.card(form)
    if chosen_type and chosen_city:
        started = time.perf_counter()
        matches = matching_donors(rq, chosen_type, chosen_city, 50)
        elapsed = (time.perf_counter() - started) * 1000
        stock = rq.all(
            "SELECT i.bank_name, i.blood_type, i.units, i.nearest_expiry FROM v_inventory i "
            "JOIN blood_compatibility k ON k.donor_type_id = i.blood_type_id "
            "JOIN blood_banks b ON b.bank_id = i.bank_id "
            "WHERE k.recipient_type_id = ? ORDER BY (b.city_id <> ?), i.units DESC LIMIT 15",
            (chosen_type, chosen_city))
        body += v.card(v.table(
            ["المصرف", "الفصيلة", "العدد", "أقرب انتهاء"],
            [[v.e(s["bank_name"]), v.blood(s["blood_type"]), str(s["units"]),
              v.ltr(s["nearest_expiry"])] for s in stock], "لا يوجد مخزون متوافق"),
            "المخزون المتوافق (محافظتك أولاً)")
        body += v.card(
            "<p>أول %d متبرع مؤهل — زمن البحث %.1f ملي ثانية.</p>" % (len(matches), elapsed)
            + donor_matches(matches), "المتبرعون المؤهلون")
    return rq.page("بحث طارئ", body)


# =====================================================================
#  صفحة المتبرع
# =====================================================================
# يجلب ملف المتبرع المسجل دخوله فقط.
def own_donor(rq):
    row = rq.one("SELECT donor_id FROM donors WHERE user_id = ?", (rq.user["user_id"],))
    if not row:
        raise HttpError(404, "لا يوجد ملف متبرع مرتبط بهذا الحساب")
    return donor_record(rq, row["donor_id"])


# صفحة المتبرع: النداءات ومعلوماته وتبرعاته.
@route("GET", "/me", ("donor",))
def me(rq):
    donor = own_donor(rq)
    calls = rq.all(
        "SELECT c.*, r.hospital_name, r.city_name, r.blood_type, r.urgency FROM emergency_calls c "
        "JOIN v_open_requests r ON r.request_id = c.request_id WHERE c.donor_id = ? "
        "ORDER BY c.notified_at DESC", (donor["donor_id"],))
    alerts = ""
    for c in calls:
        reply = v.badge(c["response"])
        if c["response"] == "waiting":
            reply = (
                '<form method="post" action="/me/respond/%d" class="actions">%s'
                '<button name="answer" value="accepted">أستطيع التبرع</button>'
                '<button name="answer" value="declined" class="light">لا أستطيع</button></form>'
                % (c["request_id"], v.token(rq.csrf)))
        alerts += ('<div class="alert"><div><b>%s — %s</b><p>مريض فصيلته %s %s</p></div>%s</div>'
                   % (v.e(c["hospital_name"]), v.e(c["city_name"]), v.blood(c["blood_type"]),
                      v.badge(c["urgency"], v.URGENCY), reply))
    toggle = button(rq, "/me/availability",
                    "إيقاف التبليغات" if donor["is_available"] else "تفعيل التبليغات", "light")
    body = (v.title("أهلاً " + donor["full_name"], action=toggle)
            + (v.card(alerts, "نداءات طارئة", "danger") if alerts else "")
            + v.card(eligibility(donor) + donor_details(donor), "معلوماتي")
            + v.card(donation_history(rq, donor["donor_id"]), "تبرعاتي"))
    return rq.page("صفحتي", body)


# المتبرع يوافق على النداء أو يعتذر.
@route("POST", r"/me/respond/(\d{1,9})", ("donor",))
def respond(rq, request_id):
    donor = own_donor(rq)
    answer = rq.form.get("answer")
    if answer not in ("accepted", "declined"):
        raise HttpError(400, "رد غير صالح")
    changed = rq.con.execute(
        "UPDATE emergency_calls SET response = ?, responded_at = datetime('now','localtime') "
        "WHERE request_id = ? AND donor_id = ? AND response = 'waiting' AND request_id IN "
        "(SELECT request_id FROM v_open_requests)",
        (answer, int(request_id), donor["donor_id"])).rowcount
    rq.flash("ok" if changed else "error",
             "تم تسجيل ردك، شكراً لك" if changed else "هذا النداء لم يعد متاحا")
    return Redirect("/me")


# المتبرع يوقف استقبال التبليغات أو يفعلها.
@route("POST", "/me/availability", ("donor",))
def availability(rq):
    donor = own_donor(rq)
    rq.con.execute("UPDATE donors SET is_available = 1 - is_available WHERE donor_id = ?",
                   (donor["donor_id"],))
    rq.flash("ok", "تم تحديث حالتك")
    return Redirect("/me")


# =====================================================================
#  المستخدمون (للمدير)
# =====================================================================
# صفحة إدارة الحسابات (للمدير).
@route("GET", "/users", ("admin",))
def users(rq):
    rows = rq.all(
        "SELECT u.*, COALESCE(b.name, h.name, '—') AS place FROM users u "
        "LEFT JOIN blood_banks b ON b.bank_id = u.bank_id "
        "LEFT JOIN hospitals h ON h.hospital_id = u.hospital_id ORDER BY u.user_id DESC LIMIT 100")
    form = (
        '<form method="post" action="/users" class="grid">' + v.token(rq.csrf)
        + v.field("الاسم", v.inp("full_name"))
        + v.field("اسم المستخدم", v.inp("username", extra='required dir="ltr"'))
        + v.field("كلمة المرور", v.inp("password", "password",
                                       extra='required dir="ltr" minlength="8"'))
        + v.field("النوع", v.select("role", [("staff", "موظف مصرف"), ("hospital", "مستشفى"),
                                             ("admin", "مدير")], "staff"))
        + v.field("مصرف الدم (للموظف)", v.select("bank", lookup(rq, "banks"), None, "—", False))
        + v.field("المستشفى (لحساب المستشفى)",
                  v.select("hospital", lookup(rq, "hospitals"), None, "—", False))
        + '<button class="wide">إضافة</button></form>')
    listing = v.table(
        ["اسم المستخدم", "الاسم", "النوع", "الجهة", "تاريخ الإنشاء"],
        [[v.ltr(r["username"]), v.e(r["full_name"]), v.ROLE[r["role"]], v.e(r["place"]),
          v.ltr(r["created_at"][:10])] for r in rows])
    return rq.page("المستخدمون", v.title("المستخدمون") + v.card(form, "مستخدم جديد")
                   + v.card(listing, "آخر 100 حساب"))


# إضافة حساب موظف أو مستشفى أو مدير.
@route("POST", "/users", ("admin",))
def create_user(rq):
    try:
        name = rq.text("full_name", "الاسم", 3, 80)
        username = rq.text("username", "اسم المستخدم", 3, 30)
        password = rq.form.get("password", "")
        if len(password) < 8:
            raise FormError("كلمة المرور 8 أحرف على الأقل")
        role = rq.choice("role", "النوع", ("staff", "hospital", "admin"))
        bank = rq.number("bank", "مصرف الدم", 1, 100000) if role == "staff" else None
        hospital = rq.number("hospital", "المستشفى", 1, 100000) if role == "hospital" else None
        rq.con.execute(
            "INSERT INTO users (username,password_hash,full_name,role,bank_id,hospital_id)"
            " VALUES (?,?,?,?,?,?)",
            (username, db.hash_password(password), name, role, bank, hospital))
        rq.flash("ok", "تمت إضافة المستخدم")
    except FormError as err:
        rq.flash("error", str(err))
    except sqlite3.IntegrityError:
        rq.flash("error", "اسم المستخدم مستخدم مسبقاً")
    return Redirect("/users")


# =====================================================================
#  صفحة قاعدة البيانات (لعرض المشروع)
# =====================================================================
# صفحة عرض القاعدة: المخطط والجداول وتأثير الفهارس.
@route("GET", "/database", STAFF)
def database_page(rq):
    names = rq.all("SELECT type, name FROM sqlite_master WHERE name NOT LIKE 'sqlite_%' "
                   "ORDER BY type, name")
    by_type = {}
    for r in names:
        by_type.setdefault(r["type"], []).append(r["name"])
    counts = [(t, rq.value('SELECT COUNT(*) FROM "%s"' % t)) for t in by_type["table"]]
    sample = (
        "SELECT donor_id FROM donors WHERE blood_type_id = 1 AND city_id = 1 "
        "AND is_deferred = 0 AND is_available = 1")
    started = time.perf_counter()
    found = len(rq.all(sample))
    fast = (time.perf_counter() - started) * 1000
    started = time.perf_counter()
    rq.all(sample.replace("FROM donors", "FROM donors NOT INDEXED"))
    slow = (time.perf_counter() - started) * 1000
    plan = "\n".join(r["detail"] for r in rq.all("EXPLAIN QUERY PLAN " + sample))
    speed = (
        "<p>بحث عن متبرعي O- في بغداد (%d نتيجة):</p>" % found
        + v.stats([("مع الفهرس (ملي ثانية)", "%.2f" % fast),
                   ("بدون فهرس (ملي ثانية)", "%.2f" % slow)])
        + '<pre dir="ltr">%s\n\n%s</pre>' % (v.e(sample), v.e(plan)))
    objects = '<div class="two">%s%s%s</div>' % tuple(
        v.card('<ul class="code" dir="ltr">%s</ul>'
               % "".join("<li>%s</li>" % v.e(n) for n in by_type[key]), label)
        for key, label in [("view", "العروض Views"), ("trigger", "القواعد Triggers"),
                           ("index", "الفهارس Indexes")])
    body = (
        v.title("قاعدة البيانات", "هذه الصفحة تقرأ تركيب القاعدة مباشرة",
                '<a class="button" href="/database/schema.sql">تنزيل ملف SQL</a>')
        + v.stats([("جدول", len(by_type["table"])), ("سجل", sum(n for _, n in counts))])
        + v.card('<div class="diagram" dir="ltr">%s</div>' % erd.svg(rq.con), "مخطط ERD")
        + v.card(v.table(["الجدول", "عدد السجلات"],
                         [[v.ltr(t), format(n, ",")] for t, n in counts]), "الجداول")
        + v.card(speed, "تأثير الفهارس على السرعة") + objects)
    return rq.page("قاعدة البيانات", body)


# صفحة عرض الكود وشرحه (للمدير فقط).
@route("GET", "/code", ("admin",))
def code_page(rq):
    index = query_int(rq, "file") or 0
    if not 0 <= index < len(codeview.FILES):
        raise HttpError(404, "الملف غير موجود")
    path, name, points = codeview.FILES[index]
    lines = codeview.read(index)
    tabs = '<div class="files">%s</div>' % "".join(
        '<a href="/code?file=%d"%s>%s</a>' % (i, ' class="on"' if i == index else "", v.e(item[1]))
        for i, item in enumerate(codeview.FILES))
    explain = '<p>%s — %d سطر</p><ul class="explain">%s</ul>' % (
        v.ltr(path), len(lines), "".join("<li>%s</li>" % v.e(p) for p in points))
    jumps = '<div class="jumps">%s</div>' % "".join(
        '<a href="#L%d">%s</a>' % (number, v.e(text)) for number, text in codeview.parts(path, lines))
    body = (v.title("عرض الكود وشرحه", "اختر ملفا، ثم اضغط على قسم للانتقال إلى مكانه")
            + v.card(tabs, "ملفات المشروع")
            + v.card(explain, "شرح الملف: " + name)
            + v.card(jumps, "أقسام الملف")
            + v.card(codeview.source(path, lines), "الكود"))
    return rq.page("عرض الكود", body)


# تنزيل ملف تركيب القاعدة.
@route("GET", "/database/schema.sql", STAFF)
def schema_file(rq):
    return ("text/plain; charset=utf-8", db.SCHEMA.read_bytes())


# =====================================================================
#  الخادم
# =====================================================================
# الخادم نفسه: يستقبل كل طلب ويوجهه إلى الدالة المناسبة.
class Handler(BaseHTTPRequestHandler):
    server_version = "BloodBank"
    sys_version = ""
    timeout = 20

    # طلبات فتح الصفحات.
    def do_GET(self):
        self.handle_request("GET")

    # طلبات إرسال النماذج.
    def do_POST(self):
        self.handle_request("POST")

    # يفتح الاتصال، يعرف المستخدم من الجلسة، ويعالج الأخطاء.
    def handle_request(self, method):
        parts = urlsplit(self.path)
        if method == "GET" and parts.path == "/static/style.css":
            data = (db.BASE / "static" / "style.css").read_bytes()
            return self.send(200, data, "text/css; charset=utf-8")
        con = None
        try:
            host = self.headers.get("Host", "")
            if host.rsplit(":", 1)[0].lower() not in ALLOWED_HOSTS:
                return self.send(403, b"Forbidden", "text/plain")
            con = db.connect()
            form = self.read_form() if method == "POST" else {}
            jar = cookies.SimpleCookie()
            try:
                jar.load(self.headers.get("Cookie", ""))
            except cookies.CookieError:
                pass
            session = None
            if "sid" in jar:
                session = con.execute(
                    "SELECT s.token, s.csrf_token, u.* FROM sessions s "
                    "JOIN users u ON u.user_id = s.user_id WHERE s.token = ? "
                    "AND s.expires_at > datetime('now','localtime')",
                    (jar["sid"].value,)).fetchone()
            query = {k: vals[0] for k, vals in parse_qs(parts.query).items()}
            request = Request(con, parts.path, query, form, session)
            self.dispatch(method, request)
        except HttpError as err:
            self.error_page(err.status, err.message)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            import traceback
            traceback.print_exc()
            self.error_page(500, "حدث خطأ غير متوقع")
        finally:
            if con:
                con.close()

    # يقرأ بيانات النموذج المرسل ويحدد حجمها الأقصى.
    def read_form(self):
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            raise HttpError(400, "طلب غير صالح")
        if not 0 <= length <= 65536:
            raise HttpError(413, "الطلب كبير جداً")
        data = self.rfile.read(length).decode("utf-8", "replace")
        return {k: vals[0] for k, vals in parse_qs(data).items()}

    # يطابق الرابط ويفحص الصلاحية ورمز الحماية ثم ينفذ الدالة.
    def dispatch(self, method, request):
        for verb, pattern, roles, fn in ROUTES:
            match = pattern.match(request.path)
            if verb != method or not match:
                continue
            if roles is not None:
                if not request.user:
                    return self.redirect(Redirect("/login"))
                if request.user["role"] not in roles:
                    raise HttpError(403, "ليس لديك صلاحية لهذه الصفحة")
            if method == "POST":
                origin = self.headers.get("Origin")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    raise HttpError(403, "مصدر الطلب غير مسموح")
                if roles is not None and not secrets.compare_digest(
                        request.form.get("csrf", "").encode(), request.csrf.encode()):
                    raise HttpError(403, "انتهت صلاحية النموذج، أعد تحميل الصفحة")
            result = fn(request, *match.groups())
            if isinstance(result, Redirect):
                return self.redirect(result)
            if isinstance(result, tuple):
                return self.send(200, result[1], result[0])
            return self.send(200, result.encode(), "text/html; charset=utf-8")
        raise HttpError(404, "الصفحة غير موجودة")

    # يعرض صفحة خطأ.
    def error_page(self, status, message):
        body = v.card('<p>%s</p><a class="button" href="/">العودة للرئيسية</a>' % v.e(message),
                      "خطأ %d" % status)
        self.send(status, v.layout("خطأ", body).encode(), "text/html; charset=utf-8")

    # يرسل أمر الانتقال للمتصفح.
    def redirect(self, result):
        self.send_response(303)
        self.send_header("Location", result.to)
        if result.cookie:
            self.send_header("Set-Cookie", result.cookie)
        self.send_header("Content-Length", "0")
        self.end_headers()

    # يرسل الرد مع ترويسات الحماية.
    def send(self, status, data, content_type):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; "
                         "frame-ancestors 'self' https://abdulmalik800.github.io; "
                         "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                         "font-src https://fonts.gstatic.com")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


# هل الموقع مفتوح للشبكة وليس للجهاز فقط.
def is_public():
    return HOST not in LOCAL_HOSTS or bool(ALLOWED_HOSTS - set(LOCAL_HOSTS))


# الحسابات التي ما زالت بكلمة المرور التجريبية.
def default_password_users(con):
    """الحسابات التي ما زالت بكلمة المرور التجريبية."""
    rows = con.execute("SELECT username, password_hash FROM users WHERE role <> 'donor'")
    return [r["username"] for r in rows
            if db.check_password(seed.DEMO_PASSWORD, r["password_hash"])]


# نقطة التشغيل: يجهز القاعدة ويشغل الخادم.
def main():
    if not db.DB_PATH.exists():
        print("أول تشغيل: جاري إنشاء قاعدة بيانات فارغة...")
        seed.seed(db.DB_PATH, int(os.environ.get("BLOODBANK_DEMO_DONORS", "0")))
    con = db.connect()
    db.expire_units(con)
    weak = default_password_users(con) if is_public() else []
    con.close()
    if weak:
        raise SystemExit(
            "لا يمكن تشغيل الموقع على الشبكة بكلمة المرور التجريبية.\n"
            "غيرها لكل حساب: " + "  ".join("python3 set_password.py %s" % u for u in weak))
    port = int(os.environ.get("PORT", "8000"))
    try:
        server = ThreadingHTTPServer((HOST, port), Handler)
    except OSError:
        raise SystemExit("تعذر الاستماع على %s:%d (المنفذ مشغول؟)" % (HOST, port))
    print("الموقع يعمل على  http://%s:%d   (للإيقاف: Ctrl+C)" % (HOST, port), flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nتم الإيقاف")


if __name__ == "__main__":
    main()
