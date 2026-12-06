# ======================================================================
# قسم HTML: دوال تبني أجزاء الصفحات (القالب، الجداول، النماذج). التصميم نفسه في static/style.css
# ======================================================================
"""قوالب HTML. كل قيمة قادمة من القاعدة أو المستخدم تمر عبر e()."""
from html import escape

# أسماء أنواع المستخدمين بالعربية.
ROLE = {"admin": "مدير", "staff": "موظف مصرف", "hospital": "مستشفى", "donor": "متبرع"}
# أسماء درجات الأهمية بالعربية.
URGENCY = {"normal": "اعتيادي", "urgent": "مستعجل", "critical": "حرج جداً"}
# أسماء حالات الطلبات والأكياس بالعربية.
STATUS = {"pending": "بالانتظار", "partial": "مصروف جزئياً", "fulfilled": "مكتمل",
          "cancelled": "ملغى", "testing": "قيد الفحص", "available": "متوفر",
          "issued": "مصروف", "expired": "منتهي", "discarded": "متلف",
          "waiting": "بانتظار الرد", "accepted": "وافق", "declined": "اعتذر"}

# روابط القائمة العلوية حسب نوع المستخدم.
NAV = {
    "admin": [("/dashboard", "الرئيسية"), ("/donors", "المتبرعون"), ("/tests", "الفحوصات"),
              ("/inventory", "المخزون"), ("/requests", "الطلبات"), ("/emergency", "بحث طارئ"),
              ("/users", "المستخدمون"), ("/database", "قاعدة البيانات"), ("/code", "عرض الكود")],
    "staff": [("/dashboard", "الرئيسية"), ("/donors", "المتبرعون"), ("/tests", "الفحوصات"),
              ("/inventory", "المخزون"), ("/requests", "الطلبات"), ("/emergency", "بحث طارئ"),
              ("/database", "قاعدة البيانات")],
    "hospital": [("/dashboard", "الرئيسية"), ("/inventory", "المخزون"), ("/requests", "طلباتنا")],
    "donor": [("/me", "صفحتي")],
}


# يحمي النصوص قبل وضعها في HTML (يمنع حقن الأكواد).
def e(value):
    return escape("" if value is None else str(value), quote=True)


# شارة فصيلة الدم.
def blood(code):
    return '<span class="blood" dir="ltr">%s</span>' % e(code)


# شارة ملونة للحالة.
def badge(key, labels=STATUS):
    return '<span class="badge %s">%s</span>' % (e(key), e(labels.get(key, key)))


# يعرض الأرقام والإنكليزي من اليسار إلى اليمين.
def ltr(value):
    return '<span dir="ltr">%s</span>' % e(value)


# القالب العام لكل الصفحات: الرأس والقائمة والمحتوى والتذييل، ويربط ملف CSS.
def layout(title, body, user=None, flash=None, path="", csrf=""):
    if user:
        links = "".join(
            '<a href="%s"%s>%s</a>' % (href, ' class="on"' if path.startswith(href) else "", label)
            for href, label in NAV[user["role"]])
        account = (
            '<div class="account"><span>%s<small>%s</small></span>'
            '<form method="post" action="/logout">%s<button class="ghost">خروج</button></form></div>'
            % (e(user["full_name"]), ROLE[user["role"]], token(csrf)))
    else:
        links = '<a href="/">الرئيسية</a><a href="/register">سجّل كمتبرع</a>'
        account = '<div class="account"><a class="button" href="/login">تسجيل الدخول</a></div>'
    note = ""
    if flash:
        note = '<div class="flash %s" role="status">%s</div>' % (e(flash[0]), e(flash[1]))
    return """<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%s | بنك الدم</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=IBM+Plex+Sans+Arabic:wght@400;500;600;700&display=swap">
<link rel="stylesheet" href="/static/style.css">
</head>
<body>
<header><a class="brand" href="/"><i></i>بنك الدم والتبرع الطارئ</a><nav>%s</nav>%s</header>
<main>%s%s</main>
<footer>مشروع قاعدة بيانات — جميع البيانات المعروضة تجريبية ووهمية</footer>
</body>
</html>""" % (e(title), links, account, note, body)


# حقل مخفي يحمي النماذج من التزوير (CSRF).
def token(csrf):
    return '<input type="hidden" name="csrf" value="%s">' % e(csrf)


# عنوان الصفحة.
def title(text, sub="", action=""):
    return ('<div class="title"><div><h1>%s</h1>%s</div>%s</div>'
            % (e(text), "<p>%s</p>" % e(sub) if sub else "", action))


# بطاقة بيضاء تحتوي قسماً من الصفحة.
def card(content, heading="", cls=""):
    head = "<h2>%s</h2>" % e(heading) if heading else ""
    return '<section class="card %s">%s%s</section>' % (cls, head, content)


# مربعات الأرقام الإحصائية.
def stats(items):
    return '<div class="stats">%s</div>' % "".join(
        '<div class="stat"><strong>%s</strong><span>%s</span></div>'
        % (format(v, ",") if isinstance(v, int) else e(v), e(label))
        for label, v in items)


# جدول HTML.
def table(headers, rows, empty="لا توجد بيانات"):
    """rows: قائمة صفوف، كل خلية HTML جاهز (مهرب مسبقاً)."""
    if not rows:
        return '<p class="empty">%s</p>' % e(empty)
    head = "".join("<th>%s</th>" % e(h) for h in headers)
    body = "".join("<tr>%s</tr>" % "".join("<td>%s</td>" % c for c in r) for r in rows)
    return ('<div class="scroll"><table><thead><tr>%s</tr></thead><tbody>%s</tbody></table></div>'
            % (head, body))


# رسم بياني بأشرطة أفقية.
def bars(items):
    top = max([v for _, v in items] + [1])
    return '<div class="bars">%s</div>' % "".join(
        '<div class="bar"><span>%s</span><div><i style="width:%.1f%%"></i></div><b>%s</b></div>'
        % (label, value * 100 / top, format(value, ",")) for label, value in items)


# قائمة منسدلة.
def select(name, options, selected=None, blank=None, required=True):
    items = [] if blank is None else ['<option value="">%s</option>' % e(blank)]
    for value, label in options:
        mark = " selected" if str(value) == str(selected) else ""
        items.append('<option value="%s"%s>%s</option>' % (e(value), mark, e(label)))
    return '<select name="%s"%s>%s</select>' % (name, " required" if required else "",
                                               "".join(items))


# أسماء الأشهر العربية.
MONTHS = ["كانون الثاني", "شباط", "آذار", "نيسان", "أيار", "حزيران", "تموز", "آب",
          "أيلول", "تشرين الأول", "تشرين الثاني", "كانون الأول"]


# ثلاث قوائم لاختيار التاريخ: اليوم ثم الشهر ثم السنة.
def date_fields(label, name, values, years):
    """values: (يوم، شهر، سنة) المختارة، و years: السنوات المتاحة بالترتيب."""
    day, month, year = values
    parts = [
        ("اليوم", "day", [(d, d) for d in range(1, 32)], day),
        ("الشهر", "month", [(i, "%d - %s" % (i, m)) for i, m in enumerate(MONTHS, 1)], month),
        ("السنة", "year", [(y, y) for y in years], year),
    ]
    boxes = "".join(
        '<label><small>%s</small>%s</label>'
        % (text, select("%s_%s" % (name, key), options, chosen, text))
        for text, key, options, chosen in parts)
    return ('<fieldset class="date"><legend>%s</legend><div>%s</div></fieldset>'
            % (e(label), boxes))


# حقل مع عنوانه.
def field(label, control):
    return '<label><span>%s</span>%s</label>' % (e(label), control)


# خانة إدخال.
def inp(name, kind="text", value="", extra="required"):
    return '<input name="%s" type="%s" value="%s" %s>' % (name, kind, e(value), extra)
