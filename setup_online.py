# ======================================================================
# إعداد الموقع على استضافة PythonAnywhere (يشغل هناك فقط).
# ======================================================================
"""إعداد الموقع على PythonAnywhere (يشغل هناك، وليس على جهازك).

    python3 setup_online.py

يقوم بثلاثة أشياء: تجهيز القاعدة، طلب كلمات مرور جديدة، وكتابة ملف WSGI.
"""
import getpass
import sys
from pathlib import Path

import app
import db
import seed
import set_password


# يجهز القاعدة على الاستضافة، يطلب كلمات المرور، ويكتب ملف الإعداد WSGI.
def main():
    user = getpass.getuser().lower()
    domain = sys.argv[1] if len(sys.argv) > 1 else "%s.pythonanywhere.com" % user
    wsgi_file = Path("/var/www") / (domain.replace(".", "_") + "_wsgi.py")
    if not wsgi_file.exists():
        raise SystemExit(
            "لم أجد %s\nأنشئ التطبيق أولا من صفحة Web (اختر Manual configuration) ثم أعد التشغيل."
            % wsgi_file)

    # لا نستبدل موقعا آخر يعمل على نفس العنوان بدون تأكيد صريح
    current = wsgi_file.read_text(encoding="utf-8", errors="replace")
    if "from wsgi import make_application" not in current:
        print("تحذير: يوجد إعداد سابق لموقع على العنوان %s" % domain)
        print("إذا كان لديك موقع يعمل هنا فسيتوقف. اضغط Enter للإلغاء.")
        if input("للاستبدال فقط إذا كان تطبيقا جديدا فارغا اكتب REPLACE: ") != "REPLACE":
            raise SystemExit("ألغي. لم يتغير شيء.")
        backup = db.BASE / ("wsgi_backup_%s.txt" % domain)
        backup.write_text(current, encoding="utf-8")
        print("حفظت نسخة من الإعداد السابق في %s" % backup)

    if not db.DB_PATH.exists():
        seed.seed(db.DB_PATH, 0)
    con = db.connect()
    # وضع WAL لا يعمل بأمان على أقراص الشبكة في الاستضافة
    con.execute("PRAGMA journal_mode = DELETE")
    weak = app.default_password_users(con)
    con.close()

    if weak:
        print("اختر كلمة مرور لكل حساب. الحروف لا تظهر أثناء الكتابة.")
    for username in weak:
        print("\n== الحساب: %s" % username)
        while True:
            sys.argv = ["set_password.py", username]
            try:
                set_password.main()
                break
            except SystemExit as err:
                print(err)

    wsgi_file.write_text(
        "import sys\n"
        "sys.path.insert(0, %r)\n"
        "from wsgi import make_application\n"
        "application = make_application(%r)\n" % (str(db.BASE), domain),
        encoding="utf-8")
    print("\nتم. ارجع إلى صفحة Web واضغط Reload، ثم افتح: https://%s" % domain)


if __name__ == "__main__":
    main()
