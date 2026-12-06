# ======================================================================
# الجسر بين الاستضافة وخادم المشروع حتى يعمل الموقع على الإنترنت.
# ======================================================================
"""تشغيل الموقع على استضافة تدعم WSGI مثل PythonAnywhere.

يعيد استخدام منطق app.Handler نفسه بدون تغيير.
"""
import io
import os


# ينشئ تطبيق الويب الذي تشغله الاستضافة.
def make_application(host):
    """host: عنوان الموقع مثل name.pythonanywhere.com"""
    # يجب ضبطها قبل استيراد app لأنه يقرأها عند الاستيراد
    os.environ["BLOODBANK_ALLOWED_HOSTS"] = host
    os.environ["BLOODBANK_HTTPS"] = "1"

    import app
    import db

    con = db.connect()
    weak = app.default_password_users(con)
    con.close()
    if weak:
        raise RuntimeError("غير كلمة المرور التجريبية أولا: python3 setup_online.py")

    # يحول طلب الاستضافة إلى الشكل الذي يفهمه خادم المشروع.
    class Bridge(app.Handler):
        """يمرر طلب WSGI إلى Handler ويجمع الرد."""

        # ينقل العنوان والترويسات والبيانات.
        def __init__(self, environ):  # لا نستدعي الأب: لا يوجد socket هنا
            path = environ.get("PATH_INFO", "/")
            query = environ.get("QUERY_STRING", "")
            self.path = path + ("?" + query if query else "")
            self.headers = {
                "Host": environ.get("HTTP_HOST", ""),
                "Cookie": environ.get("HTTP_COOKIE", ""),
                "Content-Length": environ.get("CONTENT_LENGTH") or "0",
            }
            if environ.get("HTTP_ORIGIN"):
                self.headers["Origin"] = environ["HTTP_ORIGIN"]
            self.rfile = environ["wsgi.input"]
            self.wfile = io.BytesIO()
            self.status, self.out_headers = 500, []

        # يحفظ رقم حالة الرد.
        def send_response(self, status, message=None):
            self.status = int(status)

        # يجمع ترويسات الرد.
        def send_header(self, name, value):
            self.out_headers.append((name, value))

        # لا شيء مطلوب هنا لأن الاستضافة ترسل الترويسات.
        def end_headers(self):
            pass

    # الدالة التي تستدعيها الاستضافة لكل طلب.
    def application(environ, start_response):
        request = Bridge(environ)
        method = environ.get("REQUEST_METHOD", "GET")
        if method in ("GET", "HEAD"):
            request.do_GET()
        elif method == "POST":
            request.do_POST()
        else:
            request.send_response(405)
        start_response("%d %s" % (request.status, request.responses.get(
            request.status, ("",))[0]), request.out_headers)
        return [b"" if method == "HEAD" else request.wfile.getvalue()]

    return application
