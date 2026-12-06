# ======================================================================
# يرسم مخطط العلاقات ERD تلقائياً من قاعدة البيانات.
# ======================================================================
"""رسم مخطط ERD من القاعدة نفسها (SVG).

    python3 erd.py   # يكتب docs/ERD.svg
"""
from html import escape

import db

# أعمدة المخطط من اليسار إلى اليمين
# توزيع الجداول على أعمدة الرسم.
COLUMNS = [
    ["blood_types", "blood_compatibility", "cities"],
    ["blood_banks", "hospitals", "users", "sessions"],
    ["donors", "blood_requests", "emergency_calls"],
    ["donations", "request_units"],
    ["blood_units", "screening_tests"],
]
# لون كل جدول في الرسم.
COLORS = {
    "cities": "#2563eb", "blood_types": "#c8102e", "blood_banks": "#0f766e",
    "hospitals": "#7c3aed", "users": "#b45309", "donors": "#db2777",
    "donations": "#15803d", "blood_units": "#475569", "blood_requests": "#0369a1",
}
BOX, GAP, ROW, HEAD, PAD = 220, 90, 19, 28, 50


# يقرأ الجداول والعلاقات من القاعدة ويرسمها بصيغة SVG.
def svg(con):
    boxes, parts = {}, []
    height = 0
    for i, column in enumerate(COLUMNS):
        y = PAD
        for table in column:
            cols = con.execute("PRAGMA table_info(%s)" % table).fetchall()
            fks = {r["from"]: (r["table"], r["to"])
                   for r in con.execute("PRAGMA foreign_key_list(%s)" % table)}
            x = PAD + i * (BOX + GAP)
            boxes[table] = (x, y, cols, fks)
            y += HEAD + ROW * len(cols) + 34
        height = max(height, y)
    width = PAD * 2 + len(COLUMNS) * BOX + (len(COLUMNS) - 1) * GAP

    # يحسب موقع الحقل داخل الرسم لتبدأ منه خطوط العلاقات.
    def row_y(table, name):
        _, y, cols, _ = boxes[table]
        index = [c["name"] for c in cols].index(name)
        return y + HEAD + ROW * index + ROW / 2

    # العلاقات أولا حتى تظهر خلف الجداول
    for table, (x, _y, _cols, fks) in boxes.items():
        for column, (parent, parent_column) in fks.items():
            px = boxes[parent][0]
            y1, y2 = row_y(table, column), row_y(parent, parent_column)
            if px < x:
                x1, x2, c1, c2 = x, px + BOX, x - 55, px + BOX + 55
            elif px > x:
                x1, x2, c1, c2 = x + BOX, px, x + BOX + 55, px - 55
            else:
                x1, x2, c1, c2 = x, px, x - 45, px - 45
            color = COLORS.get(parent, "#64748b")
            parts.append(
                '<g fill="none" stroke="%s" stroke-width="1.5" opacity=".7">'
                '<path d="M%s %s C%s %s %s %s %s %s"/>'
                '<circle cx="%s" cy="%s" r="3.5" fill="%s"/>'
                '<circle cx="%s" cy="%s" r="3.5" fill="#fff"/>'
                '<title>%s.%s → %s.%s</title></g>'
                % (color, x1, y1, c1, y1, c2, y2, x2, y2, x1, y1, color, x2, y2,
                   table, column, parent, parent_column))

    for table, (x, y, cols, fks) in boxes.items():
        h = HEAD + ROW * len(cols) + 4
        color = COLORS.get(table, "#64748b")
        parts.append('<rect x="%s" y="%s" width="%s" height="%s" rx="8" fill="#fff" '
                     'stroke="%s" stroke-width="1.5"/>' % (x, y, BOX, h, color))
        parts.append('<path d="M%s %s v-%s a8 8 0 0 1 8 -8 h%s a8 8 0 0 1 8 8 v%s z" fill="%s"/>'
                     % (x, y + HEAD, HEAD - 8, BOX - 16, HEAD - 8, color))
        parts.append('<text x="%s" y="%s" fill="#fff" font-weight="700" text-anchor="middle">%s'
                     '</text>' % (x + BOX / 2, y + 19, table))
        for n, c in enumerate(cols):
            ty = y + HEAD + ROW * n + 14
            mark = "PK" if c["pk"] else ""
            if c["name"] in fks:
                mark = (mark + " FK").strip()
            parts.append('<text x="%s" y="%s" fill="#0f172a">%s</text>'
                         % (x + 10, ty, escape(c["name"])))
            parts.append('<text x="%s" y="%s" fill="%s" font-size="10" text-anchor="end">%s'
                         '</text>' % (x + BOX - 9, ty, color,
                                      mark or escape(c["type"].lower())))

    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d" width="%d" height="%d" '
        'direction="ltr" font-family="Menlo, Consolas, monospace" font-size="12">'
        '<rect width="100%%" height="100%%" fill="#f8fafc"/>%s</svg>'
        % (width, height, width, height, "".join(parts)))


# يحفظ المخطط في docs/ERD.svg
def main():
    out = db.BASE / "docs" / "ERD.svg"
    out.parent.mkdir(exist_ok=True)
    con = db.connect()
    out.write_text(svg(con), encoding="utf-8")
    con.close()
    print(out)


if __name__ == "__main__":
    main()
