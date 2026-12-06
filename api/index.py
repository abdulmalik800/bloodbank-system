"""مدخل Vercel: يشغل الموقع عبر جسر WSGI ويبني قاعدة تجريبية مؤقتة في /tmp."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ.setdefault("BLOODBANK_DB", "/tmp/bloodbank.db")
# كلمة سر تجريبية معلنة للعرض فقط (القاعدة مؤقتة وتُعاد بناءها).
os.environ.setdefault("BLOODBANK_PASSWORD", "BloodBank-Demo-2026")
os.environ["BLOODBANK_ALLOWED_HOSTS"] = "localhost"
os.environ["BLOODBANK_HTTPS"] = "1"

import db  # noqa: E402
import seed  # noqa: E402

if not db.DB_PATH.exists():
    seed.seed(db.DB_PATH, int(os.environ.get("BLOODBANK_DEMO_DONORS", "200")))

import app as bloodbank  # noqa: E402
import wsgi  # noqa: E402

_inner = wsgi.make_application("localhost")


def app(environ, start_response):
    host = environ.get("HTTP_HOST", "").rsplit(":", 1)[0].lower()
    if host:
        bloodbank.ALLOWED_HOSTS.add(host)
    return _inner(environ, start_response)
