-- استعلامات مهمة للعرض والمناقشة
--   sqlite3 data/bloodbank.db < database/queries.sql
.headers on
.mode box

-- 1) المخزون الصالح لكل فصيلة (GROUP BY + View)
SELECT blood_type, SUM(units) AS units
FROM v_inventory
GROUP BY blood_type_id
ORDER BY blood_type_id;

-- 2) بحث طارئ: متبرعون مؤهلون لمريض A- (رقم 3) في بغداد (JOIN)
SELECT g.full_name, g.phone, t.code AS blood_type, g.last_donation
FROM v_eligible_donors g
JOIN blood_compatibility k ON k.donor_type_id = g.blood_type_id
JOIN blood_types t         ON t.blood_type_id = g.blood_type_id
WHERE k.recipient_type_id = 3 AND g.city_id = 1
ORDER BY (g.blood_type_id <> 3), g.last_donation
LIMIT 10;

-- 3) أكثر 10 متبرعين تبرعا (COUNT + HAVING)
SELECT d.full_name, COUNT(*) AS donations, MAX(x.donated_on) AS last_donation
FROM donors d
JOIN donations x ON x.donor_id = d.donor_id
GROUP BY d.donor_id
HAVING COUNT(*) >= 3
ORDER BY donations DESC, last_donation DESC
LIMIT 10;

-- 4) نسبة تلبية الطلبات لكل مستشفى
SELECT h.name,
       COUNT(*)                                   AS requests,
       SUM(r.status = 'fulfilled')                AS fulfilled,
       ROUND(100.0 * SUM(r.status = 'fulfilled') / COUNT(*), 1) AS percent
FROM blood_requests r
JOIN hospitals h ON h.hospital_id = r.hospital_id
GROUP BY h.hospital_id
ORDER BY requests DESC
LIMIT 10;

-- 5) مصير أكياس الدم
SELECT status, COUNT(*) AS units,
       ROUND(100.0 * COUNT(*) / (SELECT COUNT(*) FROM blood_units), 1) AS percent
FROM blood_units
GROUP BY status
ORDER BY units DESC;

-- 6) محافظات لا يوجد فيها مخزون O- (استعلام فرعي)
SELECT c.name
FROM cities c
WHERE NOT EXISTS (
    SELECT 1 FROM v_inventory i
    JOIN blood_banks b ON b.bank_id = i.bank_id
    WHERE b.city_id = c.city_id AND i.blood_type = 'O-');

-- 7) ترتيب المصارف حسب التبرعات (Window Function)
SELECT RANK() OVER (ORDER BY COUNT(*) DESC) AS position, b.name, COUNT(*) AS donations
FROM donations x
JOIN blood_banks b ON b.bank_id = x.bank_id
GROUP BY b.bank_id
LIMIT 10;
