# ======================================================================
# ينشئ قاعدة البيانات: نظيفة بدون متبرعين، أو مملوءة ببيانات وهمية للاختبار.
# ======================================================================
"""إنشاء القاعدة: فارغة من المتبرعين، أو مملوءة ببيانات وهمية للاختبار.

    python3 seed.py                         # قاعدة نظيفة بدون متبرعين
    python3 seed.py --donors 20000 --force  # بيانات وهمية (تمسح القاعدة الحالية)
"""
import argparse
import os
import random
import time
from collections import deque
from datetime import date, datetime, timedelta

import db

# حسابات العرض التجريبية (للتشغيل المحلي فقط)
# كلمة المرور التجريبية للتشغيل المحلي فقط.
DEMO_PASSWORD = "demo1234"

# المحافظات العراقية.
CITIES = [
    "بغداد", "البصرة", "نينوى", "أربيل", "النجف", "كربلاء", "بابل", "ذي قار",
    "الأنبار", "ديالى", "كركوك", "صلاح الدين", "واسط", "ميسان", "المثنى",
    "القادسية", "دهوك", "السليمانية",
]
# نسبة توزيع المتبرعين الوهميين على المحافظات.
CITY_WEIGHTS = [24, 11, 11, 7, 5, 4, 6, 6, 5, 5, 5, 4, 4, 3, 2, 4, 4, 6]

# فصائل الدم الثمانية.
BLOOD = ["O-", "O+", "A-", "A+", "B-", "B+", "AB-", "AB+"]
# نسبة انتشار كل فصيلة في البيانات الوهمية.
BLOOD_WEIGHTS = [4, 33, 3, 27, 2, 22, 1, 8]

# من يستلم من: المتبرع -> المستلمون
# جدول التوافق: كل فصيلة لمن تعطي.
COMPAT = {
    "O-": BLOOD,
    "O+": ["O+", "A+", "B+", "AB+"],
    "A-": ["A-", "A+", "AB-", "AB+"],
    "A+": ["A+", "AB+"],
    "B-": ["B-", "B+", "AB-", "AB+"],
    "B+": ["B+", "AB+"],
    "AB-": ["AB-", "AB+"],
    "AB+": ["AB+"],
}

# أسماء ذكور للبيانات الوهمية.
MALE = ["علي", "محمد", "حسين", "أحمد", "حسن", "عباس", "مصطفى", "كرار", "سجاد", "عمر",
        "يوسف", "مرتضى", "حيدر", "زيد", "ليث", "سيف", "أمير", "منتظر", "رضا", "إبراهيم"]
# أسماء إناث للبيانات الوهمية.
FEMALE = ["زهراء", "فاطمة", "زينب", "مريم", "نور", "رقية", "سارة", "آية", "هدى", "رسل",
          "بنين", "تبارك", "دعاء", "شهد", "غدير"]
# ألقاب للبيانات الوهمية.
FAMILY = ["الساعدي", "العبيدي", "التميمي", "الجبوري", "الموسوي", "الكعبي", "الربيعي",
          "الدليمي", "الخفاجي", "الزيدي", "المالكي", "الشمري", "العزاوي", "الحسني",
          "اللامي", "البياتي", "الطائي", "الأسدي"]


# يحسب تاريخاً قبل عدد من السنوات.
def years_ago(day, years):
    try:
        return day.replace(year=day.year - years)
    except ValueError:
        return day.replace(year=day.year - years, day=28)


# ينشئ القاعدة ويملأ الجداول الأساسية ثم البيانات الوهمية إن طلبت.
def seed(path, donor_count=0, rng_seed=7):
    rng = random.Random(rng_seed)
    today = date.today()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    if tmp.exists():
        tmp.unlink()
    con = db.connect(tmp)
    db.create_schema(con)

    with db.transaction(con):
        con.executemany("INSERT INTO cities VALUES (?,?)", list(enumerate(CITIES, 1)))
        con.executemany("INSERT INTO blood_types VALUES (?,?)", list(enumerate(BLOOD, 1)))
        type_id = {c: i for i, c in enumerate(BLOOD, 1)}
        con.executemany(
            "INSERT INTO blood_compatibility VALUES (?,?)",
            [(type_id[d], type_id[r]) for d, rs in COMPAT.items() for r in rs],
        )

        bank_city = {}
        for city in range(1, len(CITIES) + 1):
            bank_city[city] = city
            con.execute(
                "INSERT INTO blood_banks VALUES (?,?,?,?)",
                (city, "مصرف دم %s" % CITIES[city - 1], city, "0780%07d" % city),
            )
        hospitals = []
        kinds = ["مستشفى %s العام", "مستشفى %s التعليمي", "مستشفى الطوارئ في %s"]
        for city in range(1, len(CITIES) + 1):
            for k in range(3 if city <= 4 else 2):
                hid = len(hospitals) + 1
                hospitals.append(hid)
                con.execute(
                    "INSERT INTO hospitals VALUES (?,?,?,?)",
                    (hid, kinds[k] % CITIES[city - 1], city, "0781%07d" % hid),
                )

        pw = db.hash_password(os.environ.get("BLOODBANK_PASSWORD") or DEMO_PASSWORD)
        accounts = [
            (1, "admin", pw, "مدير النظام", "admin", None, None),
            (2, "staff", pw, "موظف مصرف دم بغداد", "staff", 1, None),
            (3, "hospital", pw, "مسؤول مستشفى بغداد العام", "hospital", None, 1),
        ]
        if donor_count:
            accounts.append((4, "donor", pw, "متبرع تجريبي", "donor", None, None))
        con.executemany(
            "INSERT INTO users (user_id,username,password_hash,full_name,role,bank_id,hospital_id)"
            " VALUES (?,?,?,?,?,?,?)", accounts)

    # قاعدة نظيفة: بدون متبرعين ولا تبرعات ولا طلبات
    if not donor_count:
        _finish(con, tmp, path)
        return

    # ---------- المتبرعون ----------
    donors, donations = [], []
    donation_id = 0
    for donor_id in range(1, donor_count + 1):
        gender = "M" if rng.random() < 0.72 else "F"
        first = rng.choice(MALE if gender == "M" else FEMALE)
        name = "%s %s %s" % (first, rng.choice(MALE), rng.choice(FAMILY))
        age = rng.randint(18, 60)
        birth = years_ago(today, age) - timedelta(days=rng.randint(0, 364))
        weight = round(rng.uniform(50, 110), 1) if rng.random() > 0.02 else round(rng.uniform(42, 49), 1)
        blood = rng.choices(range(1, 9), weights=BLOOD_WEIGHTS)[0]
        city = rng.choices(range(1, len(CITIES) + 1), weights=CITY_WEIGHTS)[0]
        user_id = None
        if donor_id == 1:  # حساب المتبرع التجريبي: مؤهل ويتبرع منذ مدة
            name, gender, weight, blood, city, user_id = "متبرع تجريبي", "M", 78.0, 1, 1, 4
            birth = years_ago(today, 28)
        donors.append((donor_id, user_id, name, "077%08d" % donor_id, gender, birth.isoformat(),
                       weight, blood, city,
                       0 if donor_id > 1 and rng.random() < 0.08 else 1))

        if weight < 50:
            continue
        if donor_id == 1:
            dates = [today - timedelta(days=d) for d in (130, 290, 480)]
        elif rng.random() < 0.30:
            continue
        else:
            dates = []
            day = today - timedelta(days=rng.randint(0, 900))
            for _ in range(rng.choices([1, 2, 3, 4, 5, 6], weights=[30, 28, 20, 12, 6, 4])[0]):
                if day < today - timedelta(days=1095) or day < years_ago(birth, -18):
                    break
                dates.append(day)
                day -= timedelta(days=90 + rng.randint(0, 220))
        for day in dates:
            donation_id += 1
            donations.append((donation_id, donor_id, city, day.isoformat(),
                              rng.choice([450, 450, 450, 350])))

    with db.transaction(con):
        con.executemany(
            "INSERT INTO donors (donor_id,user_id,full_name,phone,gender,birth_date,weight_kg,"
            "blood_type_id,city_id,is_available) VALUES (?,?,?,?,?,?,?,?,?,?)", donors)
        donations.sort(key=lambda r: r[3])
        con.executemany("INSERT INTO donations VALUES (?,?,?,?,?)", donations)

        # ---------- الفحوصات: آخر يومين تبقى قيد الفحص ----------
        latest = {}
        for d in donations:
            latest[d[1]] = d[0]
        cutoff = (today - timedelta(days=1)).isoformat()
        clean, positive = [], []
        for d in donations:
            if d[3] >= cutoff:
                continue
            tested = (date.fromisoformat(d[3]) + timedelta(days=1)).isoformat()
            if d[1] > 1 and latest[d[1]] == d[0] and rng.random() < 0.006:
                flags = [0, 0, 0, 0]
                flags[rng.randrange(4)] = 1
                positive.append((d[0], *flags, tested))
            else:
                clean.append((d[0], 0, 0, 0, 0, tested))
        con.executemany("INSERT INTO screening_tests VALUES (?,?,?,?,?,?)", clean + positive)

    # ---------- الطلبات والصرف يوما بيوم (الأقدم انتهاء يصرف أولا) ----------
    arrivals = {}
    for row in con.execute(
        "SELECT u.unit_id, u.blood_type_id, u.expires_on, d.donated_on FROM blood_units u "
        "JOIN donations d ON d.donation_id = u.donation_id "
        "WHERE u.status = 'available' ORDER BY d.donated_on, u.unit_id"
    ):
        ready = date.fromisoformat(row["donated_on"]) + timedelta(days=1)
        arrivals.setdefault(ready, []).append(
            (row["unit_id"], row["blood_type_id"], row["expires_on"]))

    pools = {t: deque() for t in range(1, 9)}
    donors_of = {  # لكل فصيلة مستلمة: الفصائل المناسبة، المطابقة أولا
        type_id[r]: [type_id[r]] + [type_id[d] for d in BLOOD if r in COMPAT[d] and d != r]
        for r in BLOOD
    }
    start = today - timedelta(days=1095)
    per_day = max(donor_count * 0.18 / 1095, 0.2)
    request_id = 0
    cancelled = []
    with db.transaction(con):
        for offset in range(0, 1096):
            day = start + timedelta(days=offset)
            iso = day.isoformat()
            for unit_id, blood, expires in arrivals.get(day, []):
                pools[blood].append((unit_id, expires))
            for pool in pools.values():
                while pool and pool[0][1] < iso:
                    pool.popleft()
            # التبرعات القديمة أكثر كثافة في البيانات الوهمية فيزيد الطلب معها
            rate = per_day * (1.7 if (today - day).days > 120 else 1.0)
            count = int(rate) + (1 if rng.random() < rate % 1 else 0)
            for _ in range(count):
                request_id += 1
                blood = rng.choices(range(1, 9), weights=BLOOD_WEIGHTS)[0]
                need = rng.randint(1, 7)
                urgency = rng.choices(["normal", "urgent", "critical"], weights=[60, 28, 12])[0]
                hospital = 1 if rng.random() < 0.06 else rng.choice(hospitals)
                when = "%s %02d:%02d:00" % (iso, rng.randint(0, 23), rng.randint(0, 59))
                if day == today:
                    when = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                con.execute(
                    "INSERT INTO blood_requests (request_id,hospital_id,blood_type_id,units_needed,"
                    "urgency,requested_at) VALUES (?,?,?,?,?,?)",
                    (request_id, hospital, blood, need, urgency, when))
                recent = (today - day).days < 5
                if recent and rng.random() < 0.55:
                    if rng.random() < 0.6:
                        continue          # يبقى بانتظار الصرف
                    need_now = need // 2  # صرف جزئي
                else:
                    need_now = need
                given = 0
                for t in donors_of[blood]:
                    while given < need_now and pools[t]:
                        unit_id, _expires = pools[t].popleft()
                        con.execute("INSERT INTO request_units VALUES (?,?,?)",
                                    (unit_id, request_id, when))
                        given += 1
                    if given == need_now:
                        break
                if given < need and not recent:
                    cancelled.append((request_id,))
        con.executemany(
            "UPDATE blood_requests SET status = 'cancelled' WHERE request_id = ?", cancelled)
        db.expire_units(con)

        # ---------- تبليغ طارئ للمتبرع التجريبي ----------
        row = con.execute(
            "SELECT request_id FROM v_open_requests WHERE city_id = 1 LIMIT 1").fetchone()
        if row is None:
            cur = con.execute(
                "INSERT INTO blood_requests (hospital_id,blood_type_id,units_needed,urgency)"
                " VALUES (1,1,3,'critical')")
            call_request = cur.lastrowid
        else:
            call_request = row["request_id"]
        # فصيلة المتبرع التجريبي O- تناسب جميع المرضى
        con.execute("INSERT INTO emergency_calls (request_id, donor_id) VALUES (?, 1)",
                    (call_request,))

    _finish(con, tmp, path)


# يحفظ القاعدة الجديدة مكان القديمة.
def _finish(con, tmp, path):
    """إغلاق القاعدة المؤقتة ووضعها مكان القاعدة الحالية."""
    con.execute("ANALYZE")
    con.execute("PRAGMA journal_mode = WAL")
    con.close()
    for suffix in ("-wal", "-shm"):
        extra = path.with_name(path.name + suffix)
        if extra.exists():
            extra.unlink()
    os.replace(tmp, path)


# يتأكد هل القاعدة تحتوي بيانات حتى لا تمسح بالخطأ.
def has_data(path):
    if not path.exists():
        return False
    con = db.connect(path)
    try:
        return con.execute("SELECT EXISTS(SELECT 1 FROM donors) "
                           "OR EXISTS(SELECT 1 FROM blood_requests)").fetchone()[0] == 1
    finally:
        con.close()


# قراءة خيارات الأمر وتشغيل الإنشاء.
def main():
    parser = argparse.ArgumentParser(description="إنشاء قاعدة البيانات")
    parser.add_argument("--donors", type=int, default=0,
                        help="عدد المتبرعين الوهميين (0 = قاعدة نظيفة)")
    parser.add_argument("--force", action="store_true", help="امسح البيانات الحالية")
    args = parser.parse_args()
    if args.donors < 0:
        parser.error("--donors cannot be negative")
    if has_data(db.DB_PATH) and not args.force:
        parser.error("القاعدة الحالية تحتوي بيانات. أضف --force لمسحها")
    print("جاري إنشاء القاعدة... (أوقف الموقع قبل إعادة الإنشاء)")
    started = time.time()
    seed(db.DB_PATH, args.donors)
    con = db.connect()
    for table in ("users", "donors", "donations", "blood_units", "screening_tests",
                  "blood_requests", "request_units"):
        print("  %-18s %10s" % (table, format(con.execute(
            "SELECT COUNT(*) FROM %s" % table).fetchone()[0], ",")))
    con.close()
    print("تم خلال %.1f ثانية: %s" % (time.time() - started, db.DB_PATH))


if __name__ == "__main__":
    main()
