# ======================================================================
# تصفية القاعدة: يحذف كل المتبرعين والطلبات ويبقي متبرعاً واحداً وحسابات الإدارة.
# ======================================================================
"""    python3 keep_only.py <رقم هاتف المتبرع الذي يبقى>

يأخذ نسخة احتياطية أولاً، ويطلب كتابة YES قبل الحذف.
"""
import sqlite3
import sys
from datetime import datetime

import db


# ينسخ القاعدة كاملة إلى ملف احتياطي قبل أي حذف.
def backup(con):
    path = db.DB_PATH.with_name("backup_%s.db" % datetime.now().strftime("%Y%m%d_%H%M%S"))
    target = sqlite3.connect(str(path))
    con.backup(target)
    target.close()
    return path


# يحذف كل شيء عدا المتبرع المطلوب (وتبرعاته وحسابه) وحسابات المدير والموظف والمستشفى.
def clean(con, donor_id):
    others = "SELECT donation_id FROM donations WHERE donor_id <> %d" % donor_id
    with db.transaction(con):
        for sql in (
            "DELETE FROM emergency_calls",
            "DELETE FROM request_units",
            "DELETE FROM blood_requests",
            "DELETE FROM screening_tests WHERE donation_id IN (%s)" % others,
            "DELETE FROM blood_units WHERE donation_id IN (%s)" % others,
            "DELETE FROM donations WHERE donor_id <> %d" % donor_id,
            "DELETE FROM donors WHERE donor_id <> %d" % donor_id,
            "DELETE FROM users WHERE role = 'donor' AND user_id NOT IN "
            "(SELECT user_id FROM donors WHERE user_id IS NOT NULL)",
            # كيس صُرف سابقاً لطلب محذوف لا يعود إلى المخزون
            "UPDATE blood_units SET status = 'discarded' WHERE status = 'issued'",
        ):
            con.execute(sql)
        refresh_triggers(con)


# يعيد إنشاء القواعد (Triggers) من ملف schema.sql حتى تأخذ آخر صياغة لرسائلها.
def refresh_triggers(con):
    source = sqlite3.connect(":memory:")
    source.executescript(db.SCHEMA.read_text(encoding="utf-8"))
    triggers = source.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'trigger'").fetchall()
    source.close()
    for name, sql in triggers:
        con.execute('DROP TRIGGER IF EXISTS "%s"' % name)
        con.execute(sql)


# يتأكد من المتبرع، يطلب التأكيد، ثم ينفذ التصفية.
def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 keep_only.py <phone>")
    con = db.connect()
    row = con.execute("SELECT donor_id, full_name FROM donors WHERE phone = ?",
                      (sys.argv[1],)).fetchone()
    if not row:
        raise SystemExit("No donor with this phone. Nothing was changed.")
    total = con.execute("SELECT COUNT(*) FROM donors").fetchone()[0]
    print("KEEP donor #%d: %s" % (row["donor_id"], row["full_name"]))
    print("DELETE %d other donors and all blood requests" % (total - 1))
    if input("Type YES to continue: ") != "YES":
        raise SystemExit("Cancelled. Nothing was changed.")
    print("backup:", backup(con))
    clean(con, row["donor_id"])
    for table in ("users", "donors", "donations", "blood_units", "blood_requests",
                  "emergency_calls"):
        print("%-16s %d" % (table, con.execute("SELECT COUNT(*) FROM %s" % table).fetchone()[0]))
    print(con.execute("PRAGMA integrity_check").fetchone()[0],
          len(con.execute("PRAGMA foreign_key_check").fetchall()))
    con.close()


if __name__ == "__main__":
    main()
