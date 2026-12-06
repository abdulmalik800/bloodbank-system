-- =====================================================================
-- قسم قاعدة البيانات: هنا كل الجداول والعلاقات والفهارس والقواعد والعروض.
-- =====================================================================
-- =====================================================================
--  نظام بنك الدم والتبرع الطارئ  |  Blood Bank & Emergency Donation
--  قاعدة البيانات: SQLite 3
-- =====================================================================
PRAGMA foreign_keys = ON;

-- ---------- جداول مرجعية ----------
-- جدول المحافظات.
CREATE TABLE cities (
    city_id     INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE
);

-- جدول فصائل الدم.
CREATE TABLE blood_types (
    blood_type_id INTEGER PRIMARY KEY,
    code          TEXT NOT NULL UNIQUE
                  CHECK (code IN ('O-','O+','A-','A+','B-','B+','AB-','AB+'))
);

-- توافق كريات الدم الحمراء: من يعطي لمن
-- جدول التوافق: أي فصيلة تعطي لأي فصيلة (علاقة متعدد لمتعدد).
CREATE TABLE blood_compatibility (
    donor_type_id     INTEGER NOT NULL REFERENCES blood_types(blood_type_id),
    recipient_type_id INTEGER NOT NULL REFERENCES blood_types(blood_type_id),
    PRIMARY KEY (donor_type_id, recipient_type_id)
) WITHOUT ROWID;

-- ---------- المؤسسات ----------
-- جدول مصارف الدم.
CREATE TABLE blood_banks (
    bank_id  INTEGER PRIMARY KEY,
    name     TEXT NOT NULL UNIQUE,
    city_id  INTEGER NOT NULL REFERENCES cities(city_id),
    phone    TEXT NOT NULL
);

-- جدول المستشفيات.
CREATE TABLE hospitals (
    hospital_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    city_id     INTEGER NOT NULL REFERENCES cities(city_id),
    phone       TEXT NOT NULL
);

-- ---------- المستخدمون ----------
-- جدول حسابات الدخول وأنواعها.
CREATE TABLE users (
    user_id       INTEGER PRIMARY KEY,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL CHECK (role IN ('admin','staff','hospital','donor')),
    bank_id       INTEGER REFERENCES blood_banks(bank_id),
    hospital_id   INTEGER REFERENCES hospitals(hospital_id),
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    CHECK (role <> 'staff'    OR bank_id     IS NOT NULL),
    CHECK (role <> 'hospital' OR hospital_id IS NOT NULL)
);

-- جدول جلسات الدخول.
CREATE TABLE sessions (
    token      TEXT PRIMARY KEY,
    user_id    INTEGER NOT NULL REFERENCES users(user_id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    expires_at TEXT NOT NULL
);

-- جدول المتبرعين.
CREATE TABLE donors (
    donor_id      INTEGER PRIMARY KEY,
    user_id       INTEGER UNIQUE REFERENCES users(user_id) ON DELETE SET NULL,
    full_name     TEXT NOT NULL CHECK (length(trim(full_name)) >= 3),
    phone         TEXT NOT NULL UNIQUE,
    gender        TEXT NOT NULL CHECK (gender IN ('M','F')),
    birth_date    TEXT NOT NULL CHECK (birth_date IS date(birth_date)),
    weight_kg     REAL NOT NULL CHECK (weight_kg BETWEEN 30 AND 250),
    blood_type_id INTEGER NOT NULL REFERENCES blood_types(blood_type_id),
    city_id       INTEGER NOT NULL REFERENCES cities(city_id),
    is_available  INTEGER NOT NULL DEFAULT 1 CHECK (is_available IN (0,1)),
    is_deferred   INTEGER NOT NULL DEFAULT 0 CHECK (is_deferred IN (0,1)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ---------- التبرع والمخزون ----------
-- جدول عمليات التبرع.
CREATE TABLE donations (
    donation_id INTEGER PRIMARY KEY,
    donor_id    INTEGER NOT NULL REFERENCES donors(donor_id),
    bank_id     INTEGER NOT NULL REFERENCES blood_banks(bank_id),
    donated_on  TEXT NOT NULL CHECK (donated_on IS date(donated_on)),
    volume_ml   INTEGER NOT NULL DEFAULT 450 CHECK (volume_ml BETWEEN 350 AND 500)
);

-- كيس دم واحد لكل عملية تبرع (ينشأ تلقائياً بواسطة trigger)
-- blood_type_id و bank_id نسختان مقصودتان (denormalization) لتسريع بحث المخزون
-- جدول أكياس الدم (المخزون).
CREATE TABLE blood_units (
    unit_id       INTEGER PRIMARY KEY,
    donation_id   INTEGER NOT NULL UNIQUE REFERENCES donations(donation_id),
    blood_type_id INTEGER NOT NULL REFERENCES blood_types(blood_type_id),
    bank_id       INTEGER NOT NULL REFERENCES blood_banks(bank_id),
    expires_on    TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'testing'
                  CHECK (status IN ('testing','available','issued','expired','discarded'))
);

-- جدول نتائج فحص الدم.
CREATE TABLE screening_tests (
    donation_id INTEGER PRIMARY KEY REFERENCES donations(donation_id),
    hiv         INTEGER NOT NULL CHECK (hiv      IN (0,1)),
    hbv         INTEGER NOT NULL CHECK (hbv      IN (0,1)),
    hcv         INTEGER NOT NULL CHECK (hcv      IN (0,1)),
    syphilis    INTEGER NOT NULL CHECK (syphilis IN (0,1)),
    tested_on   TEXT NOT NULL
);

-- ---------- طلبات الدم ----------
-- جدول طلبات المستشفيات.
CREATE TABLE blood_requests (
    request_id    INTEGER PRIMARY KEY,
    hospital_id   INTEGER NOT NULL REFERENCES hospitals(hospital_id),
    blood_type_id INTEGER NOT NULL REFERENCES blood_types(blood_type_id),
    units_needed  INTEGER NOT NULL CHECK (units_needed BETWEEN 1 AND 50),
    urgency       TEXT NOT NULL CHECK (urgency IN ('normal','urgent','critical')),
    status        TEXT NOT NULL DEFAULT 'pending'
                  CHECK (status IN ('pending','partial','fulfilled','cancelled')),
    notes         TEXT,
    requested_at  TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- الأكياس المصروفة لكل طلب (الكيس يصرف مرة واحدة فقط)
-- جدول الأكياس المصروفة لكل طلب.
CREATE TABLE request_units (
    unit_id      INTEGER PRIMARY KEY REFERENCES blood_units(unit_id),
    request_id   INTEGER NOT NULL REFERENCES blood_requests(request_id),
    allocated_at TEXT NOT NULL DEFAULT (datetime('now','localtime'))
);

-- ---------- التبليغ الطارئ ----------
-- جدول النداءات الطارئة وردود المتبرعين.
CREATE TABLE emergency_calls (
    request_id   INTEGER NOT NULL REFERENCES blood_requests(request_id),
    donor_id     INTEGER NOT NULL REFERENCES donors(donor_id),
    response     TEXT NOT NULL DEFAULT 'waiting'
                 CHECK (response IN ('waiting','accepted','declined')),
    notified_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    responded_at TEXT,
    PRIMARY KEY (request_id, donor_id)
) WITHOUT ROWID;

-- =====================================================================
--  الفهارس (لتبقى القاعدة سريعة مع الأعداد الكبيرة)
-- =====================================================================
-- فهرس يسرّع البحث الطارئ عن المتبرعين.
CREATE INDEX ix_donors_match     ON donors(blood_type_id, city_id, is_deferred, is_available);
-- فهرس البحث بالاسم والترتيب عليه.
CREATE INDEX ix_donors_name      ON donors(full_name);
-- فهرس تصفية المتبرعين حسب المحافظة.
CREATE INDEX ix_donors_city      ON donors(city_id);
-- فهرس تبرعات كل متبرع (يستخدم في قاعدة 90 يوماً).
CREATE INDEX ix_donations_donor  ON donations(donor_id, donated_on);
-- فهرس إحصائيات التبرع حسب التاريخ.
CREATE INDEX ix_donations_date   ON donations(donated_on);
-- فهرس البحث في المخزون حسب الحالة والفصيلة.
CREATE INDEX ix_units_stock      ON blood_units(status, blood_type_id, expires_on);
-- فهرس الأكياس القريبة من الانتهاء.
CREATE INDEX ix_units_expiry     ON blood_units(status, expires_on);
-- فهرس الطلبات حسب الحالة.
CREATE INDEX ix_requests_status  ON blood_requests(status, requested_at);
-- فهرس طلبات كل مستشفى.
CREATE INDEX ix_requests_hosp    ON blood_requests(hospital_id, requested_at);
-- فهرس الأكياس المصروفة لكل طلب.
CREATE INDEX ix_requnits_request ON request_units(request_id);
-- فهرس نداءات كل متبرع.
CREATE INDEX ix_calls_donor      ON emergency_calls(donor_id, response);
-- فهرس جلسات كل مستخدم.
CREATE INDEX ix_sessions_user    ON sessions(user_id);

-- =====================================================================
--  القواعد (Triggers): تمنع البيانات الخاطئة حتى لو أخطأ البرنامج
-- =====================================================================

-- 1) شروط أهلية التبرع
-- قاعدة: ترفض التبرع المخالف لشروط الأهلية.
CREATE TRIGGER trg_donation_rules
BEFORE INSERT ON donations
BEGIN
    SELECT RAISE(ABORT, 'المتبرع مستبعد صحياً')
    WHERE (SELECT is_deferred FROM donors WHERE donor_id = NEW.donor_id) = 1;

    SELECT RAISE(ABORT, 'عمر المتبرع يجب أن يكون بين 18 و 65 سنة')
    WHERE (SELECT NEW.donated_on < date(birth_date, '+18 years')
               OR NEW.donated_on >= date(birth_date, '+66 years')
           FROM donors WHERE donor_id = NEW.donor_id);

    SELECT RAISE(ABORT, 'وزن المتبرع أقل من 50 كغم')
    WHERE (SELECT weight_kg FROM donors WHERE donor_id = NEW.donor_id) < 50;

    SELECT RAISE(ABORT, 'يجب مرور 90 يوماً بين تبرعين')
    WHERE EXISTS (SELECT 1 FROM donations
                  WHERE donor_id = NEW.donor_id
                    AND donated_on > date(NEW.donated_on, '-90 days')
                    AND donated_on < date(NEW.donated_on, '+90 days'));

    SELECT RAISE(ABORT, 'تاريخ التبرع لا يمكن أن يكون في المستقبل')
    WHERE NEW.donated_on > date('now','localtime');
END;

-- 2) إنشاء كيس الدم تلقائياً (صلاحيته 42 يوماً)
-- قاعدة: تنشئ كيس الدم تلقائياً بعد التبرع.
CREATE TRIGGER trg_donation_creates_unit
AFTER INSERT ON donations
BEGIN
    INSERT INTO blood_units (donation_id, blood_type_id, bank_id, expires_on)
    SELECT NEW.donation_id, blood_type_id, NEW.bank_id, date(NEW.donated_on, '+42 days')
    FROM donors WHERE donor_id = NEW.donor_id;
END;

-- 3) نتيجة الفحص تحدد مصير الكيس والمتبرع
-- قاعدة: نتيجة الفحص تحدد مصير الكيس والمتبرع.
CREATE TRIGGER trg_screening_result
AFTER INSERT ON screening_tests
BEGIN
    UPDATE blood_units
    SET status = CASE
            WHEN NEW.hiv + NEW.hbv + NEW.hcv + NEW.syphilis > 0 THEN 'discarded'
            ELSE 'available' END
    WHERE donation_id = NEW.donation_id AND status = 'testing';

    UPDATE donors SET is_deferred = 1
    WHERE NEW.hiv + NEW.hbv + NEW.hcv + NEW.syphilis > 0
      AND donor_id = (SELECT donor_id FROM donations WHERE donation_id = NEW.donation_id);

    -- أكياس المتبرع الأخرى غير المصروفة تتلف أيضا
    UPDATE blood_units SET status = 'discarded'
    WHERE NEW.hiv + NEW.hbv + NEW.hcv + NEW.syphilis > 0
      AND status IN ('testing','available')
      AND donation_id IN (SELECT donation_id FROM donations WHERE donor_id =
            (SELECT donor_id FROM donations WHERE donation_id = NEW.donation_id));
END;

-- 4) لا تتغير فصيلة متبرع لديه تبرعات مسجلة
-- قاعدة: تمنع تغيير فصيلة متبرع تبرع سابقاً.
CREATE TRIGGER trg_lock_blood_type
BEFORE UPDATE OF blood_type_id ON donors
WHEN NEW.blood_type_id <> OLD.blood_type_id
BEGIN
    SELECT RAISE(ABORT, 'لا يمكن تغيير فصيلة متبرع لديه تبرعات')
    WHERE EXISTS (SELECT 1 FROM donations WHERE donor_id = OLD.donor_id);
END;

-- 5) قواعد صرف الدم
-- قاعدة: تمنع صرف كيس غير صالح أو غير متوافق.
CREATE TRIGGER trg_allocation_rules
BEFORE INSERT ON request_units
BEGIN
    SELECT RAISE(ABORT, 'الكيس غير متوفر')
    WHERE (SELECT status FROM blood_units WHERE unit_id = NEW.unit_id) IS NOT 'available';

    SELECT RAISE(ABORT, 'الكيس منتهي الصلاحية')
    WHERE (SELECT expires_on FROM blood_units WHERE unit_id = NEW.unit_id)
          < date(NEW.allocated_at);

    SELECT RAISE(ABORT, 'الطلب مغلق')
    WHERE (SELECT status FROM blood_requests WHERE request_id = NEW.request_id)
          IN ('fulfilled','cancelled');

    SELECT RAISE(ABORT, 'فصيلة الكيس غير متوافقة مع المريض')
    WHERE NOT EXISTS (
        SELECT 1 FROM blood_compatibility c
        JOIN blood_units u    ON u.blood_type_id = c.donor_type_id
        JOIN blood_requests r ON r.blood_type_id = c.recipient_type_id
        WHERE u.unit_id = NEW.unit_id AND r.request_id = NEW.request_id);
END;

-- 6) تحديث الكيس وحالة الطلب بعد الصرف
-- قاعدة: تحدث حالة الكيس والطلب بعد الصرف.
CREATE TRIGGER trg_allocation_apply
AFTER INSERT ON request_units
BEGIN
    UPDATE blood_units SET status = 'issued' WHERE unit_id = NEW.unit_id;

    UPDATE blood_requests
    SET status = CASE
        WHEN (SELECT COUNT(*) FROM request_units WHERE request_id = NEW.request_id)
             >= units_needed THEN 'fulfilled' ELSE 'partial' END
    WHERE request_id = NEW.request_id;
END;

-- =====================================================================
--  العروض (Views)
-- =====================================================================

-- المخزون الصالح حسب الفصيلة وبنك الدم
-- عرض: المخزون الصالح لكل مصرف وفصيلة.
CREATE VIEW v_inventory AS
SELECT b.bank_id, b.name AS bank_name, t.blood_type_id, t.code AS blood_type,
       COUNT(*) AS units, MIN(u.expires_on) AS nearest_expiry
FROM blood_units u
JOIN blood_banks b ON b.bank_id = u.bank_id
JOIN blood_types t ON t.blood_type_id = u.blood_type_id
WHERE u.status = 'available' AND u.expires_on >= date('now','localtime')
GROUP BY b.bank_id, t.blood_type_id;

-- المتبرعون المؤهلون للتبرع اليوم
-- عرض: المتبرعون المؤهلون اليوم.
CREATE VIEW v_eligible_donors AS
SELECT d.donor_id, d.full_name, d.phone, d.gender, d.blood_type_id, d.city_id,
       (SELECT MAX(donated_on) FROM donations x WHERE x.donor_id = d.donor_id) AS last_donation
FROM donors d
WHERE d.is_available = 1 AND d.is_deferred = 0 AND d.weight_kg >= 50
  AND date('now','localtime') >= date(d.birth_date, '+18 years')
  AND date('now','localtime') <  date(d.birth_date, '+66 years')
  AND NOT EXISTS (SELECT 1 FROM donations x
                  WHERE x.donor_id = d.donor_id
                    AND x.donated_on > date('now','localtime','-90 days'));

-- الطلبات المفتوحة مع المتبقي منها
-- عرض: الطلبات المفتوحة والمتبقي منها.
CREATE VIEW v_open_requests AS
SELECT r.request_id, r.hospital_id, h.name AS hospital_name, h.city_id, c.name AS city_name,
       r.blood_type_id, t.code AS blood_type, r.units_needed, r.urgency, r.status,
       r.requested_at,
       r.units_needed - (SELECT COUNT(*) FROM request_units a
                         WHERE a.request_id = r.request_id) AS units_left
FROM blood_requests r
JOIN hospitals h   ON h.hospital_id = r.hospital_id
JOIN cities c      ON c.city_id = h.city_id
JOIN blood_types t ON t.blood_type_id = r.blood_type_id
WHERE r.status IN ('pending','partial');
