-- =========================================================================
-- TECHZONE HRM - MIGRATION: DEPARTMENT <-> POSITION CATALOG
-- Migration ID: 20261130_department_positions
-- Mô tả:
--  Bảng department_positions ghi chức vụ nào thuộc phòng ban nào. Đề xuất thăng chức / điều chuyển
--  chỉ cho chọn chức vụ nằm trong phòng ban đích (chọn phòng ban trước, rồi chọn chức vụ).
--
--  Dữ liệu khởi tạo bám theo dữ liệu nhân sự hiện có:
--    BOD          : DIRECTOR, ADMIN_SYS
--    HR           : HR_DIR, HR_STAFF
--    SALES_HQ     : SALES_LEAD, SALES_STAFF
--    RETAIL_CHAIN : STORE_MGR, SALES_LEAD, SALES_STAFF, TECH_STAFF, CASHIER
--    ACC          : chưa có chức vụ nào (danh mục chức vụ chưa có vị trí kế toán), nên chưa điều chuyển
--                   ai vào được cho tới khi bổ sung chức vụ + dòng ánh xạ.
--  Thêm / bớt ánh xạ bằng INSERT / DELETE trên bảng này. Nhân viên đang giữ cặp (phòng ban, chức vụ) ngoài
--  danh mục vẫn được giữ nguyên; ràng buộc chỉ áp dụng khi đề xuất làm đổi phòng ban hoặc chức vụ.
-- =========================================================================

BEGIN;

CREATE TABLE IF NOT EXISTS public.department_positions (
    department_id INTEGER NOT NULL REFERENCES public.departments(department_id) ON DELETE CASCADE,
    position_id   INTEGER NOT NULL REFERENCES public.positions(position_id) ON DELETE CASCADE,
    PRIMARY KEY (department_id, position_id)
);

CREATE INDEX IF NOT EXISTS idx_department_positions_position ON public.department_positions (position_id);

COMMENT ON TABLE public.department_positions IS
    'Danh mục chức vụ được phép trong từng phòng ban; dùng để ràng buộc thăng chức / điều chuyển';

-- Đóng với API công khai của Supabase giống các bảng khác (backend dùng role postgres)
ALTER TABLE public.department_positions ENABLE ROW LEVEL SECURITY;

INSERT INTO public.department_positions (department_id, position_id)
SELECT d.department_id, p.position_id
FROM (VALUES
    ('BOD', 'DIRECTOR'),
    ('BOD', 'ADMIN_SYS'),
    ('HR', 'HR_DIR'),
    ('HR', 'HR_STAFF'),
    ('SALES_HQ', 'SALES_LEAD'),
    ('SALES_HQ', 'SALES_STAFF'),
    ('RETAIL_CHAIN', 'STORE_MGR'),
    ('RETAIL_CHAIN', 'SALES_LEAD'),
    ('RETAIL_CHAIN', 'SALES_STAFF'),
    ('RETAIL_CHAIN', 'TECH_STAFF'),
    ('RETAIL_CHAIN', 'CASHIER')
) AS m(department_code, position_code)
JOIN public.departments d ON d.department_code = m.department_code
JOIN public.positions p ON p.position_code = m.position_code
ON CONFLICT DO NOTHING;

COMMIT;
