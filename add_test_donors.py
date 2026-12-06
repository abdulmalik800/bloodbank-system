# ======================================================================
# يضيف متبرعين وهميين متنوعين فوق القاعدة الحالية للاختبار.
# ======================================================================
"""Add fake test donors on top of the current database (accounts are not touched).

    python3 add_test_donors.py 1500

Test donors have phone numbers starting with 07500.
"""
import random
import sys
from datetime import date, timedelta

import db
import seed

# بداية أرقام هواتف المتبرعين الوهميين لتمييزهم.
PREFIX = "07500"
# أنواع المتبرعين: جديد، تبرع حديثاً، قديم، غير متاح، وزن قليل، قيد الفحص، فحص موجب.
KINDS = ["never", "recent", "old", "unavailable", "underweight", "testing", "positive"]
# نسبة كل نوع.
KIND_WEIGHTS = [35, 22, 25, 8, 4, 4, 2]


# يضيف المتبرعين وتبرعاتهم وفحوصاتهم داخل معاملة واحدة.
def add(con, count, rng_seed=2026):
    rng = random.Random(rng_seed)
    today = date.today()
    if con.execute("SELECT 1 FROM donors WHERE phone LIKE ?", (PREFIX + "%",)).fetchone():
        raise SystemExit("Test donors already exist. Nothing was changed.")
    with db.transaction(con):
        for i in range(1, count + 1):
            gender = "M" if rng.random() < 0.65 else "F"
            first = rng.choice(seed.MALE if gender == "M" else seed.FEMALE)
            name = "%s %s %s" % (first, rng.choice(seed.MALE), rng.choice(seed.FAMILY))
            # the first donors cover every blood type and every city
            blood = i % 8 + 1 if i <= 80 else rng.choices(range(1, 9), seed.BLOOD_WEIGHTS)[0]
            city = i % 18 + 1 if i <= 90 else rng.choices(range(1, 19), seed.CITY_WEIGHTS)[0]
            kind = rng.choices(KINDS, KIND_WEIGHTS)[0]
            donates = kind in ("recent", "old", "testing", "positive")
            age = rng.randint(21 if donates else 18, 64)
            birth = seed.years_ago(today, age) - timedelta(days=rng.randint(0, 300))
            weight = rng.randint(42, 49) if kind == "underweight" else rng.randint(50, 115)
            donor_id = con.execute(
                "INSERT INTO donors (full_name,phone,gender,birth_date,weight_kg,blood_type_id,"
                "city_id,is_available) VALUES (?,?,?,?,?,?,?,?)",
                (name, PREFIX + "%06d" % i, gender, birth.isoformat(), weight, blood, city,
                 0 if kind == "unavailable" else 1)).lastrowid
            if not donates:
                continue
            if kind == "old":
                ago = rng.randint(91, 700)
            elif kind == "testing":
                ago = rng.randint(0, 1)
            else:
                ago = rng.randint(2, 38)
            day = today - timedelta(days=ago)
            donation_id = con.execute(
                "INSERT INTO donations (donor_id,bank_id,donated_on,volume_ml) VALUES (?,?,?,?)",
                (donor_id, city, day.isoformat(), rng.choice([450, 450, 350]))).lastrowid
            if kind == "testing":
                continue
            flags = [0, 0, 0, 0]
            if kind == "positive":
                flags[rng.randrange(4)] = 1
            con.execute("INSERT INTO screening_tests VALUES (?,?,?,?,?,?)",
                        [donation_id] + flags + [(day + timedelta(days=1)).isoformat()])
        db.expire_units(con)


# يشغل الإضافة ويطبع الأعداد.
def main():
    count = int(sys.argv[1]) if len(sys.argv) > 1 else 1500
    if not 1 <= count <= 100000:
        raise SystemExit("count must be between 1 and 100000")
    con = db.connect()
    add(con, count)
    for label, sql in [
        ("donors", "SELECT COUNT(*) FROM donors"),
        ("eligible today", "SELECT COUNT(*) FROM v_eligible_donors"),
        ("donations", "SELECT COUNT(*) FROM donations"),
        ("units in stock", "SELECT COALESCE(SUM(units),0) FROM v_inventory"),
        ("units in testing", "SELECT COUNT(*) FROM blood_units WHERE status='testing'"),
        ("deferred donors", "SELECT COUNT(*) FROM donors WHERE is_deferred=1"),
        ("user accounts", "SELECT COUNT(*) FROM users"),
    ]:
        print("%-18s %d" % (label, con.execute(sql).fetchone()[0]))
    print(con.execute("PRAGMA integrity_check").fetchone()[0],
          len(con.execute("PRAGMA foreign_key_check").fetchall()))
    con.close()


if __name__ == "__main__":
    main()
