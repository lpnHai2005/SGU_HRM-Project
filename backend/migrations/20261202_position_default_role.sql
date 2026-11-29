-- Chức vụ có role mặc định (cấp khi thăng chức) và cờ ngừng sử dụng.
-- Trước đây chỉ chức vụ STORE_MGR đổi role (hard-code trong promotion_service); nay role nằm trong dữ liệu.
-- Idempotent: chạy lại không đổi gì.

BEGIN;

ALTER TABLE positions ADD COLUMN IF NOT EXISTS is_active boolean NOT NULL DEFAULT true;
ALTER TABLE positions ADD COLUMN IF NOT EXISTS default_role_id integer REFERENCES roles(role_id);

UPDATE positions p
SET default_role_id = r.role_id
FROM roles r
WHERE p.default_role_id IS NULL
  AND r.role_code = CASE p.position_code
        WHEN 'STORE_MGR' THEN 'STORE_MANAGER'
        WHEN 'HR_DIR'    THEN 'HR_MANAGER'
        WHEN 'DIRECTOR'  THEN 'DIRECTOR'
        WHEN 'ADMIN_SYS' THEN 'ADMIN'
        ELSE 'EMPLOYEE'
      END;

ALTER TABLE positions ALTER COLUMN default_role_id SET NOT NULL;

COMMIT;
