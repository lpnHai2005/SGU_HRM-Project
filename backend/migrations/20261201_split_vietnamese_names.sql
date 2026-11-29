-- Quy ước tên nhân viên: last_name = Họ (một từ, vd "Nguyễn"); first_name = Tên đệm + Tên (vd "Văn An").
-- Trước đây last_name chứa cả họ lẫn tên đệm ("Nguyễn Văn"), first_name chỉ có tên ("An").
-- full_name là cột generated (last_name || ' ' || first_name) nên không đổi sau khi tách.
-- Idempotent: chỉ đụng các dòng có last_name còn chứa khoảng trắng, chạy lại không đổi gì.

BEGIN;

UPDATE employees
SET first_name = substring(btrim(last_name) from '^\S+\s+(.*)$') || ' ' || first_name,
    last_name  = split_part(btrim(last_name), ' ', 1)
WHERE btrim(last_name) LIKE '% %';

-- Kiểm tra: không còn họ nhiều từ
DO $$
DECLARE n integer;
BEGIN
    SELECT count(*) INTO n FROM employees WHERE btrim(last_name) LIKE '% %';
    IF n > 0 THEN
        RAISE EXCEPTION 'Còn % nhân viên có last_name nhiều từ sau khi tách', n;
    END IF;
END $$;

COMMIT;
