# ======================================================================
# أداة تغيير كلمة مرور أحد الحسابات من الطرفية.
# ======================================================================
"""تغيير كلمة مرور حساب.

    python3 set_password.py admin
"""
import getpass
import sys

import db


# يطلب كلمة مرور جديدة مرتين ويحفظها مشفرة وينهي جلسات الحساب.
def main():
    if len(sys.argv) != 2:
        raise SystemExit("الاستخدام: python3 set_password.py <اسم المستخدم>")
    con = db.connect()
    row = con.execute("SELECT user_id FROM users WHERE username = ?", (sys.argv[1],)).fetchone()
    if not row:
        raise SystemExit("المستخدم غير موجود")
    password = getpass.getpass("كلمة المرور الجديدة (8 أحرف أو أكثر): ")
    if len(password) < 8 or password == "demo1234":
        raise SystemExit("اختر كلمة أطول وغير الكلمة التجريبية")
    if password != getpass.getpass("أعد كتابتها: "):
        raise SystemExit("الكلمتان غير متطابقتين")
    con.execute("UPDATE users SET password_hash = ? WHERE user_id = ?",
                (db.hash_password(password), row["user_id"]))
    con.execute("DELETE FROM sessions WHERE user_id = ?", (row["user_id"],))
    con.close()
    print("تم تغيير كلمة المرور")


if __name__ == "__main__":
    main()
