# ======================================================================
# قسم قاعدة البيانات: فتح الاتصال بالقاعدة، والمعاملات، وتشفير كلمات المرور.
# ======================================================================
"""الاتصال بقاعدة البيانات والدوال المشتركة."""
import hashlib
import hmac
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

# مجلد المشروع، وكل المسارات تُحسب منه.
BASE = Path(__file__).resolve().parent
# ملف تركيب قاعدة البيانات (الجداول والقواعد).
SCHEMA = BASE / "database" / "schema.sql"
# ملف قاعدة البيانات نفسه: data/bloodbank.db
DB_PATH = Path(os.environ.get("BLOODBANK_DB", str(BASE / "data" / "bloodbank.db")))

# عدد دورات تشفير كلمة المرور؛ كلما زاد صار تخمينها أصعب.
_ITERATIONS = 200_000


# يفتح اتصالاً بقاعدة البيانات ويفعّل المفاتيح الأجنبية.
def connect(path=None):
    con = sqlite3.connect(str(path or DB_PATH), isolation_level=None, timeout=10)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


# ينشئ كل الجداول من ملف schema.sql
def create_schema(con):
    con.executescript(SCHEMA.read_text(encoding="utf-8"))


# معاملة: إما تنجح كل العمليات داخلها أو تلغى كلها.
@contextmanager
def transaction(con):
    """معاملة واحدة: إما تنجح كل العمليات أو لا ينفذ شيء."""
    con.execute("BEGIN IMMEDIATE")
    try:
        yield con
    except BaseException:
        con.execute("ROLLBACK")
        raise
    con.execute("COMMIT")


# يحوّل الأكياس التي انتهت صلاحيتها إلى حالة منتهي.
def expire_units(con):
    con.execute(
        "UPDATE blood_units SET status = 'expired' "
        "WHERE status = 'available' AND expires_on < date('now','localtime')"
    )


# يحوّل كلمة المرور إلى بصمة مشفرة قبل حفظها.
def hash_password(password):
    salt = os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, _ITERATIONS)
    return "%s$%s" % (salt.hex(), digest.hex())


# يقارن كلمة المرور المدخلة بالبصمة المحفوظة عند الدخول.
def check_password(password, stored):
    salt_hex, digest_hex = stored.split("$", 1)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode(), bytes.fromhex(salt_hex), _ITERATIONS
    )
    return hmac.compare_digest(digest.hex(), digest_hex)
