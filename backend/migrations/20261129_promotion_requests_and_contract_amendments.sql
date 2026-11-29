-- =========================================================================
-- TECHZONE HRM - MIGRATION: PROMOTION REQUESTS & CONTRACT AMENDMENTS
-- Migration ID: 20261129_promotion_requests_and_contract_amendments
-- Spec: docs/specs/TECHZONE_PROMOTION_WORKFLOW.md (giai đoạn P1)
-- Mô tả:
--  1. Bảng promotion_requests: đề xuất thăng chức / điều chuyển / giáng chức (chờ duyệt).
--  2. Bảng contract_amendments: phụ lục hợp đồng. Hợp đồng đã kích hoạt là BẤT BIẾN,
--     mọi thay đổi chức vụ / lương / địa điểm làm việc đi qua phụ lục.
--  3. position_histories: thêm phòng ban cũ/mới, liên kết đề xuất; số quyết định không trùng.
--  4. Trigger bất biến: hợp đồng đã kích hoạt không được sửa điều khoản; phụ lục đã kích hoạt/huỷ
--     không được sửa/xoá; hợp đồng bị chấm dứt/huỷ thì phụ lục nháp và đề xuất đang mở tự huỷ.
--  5. fn_contract_effective_terms: điều khoản hiệu lực = hợp đồng gốc phủ phụ lục ACTIVE.
--  6. fn_payroll_contract phủ điều khoản phụ lục (lương, lương đóng BH) lên hợp đồng.
--  7. fn_employee_position_at + sp_generate_monthly_payroll: phụ cấp / hệ số chức danh lấy theo
--     chức vụ TẠI KỲ LƯƠNG (dựa trên position_histories) thay vì chức vụ hiện tại, nên tính lại
--     tháng cũ vẫn ra đúng. Không dùng contracts.position_id vì dữ liệu cũ không đồng bộ với hồ sơ.
--
-- Cách sửa dữ liệu khẩn cấp (chỉ DBA): trong cùng transaction chạy
--   SET LOCAL app.allow_contract_term_edit = 'on';
-- để vượt qua trigger bất biến. Mọi lần dùng cần ghi chú lý do.
--
-- Lưu ý: chạy lại các migration cũ có UPDATE điều khoản hợp đồng đã kích hoạt
-- (vd. 20261021_sync_contract_insurance_salary) sẽ bị trigger chặn; cần bật cờ trên.
-- =========================================================================

BEGIN;

-- -------------------------------------------------------------------------
-- 1. promotion_requests
-- -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.promotion_requests (
    request_id           SERIAL PRIMARY KEY,
    employee_id          INTEGER NOT NULL REFERENCES public.employees(employee_id),
    contract_id          INTEGER NOT NULL REFERENCES public.contracts(contract_id),
    request_type         VARCHAR(20) NOT NULL
                         CHECK (request_type IN ('TRANSFER', 'PROMOTION', 'DEMOTION')),
    old_position_id      INTEGER REFERENCES public.positions(position_id),
    new_position_id      INTEGER NOT NULL REFERENCES public.positions(position_id),
    old_department_id    INTEGER REFERENCES public.departments(department_id),
    new_department_id    INTEGER REFERENCES public.departments(department_id),
    old_store_id         INTEGER REFERENCES public.stores(store_id),
    new_store_id         INTEGER REFERENCES public.stores(store_id),
    old_basic_salary     NUMERIC(15,2),
    new_basic_salary     NUMERIC(15,2) NOT NULL CHECK (new_basic_salary >= 0),
    new_insurance_salary NUMERIC(15,2) CHECK (new_insurance_salary >= 0),
    effective_date       DATE NOT NULL CHECK (EXTRACT(DAY FROM effective_date) = 1),
    decision_number      VARCHAR(50) NOT NULL,
    reason               VARCHAR(255) NOT NULL,
    attachment_url       VARCHAR(500),
    status               VARCHAR(20) NOT NULL DEFAULT 'PENDING'
                         CHECK (status IN ('PENDING', 'APPROVED', 'REJECTED', 'CANCELLED', 'SIGNED', 'APPLIED')),
    requested_by         INTEGER NOT NULL REFERENCES public.users(user_id),
    requested_at         TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_by          INTEGER REFERENCES public.users(user_id),
    reviewed_at          TIMESTAMPTZ,
    rejection_reason     TEXT,
    cancel_reason        TEXT,
    applied_at           TIMESTAMPTZ,
    CONSTRAINT chk_promotion_demotion_needs_attachment
        CHECK (request_type <> 'DEMOTION' OR attachment_url IS NOT NULL),
    CONSTRAINT chk_promotion_rejection_needs_reason
        CHECK (status <> 'REJECTED' OR rejection_reason IS NOT NULL)
);

-- Mỗi nhân viên chỉ có 1 đề xuất đang mở
CREATE UNIQUE INDEX IF NOT EXISTS uq_promotion_requests_open
    ON public.promotion_requests (employee_id)
    WHERE status IN ('PENDING', 'APPROVED', 'SIGNED');

-- Số quyết định không trùng (không phân biệt hoa/thường); đề xuất bị từ chối/huỷ được dùng lại số
CREATE UNIQUE INDEX IF NOT EXISTS uq_promotion_requests_decision
    ON public.promotion_requests (lower(decision_number))
    WHERE status NOT IN ('REJECTED', 'CANCELLED');

CREATE INDEX IF NOT EXISTS idx_promotion_requests_status ON public.promotion_requests (status);
CREATE INDEX IF NOT EXISTS idx_promotion_requests_contract ON public.promotion_requests (contract_id);

COMMENT ON TABLE public.promotion_requests IS
    'Đề xuất thăng chức / điều chuyển / giáng chức. PENDING -> APPROVED -> SIGNED -> APPLIED (hoặc REJECTED / CANCELLED)';

-- -------------------------------------------------------------------------
-- 2. contract_amendments (phụ lục hợp đồng)
-- -------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS public.contract_amendments (
    amendment_id         SERIAL PRIMARY KEY,
    amendment_number     VARCHAR(20) NOT NULL UNIQUE
                         CHECK (amendment_number ~ '^PL-[0-9]{4}-[0-9]{4}$'),
    contract_id          INTEGER NOT NULL REFERENCES public.contracts(contract_id),
    promotion_request_id INTEGER REFERENCES public.promotion_requests(request_id),
    -- Chỉ ghi các điều khoản THAY ĐỔI; NULL nghĩa là giữ nguyên theo hợp đồng / phụ lục trước
    position_id          INTEGER REFERENCES public.positions(position_id),
    department_id        INTEGER REFERENCES public.departments(department_id),
    store_id             INTEGER REFERENCES public.stores(store_id),
    basic_salary         NUMERIC(15,2) CHECK (basic_salary >= 0),
    insurance_salary     NUMERIC(15,2) CHECK (insurance_salary >= 0),
    effective_date       DATE NOT NULL CHECK (EXTRACT(DAY FROM effective_date) = 1),
    status               VARCHAR(20) NOT NULL DEFAULT 'DRAFT'
                         CHECK (status IN ('DRAFT', 'ACTIVE', 'CANCELLED')),
    file_url             VARCHAR(500),
    signed_date          DATE,
    created_by           INTEGER REFERENCES public.users(user_id),
    created_at           TIMESTAMPTZ NOT NULL DEFAULT now(),
    activated_by         INTEGER REFERENCES public.users(user_id),
    activated_at         TIMESTAMPTZ,
    CONSTRAINT chk_amendment_has_change
        CHECK (position_id IS NOT NULL OR department_id IS NOT NULL OR store_id IS NOT NULL
               OR basic_salary IS NOT NULL OR insurance_salary IS NOT NULL),
    CONSTRAINT chk_amendment_active_needs_signed_file
        CHECK (status <> 'ACTIVE' OR file_url IS NOT NULL)
);

-- Một hợp đồng không có 2 phụ lục (nháp hoặc hiệu lực) cùng ngày hiệu lực
CREATE UNIQUE INDEX IF NOT EXISTS uq_contract_amendments_effective
    ON public.contract_amendments (contract_id, effective_date)
    WHERE status IN ('DRAFT', 'ACTIVE');

CREATE INDEX IF NOT EXISTS idx_contract_amendments_contract
    ON public.contract_amendments (contract_id, effective_date)
    WHERE status = 'ACTIVE';

COMMENT ON TABLE public.contract_amendments IS
    'Phụ lục hợp đồng lao động. DRAFT -> ACTIVE (cần file đã ký) hoặc CANCELLED; ACTIVE/CANCELLED bất biến';

-- -------------------------------------------------------------------------
-- 3. position_histories: phòng ban cũ/mới, liên kết đề xuất, số quyết định không trùng
-- -------------------------------------------------------------------------
ALTER TABLE public.position_histories
    ADD COLUMN IF NOT EXISTS old_department_id INTEGER REFERENCES public.departments(department_id),
    ADD COLUMN IF NOT EXISTS new_department_id INTEGER REFERENCES public.departments(department_id),
    ADD COLUMN IF NOT EXISTS promotion_request_id INTEGER REFERENCES public.promotion_requests(request_id);

CREATE UNIQUE INDEX IF NOT EXISTS uq_position_histories_decision
    ON public.position_histories (lower(decision_number))
    WHERE decision_number IS NOT NULL;

-- Bảng mới đóng với API công khai của Supabase giống các bảng hiện có (backend dùng role postgres)
ALTER TABLE public.promotion_requests ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.contract_amendments ENABLE ROW LEVEL SECURITY;

-- -------------------------------------------------------------------------
-- 4. Trigger bất biến
-- -------------------------------------------------------------------------

-- 4.1 Hợp đồng đã kích hoạt (ACTIVE / EXPIRED / TERMINATED / CANCELLED) không được sửa điều khoản.
--     Vẫn cho đổi trạng thái, thông tin chấm dứt, file đính kèm, ghi chú.
CREATE OR REPLACE FUNCTION public.trg_contracts_protect_terms()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
BEGIN
    IF COALESCE(OLD.status, 'DRAFT') <> 'DRAFT'
       AND COALESCE(current_setting('app.allow_contract_term_edit', true), '') <> 'on'
       AND (NEW.employee_id, NEW.contract_type, NEW.start_date, NEW.end_date,
            NEW.basic_salary, NEW.insurance_salary, NEW.salary_percentage,
            NEW.working_hours_per_week, NEW.position_id, NEW.department_id)
           IS DISTINCT FROM
           (OLD.employee_id, OLD.contract_type, OLD.start_date, OLD.end_date,
            OLD.basic_salary, OLD.insurance_salary, OLD.salary_percentage,
            OLD.working_hours_per_week, OLD.position_id, OLD.department_id)
    THEN
        RAISE EXCEPTION 'Hợp đồng % đã kích hoạt nên không được sửa điều khoản. Hãy lập phụ lục hợp đồng.',
            OLD.contract_number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_contracts_protect_terms ON public.contracts;
CREATE TRIGGER trg_contracts_protect_terms
    BEFORE UPDATE ON public.contracts
    FOR EACH ROW EXECUTE FUNCTION public.trg_contracts_protect_terms();

-- 4.2 Phụ lục: chỉ lập cho hợp đồng ACTIVE, trong thời hạn hợp đồng; DRAFT mới sửa được;
--     ACTIVE / CANCELLED bất biến; chỉ xoá được bản DRAFT.
CREATE OR REPLACE FUNCTION public.trg_contract_amendments_guard()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
DECLARE
    v_contract RECORD;
    v_bypass BOOLEAN := COALESCE(current_setting('app.allow_contract_term_edit', true), '') = 'on';
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.status <> 'DRAFT' AND NOT v_bypass THEN
            RAISE EXCEPTION 'Phụ lục % đã % nên không được xoá', OLD.amendment_number, OLD.status
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN OLD;
    END IF;

    IF TG_OP = 'UPDATE' THEN
        IF v_bypass THEN
            RETURN NEW;
        END IF;
        IF OLD.status <> 'DRAFT' THEN
            RAISE EXCEPTION 'Phụ lục % ở trạng thái % nên không được sửa. Hãy lập phụ lục mới.',
                OLD.amendment_number, OLD.status
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.contract_id <> OLD.contract_id THEN
            RAISE EXCEPTION 'Không được đổi hợp đồng của phụ lục %', OLD.amendment_number
                USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.status <> 'ACTIVE' THEN
            RETURN NEW;
        END IF;
    ELSIF NEW.status <> 'DRAFT' THEN
        RAISE EXCEPTION 'Phụ lục phải được tạo ở trạng thái DRAFT'
            USING ERRCODE = 'check_violation';
    END IF;

    -- INSERT, hoặc UPDATE DRAFT -> ACTIVE: hợp đồng phải đang hiệu lực
    SELECT status, start_date, end_date, contract_number
      INTO v_contract
      FROM public.contracts WHERE contract_id = NEW.contract_id;
    IF NOT FOUND OR v_contract.status IS DISTINCT FROM 'ACTIVE' THEN
        RAISE EXCEPTION 'Chỉ lập / kích hoạt phụ lục cho hợp đồng đang hiệu lực (ACTIVE)'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.effective_date < v_contract.start_date
       OR (v_contract.end_date IS NOT NULL AND NEW.effective_date > v_contract.end_date) THEN
        RAISE EXCEPTION 'Ngày hiệu lực % của phụ lục nằm ngoài thời hạn hợp đồng %',
            NEW.effective_date, v_contract.contract_number
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_contract_amendments_guard ON public.contract_amendments;
CREATE TRIGGER trg_contract_amendments_guard
    BEFORE INSERT OR UPDATE OR DELETE ON public.contract_amendments
    FOR EACH ROW EXECUTE FUNCTION public.trg_contract_amendments_guard();

-- 4.3 Hợp đồng bị chấm dứt / huỷ: phụ lục nháp và đề xuất đang mở tự huỷ.
--     (EXPIRED không xử lý ở đây vì hợp đồng có thể đã được gia hạn; ứng dụng xử lý khi gia hạn.)
CREATE OR REPLACE FUNCTION public.trg_contracts_close_amendments()
RETURNS trigger
LANGUAGE plpgsql
AS $fn$
BEGIN
    UPDATE public.contract_amendments
       SET status = 'CANCELLED'
     WHERE contract_id = NEW.contract_id AND status = 'DRAFT';

    UPDATE public.promotion_requests
       SET status = 'CANCELLED',
           cancel_reason = 'Hợp đồng ' || NEW.contract_number || ' đã ' ||
                           CASE NEW.status WHEN 'TERMINATED' THEN 'chấm dứt' ELSE 'huỷ' END
     WHERE contract_id = NEW.contract_id AND status IN ('PENDING', 'APPROVED', 'SIGNED');
    RETURN NEW;
END;
$fn$;

DROP TRIGGER IF EXISTS trg_contracts_close_amendments ON public.contracts;
CREATE TRIGGER trg_contracts_close_amendments
    AFTER UPDATE OF status ON public.contracts
    FOR EACH ROW
    WHEN (NEW.status IN ('TERMINATED', 'CANCELLED') AND OLD.status IS DISTINCT FROM NEW.status)
    EXECUTE FUNCTION public.trg_contracts_close_amendments();

-- -------------------------------------------------------------------------
-- 5. Điều khoản hiệu lực = hợp đồng gốc phủ phụ lục ACTIVE (theo từng trường, phụ lục mới nhất thắng)
-- -------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fn_contract_effective_terms(p_contract_id integer, p_on date)
RETURNS TABLE (
    position_id      integer,
    department_id    integer,
    store_id         integer,
    basic_salary     numeric,
    insurance_salary numeric
)
LANGUAGE sql STABLE
AS $fn$
    SELECT
        COALESCE((SELECT a.position_id FROM public.contract_amendments a
                   WHERE a.contract_id = c.contract_id AND a.status = 'ACTIVE'
                     AND a.effective_date <= p_on AND a.position_id IS NOT NULL
                   ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1), c.position_id),
        COALESCE((SELECT a.department_id FROM public.contract_amendments a
                   WHERE a.contract_id = c.contract_id AND a.status = 'ACTIVE'
                     AND a.effective_date <= p_on AND a.department_id IS NOT NULL
                   ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1), c.department_id),
        (SELECT a.store_id FROM public.contract_amendments a
          WHERE a.contract_id = c.contract_id AND a.status = 'ACTIVE'
            AND a.effective_date <= p_on AND a.store_id IS NOT NULL
          ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1),
        COALESCE((SELECT a.basic_salary FROM public.contract_amendments a
                   WHERE a.contract_id = c.contract_id AND a.status = 'ACTIVE'
                     AND a.effective_date <= p_on AND a.basic_salary IS NOT NULL
                   ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1), c.basic_salary),
        COALESCE((SELECT a.insurance_salary FROM public.contract_amendments a
                   WHERE a.contract_id = c.contract_id AND a.status = 'ACTIVE'
                     AND a.effective_date <= p_on AND a.insurance_salary IS NOT NULL
                   ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1), c.insurance_salary)
    FROM public.contracts c
    WHERE c.contract_id = p_contract_id;
$fn$;

-- -------------------------------------------------------------------------
-- 6. fn_payroll_contract: giữ nguyên cách chọn hợp đồng, phủ điều khoản phụ lục có hiệu lực
--    tính đến cuối kỳ lương (phụ lục luôn hiệu lực từ ngày 1 nên cả kỳ dùng một bộ điều khoản).
-- -------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fn_payroll_contract(p_employee_id integer, p_start date, p_end date)
RETURNS SETOF public.contracts
LANGUAGE sql STABLE
AS $fn$
    SELECT r.*
    FROM public.contracts c
    CROSS JOIN LATERAL public.fn_contract_effective_terms(c.contract_id, p_end) t
    CROSS JOIN LATERAL jsonb_populate_record(
        NULL::public.contracts,
        to_jsonb(c) || jsonb_build_object(
            'position_id', t.position_id,
            'department_id', t.department_id,
            'basic_salary', t.basic_salary,
            'insurance_salary', t.insurance_salary
        )
    ) r
    WHERE c.employee_id = p_employee_id
      AND c.status IN ('ACTIVE', 'EXPIRED', 'TERMINATED')
      AND c.start_date <= p_end
      AND COALESCE(c.termination_date, c.end_date, p_end) >= p_start
    ORDER BY c.start_date DESC
    LIMIT 1;
$fn$;

-- -------------------------------------------------------------------------
-- 7. Chức vụ của nhân viên tại một ngày: nếu sau ngày đó còn lần đổi chức vụ thì lấy chức vụ cũ
--    của lần đổi sớm nhất sau ngày đó, ngược lại là chức vụ hiện tại.
-- -------------------------------------------------------------------------
CREATE OR REPLACE FUNCTION public.fn_employee_position_at(p_employee_id integer, p_on date)
RETURNS integer
LANGUAGE sql STABLE
AS $fn$
    SELECT COALESCE(
        (SELECT h.old_position_id
           FROM public.position_histories h
          WHERE h.employee_id = p_employee_id AND h.effective_date > p_on
          ORDER BY h.effective_date ASC, h.history_id ASC
          LIMIT 1),
        (SELECT e.position_id FROM public.employees e WHERE e.employee_id = p_employee_id)
    );
$fn$;

-- -------------------------------------------------------------------------
-- 8. sp_generate_monthly_payroll: chức danh (phụ cấp, hệ số, DIRECTOR) theo chức vụ tại cuối kỳ lương.
--    Thân thủ tục giữ nguyên bản 20261123; chỉ đổi 3 dòng JOIN positions.
-- -------------------------------------------------------------------------
CREATE OR REPLACE PROCEDURE public.sp_generate_monthly_payroll(IN p_period character varying, IN p_hr_user_id integer, IN p_employee_id integer DEFAULT NULL::integer)
 LANGUAGE plpgsql
AS $procedure$
DECLARE
    v_standard_days NUMERIC(5, 2);
    v_ot_rate_normal NUMERIC(5, 2);
    v_ot_rate_weekend NUMERIC(5, 2);
    v_ot_rate_holiday NUMERIC(5, 2);
    v_late_tolerance NUMERIC(5, 2);
    v_late_penalty NUMERIC(15, 2);
    v_meal_allowance NUMERIC(15, 2);
    v_seniority_1y NUMERIC(15, 2);
    v_seniority_3y NUMERIC(15, 2);
    v_seniority_5y NUMERIC(15, 2);
    v_bhxh_rate NUMERIC(15, 4);
    v_bhyt_rate NUMERIC(15, 4);
    v_bhtn_rate NUMERIC(15, 4);
    v_total_ins_rate NUMERIC(15, 4);
    v_period_date DATE;
    v_period_end DATE;
BEGIN
    v_period_date := TO_DATE(p_period || '-01', 'YYYY-MM-DD');
    v_period_end := (v_period_date + INTERVAL '1 month - 1 day')::DATE;

    -- 1. ĐỌC THAM SỐ ĐỘNG TỪ BẢNG payroll_policy_settings
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'OVERTIME_RATE_NORMAL' AND is_active = TRUE), 1.50) INTO v_ot_rate_normal;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'OVERTIME_RATE_WEEKEND' AND is_active = TRUE), 2.00) INTO v_ot_rate_weekend;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'OVERTIME_RATE_HOLIDAY' AND is_active = TRUE), 3.00) INTO v_ot_rate_holiday;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'LATE_TOLERANCE_MINUTES' AND is_active = TRUE), 15.0) INTO v_late_tolerance;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'LATE_PENALTY_AMOUNT' AND is_active = TRUE), 50000.0) INTO v_late_penalty;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MEAL_TRANSPORT_ALLOWANCE' AND is_active = TRUE), 1000000.0) INTO v_meal_allowance;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'SENIORITY_ALLOWANCE_1Y' AND is_active = TRUE), 500000.0) INTO v_seniority_1y;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'SENIORITY_ALLOWANCE_3Y' AND is_active = TRUE), 1000000.0) INTO v_seniority_3y;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'SENIORITY_ALLOWANCE_5Y' AND is_active = TRUE), 1500000.0) INTO v_seniority_5y;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'BHXH_EMPLOYEE_RATE' AND is_active = TRUE), 0.0800) INTO v_bhxh_rate;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'BHYT_EMPLOYEE_RATE' AND is_active = TRUE), 0.0150) INTO v_bhyt_rate;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'BHTN_EMPLOYEE_RATE' AND is_active = TRUE), 0.0100) INTO v_bhtn_rate;
    v_total_ins_rate := v_bhxh_rate + v_bhyt_rate + v_bhtn_rate;

    -- 2. XÁC ĐỊNH NGÀY CÔNG CHUẨN CỦA KỲ LƯƠNG
    v_standard_days := public.fn_payroll_standard_days(p_period);

    -- 3. DỌN DẸP DỮ LIỆU DRAFT CŨ
    DELETE FROM payroll_details
    WHERE payroll_id IN (
        SELECT payroll_id FROM payrolls
        WHERE salary_period = p_period
          AND (p_employee_id IS NULL OR employee_id = p_employee_id)
          AND payment_status IN ('DRAFT', 'NEEDS_RECALCULATION')
    );

    DELETE FROM payrolls
    WHERE salary_period = p_period
      AND (p_employee_id IS NULL OR employee_id = p_employee_id)
      AND payment_status IN ('DRAFT', 'NEEDS_RECALCULATION');

    -- 4. KHỞI TẠO BẢN GHI KHUNG TRONG payrolls (CÓ NGOẠI LỆ GIÁM ĐỐC & NGÀY LỄ HƯỞNG LƯƠNG)
    INSERT INTO payrolls (
        employee_id, store_id, salary_period, standard_working_days, daily_standard_hours,
        actual_working_days, actual_work_hours, paid_leave_days, holiday_paid_days, unpaid_leave_days, absent_days, unworked_hours,
        contract_salary, total_earnings, total_allowances, total_bonuses,
        total_insurance, total_deductions, gross_income, net_salary,
        payment_status, created_by
    )
    SELECT
        s.employee_id, s.store_id, p_period, v_standard_days, s.emp_daily_hours,
        s.actual_working_days, s.work_hours, s.paid, s.holiday_paid, s.unpaid,
        -- TÁCH BẠCH NGÀY VẮNG KHÔNG PHÉP: GREATEST(0, missing_working_days - unpaid)
        GREATEST(0.0, s.missing_working_days - s.unpaid) AS absent_days,
        -- GIỜ THIẾU (tính theo giờ, đã áp quyết định HR trong attendance_context.hr_review):
        -- giờ chuẩn - giờ phép có lương - giờ nghỉ Lễ có lương - giờ được tính.
        -- Nhân viên nhập Excel giữ quy tắc cũ.
        ROUND(CASE
            WHEN s.director_default THEN 0.0
            WHEN s.has_override THEN s.missing_working_days * s.emp_daily_hours + s.late_early_minutes / 60.0
            ELSE GREATEST(0.0, (v_standard_days - s.paid - s.holiday_paid) * s.emp_daily_hours - s.work_hours)
        END, 2),
        s.contract_salary, 0, 0, 0, 0, 0, 0, 0, 'DRAFT', p_hr_user_id
    FROM (
        SELECT
            e.employee_id, e.store_id,
            COALESCE(ov.unpaid_leave_days,
                     GREATEST(COALESCE(att.unpaid_leave_days, 0), COALESCE(lr.unpaid_days, 0))) AS unpaid,
            COALESCE(ov.paid_leave_days,
                     GREATEST(COALESCE(att.paid_leave_days, 0), COALESCE(lr.paid_days, 0)))     AS paid,
            -- NGÀY LỄ HƯỞNG NGUYÊN LƯƠNG (giữ 0 cho nhánh Excel override có ghi đè công)
            CASE
                WHEN ov.unpaid_leave_days IS NOT NULL THEN 0.00
                ELSE public.fn_employee_holiday_paid_days(e.employee_id, p_period)
            END AS holiday_paid,
            -- CÔNG THỰC TẾ:
            -- 1. Nếu là GIÁM ĐỐC (pos.position_code = 'DIRECTOR'): Không chấm công, mặc định đủ công thường = std - holiday_paid
            -- 2. Với nhân viên nhập Excel, giữ nguyên quy tắc cũ.
            -- 3. Với nhân viên chấm công, lấy worked_days (đã loại ngày Lễ để không tính trùng).
            CASE
                WHEN pos.position_code = 'DIRECTOR' AND ov.employee_id IS NULL AND ov.unpaid_leave_days IS NULL AND ov.paid_leave_days IS NULL THEN
                    GREATEST(0.0, v_standard_days - public.fn_employee_holiday_paid_days(e.employee_id, p_period))
                WHEN ov.employee_id IS NOT NULL OR ov.unpaid_leave_days IS NOT NULL OR ov.paid_leave_days IS NOT NULL THEN
                    GREATEST(0.0, v_standard_days - (COALESCE(ov.unpaid_leave_days, 0.0) + COALESCE(ov.paid_leave_days, 0.0)))
                ELSE
                    COALESCE(wk.worked_days, 0.0)
            END AS actual_working_days,
            -- NGÀY THIẾU CÔNG:
            -- Nếu là GIÁM ĐỐC và không có Excel override: missing_working_days = 0.0
            CASE
                WHEN pos.position_code = 'DIRECTOR' AND ov.employee_id IS NULL AND ov.unpaid_leave_days IS NULL AND ov.paid_leave_days IS NULL THEN
                    0.0
                ELSE
                    COALESCE(
                        ov.unpaid_leave_days,
                        GREATEST(0.0, v_standard_days - (
                            COALESCE(wk.worked_days, 0.0)
                            + COALESCE(ov.paid_leave_days, GREATEST(COALESCE(att.paid_leave_days, 0), COALESCE(lr.paid_days, 0)))
                            + CASE
                                WHEN ov.unpaid_leave_days IS NOT NULL THEN 0.00
                                ELSE public.fn_employee_holiday_paid_days(e.employee_id, p_period)
                              END
                        ))
                    )
            END AS missing_working_days,
            public.fn_employee_daily_standard_hours(e.employee_id, p_period) AS emp_daily_hours,
            COALESCE(wk.work_hours, 0.0) AS work_hours,
            (pos.position_code = 'DIRECTOR' AND ov.employee_id IS NULL) AS director_default,
            (ov.employee_id IS NOT NULL) AS has_override,
            -- Giám đốc không trừ trễ/sớm nếu không chấm công
            CASE
                WHEN pos.position_code = 'DIRECTOR' AND ov.employee_id IS NULL THEN 0.0
                ELSE COALESCE(att.total_late_early_minutes, 0)
            END AS late_early_minutes,
            c.basic_salary                             AS contract_salary
        FROM employees e
        JOIN positions pos ON pos.position_id = public.fn_employee_position_at(e.employee_id, v_period_end)
        JOIN LATERAL public.fn_payroll_contract(e.employee_id, v_period_date, v_period_end) c ON TRUE
        LEFT JOIN public.payroll_import_overrides ov
               ON ov.salary_period = p_period AND ov.employee_id = e.employee_id
        LEFT JOIN (
            SELECT
                a.employee_id,
                -- Phép có lương: Phép năm & Thai sản (chỉ đếm trên ngày làm việc thực tế, trừ Chủ nhật & Ngày lễ để không trùng holiday_paid_days)
                COUNT(CASE WHEN a.status IN ('ANNUAL_LEAVE', 'MATERNITY_LEAVE')
                           AND EXTRACT(DOW FROM a.work_date) <> 0
                           AND NOT EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = a.work_date)
                      THEN 1 END)::NUMERIC AS paid_leave_days,
                -- Phép không lương: Nghỉ không lương & Nghỉ ốm đau (chỉ đếm trên ngày làm việc thực tế, trừ Chủ nhật & Ngày lễ)
                COUNT(CASE WHEN a.status IN ('UNPAID_LEAVE', 'SICK_LEAVE')
                           AND EXTRACT(DOW FROM a.work_date) <> 0
                           AND NOT EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = a.work_date)
                      THEN 1 END)::NUMERIC AS unpaid_leave_days,
                -- Miễn trừ phút trễ trong ngưỡng ân hạn
                SUM((CASE WHEN a.late_minutes > v_late_tolerance THEN a.late_minutes ELSE 0 END) + COALESCE(a.early_minutes, 0)) AS total_late_early_minutes,
                SUM(CASE WHEN a.late_minutes > v_late_tolerance THEN v_late_penalty ELSE 0 END) AS total_late_penalty
            FROM attendances a
            WHERE TO_CHAR(a.work_date, 'YYYY-MM') = p_period
              AND (p_employee_id IS NULL OR a.employee_id = p_employee_id)
            GROUP BY a.employee_id
        ) att ON e.employee_id = att.employee_id
        LEFT JOIN (
            -- NGÀY & GIỜ ĐƯỢC TÍNH (công thường): tách ngày Lễ ra khỏi worked_days & work_hours để không tính trùng với holiday_paid_days
            SELECT d.employee_id,
                   COUNT(*) FILTER (WHERE d.day_hours > 0 AND NOT d.is_holiday)::NUMERIC AS worked_days,
                   ROUND(COALESCE(SUM(d.day_hours) FILTER (WHERE NOT d.is_holiday), 0), 2) AS work_hours
            FROM (
                SELECT a.employee_id, a.work_date,
                       EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = a.work_date) AS is_holiday,
                       SUM(public.fn_attendance_payable_hours(
                           a.attendance_context, a.actual_work_hours, a.check_in_time, a.check_out_time,
                           a.late_minutes,
                           COALESCE(sh.work_hours, NULLIF(a.attendance_context->'actual'->>'work_hours', '')::NUMERIC),
                           ota.approved_hours, v_late_tolerance,
                           a.work_date,
                           COALESCE(sh.start_time, NULLIF(a.attendance_context->'actual'->>'start_time', '')::TIME),
                           COALESCE(sh.end_time, NULLIF(a.attendance_context->'actual'->>'end_time', '')::TIME),
                           COALESCE(NULLIF(a.attendance_context->'actual'->>'break_minutes', '')::INTEGER, sh.break_minutes)
                       )) AS day_hours
                FROM attendances a
                LEFT JOIN work_shifts sh ON sh.shift_id = a.shift_id
                LEFT JOIN attendance_overtime_approvals ota
                       ON ota.attendance_id = a.attendance_id AND ota.decision = 'APPROVED'
                WHERE a.work_date BETWEEN v_period_date AND v_period_end
                  AND (p_employee_id IS NULL OR a.employee_id = p_employee_id)
                GROUP BY a.employee_id, a.work_date
            ) d
            GROUP BY d.employee_id
        ) wk ON e.employee_id = wk.employee_id
        LEFT JOIN (
            -- Đơn xin nghỉ đã duyệt (chỉ đếm ngày làm việc thực tế: trừ Chủ nhật và Ngày lễ public_holidays)
            SELECT
                req.employee_id,
                COALESCE(SUM(CASE WHEN lt.is_paid = TRUE THEN
                    (SELECT COUNT(*)::NUMERIC
                     FROM generate_series(
                         GREATEST(req.start_date, v_period_date),
                         LEAST(req.end_date, v_period_end),
                         INTERVAL '1 day'
                     ) d WHERE EXTRACT(DOW FROM d) <> 0
                       AND NOT EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = d::DATE))
                ELSE 0 END), 0) AS paid_days,
                COALESCE(SUM(CASE WHEN lt.is_paid = FALSE THEN
                    (SELECT COUNT(*)::NUMERIC
                     FROM generate_series(
                         GREATEST(req.start_date, v_period_date),
                         LEAST(req.end_date, v_period_end),
                         INTERVAL '1 day'
                     ) d WHERE EXTRACT(DOW FROM d) <> 0
                       AND NOT EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = d::DATE))
                ELSE 0 END), 0) AS unpaid_days
            FROM leave_requests req
            JOIN leave_types lt ON req.leave_type_id = lt.leave_type_id
            WHERE req.status = 'HR_APPROVED'
              AND req.start_date <= v_period_end
              AND req.end_date >= v_period_date
              AND (p_employee_id IS NULL OR req.employee_id = p_employee_id)
            GROUP BY req.employee_id
        ) lr ON e.employee_id = lr.employee_id
        WHERE public.fn_payroll_employee_eligible(e.employee_id, v_period_date, v_period_end)
          AND (p_employee_id IS NULL OR e.employee_id = p_employee_id)
          AND e.employee_id NOT IN (
              SELECT employee_id FROM payrolls
              WHERE salary_period = p_period AND (p_employee_id IS NULL OR employee_id = p_employee_id)
          )
    ) s;

    -- 5. TÍNH TIỀN LÀM THÊM GIỜ (OT): ĐƠN GIÁ THEO ĐỊNH MỨC GIỜ CỦA NHÂN SỰ
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT
        p.payroll_id,
        'OVERTIME',
        'Tiền làm thêm giờ (Tăng ca OT)',
        'EARNING',
        CONCAT(
            'Lương 1h: ', ROUND(p.contract_salary / v_standard_days / p.daily_standard_hours, 0)::BIGINT, 'đ (Ca ', p.daily_standard_hours, 'h) | ',
            CASE WHEN ot.ot_normal_hours > 0 THEN CONCAT('Thường: ', ROUND(ot.ot_normal_hours, 2), 'h x ', ROUND(v_ot_rate_normal * 100, 0), '% ') ELSE '' END,
            CASE WHEN ot.ot_weekend_hours > 0 THEN CONCAT('Chủ nhật: ', ROUND(ot.ot_weekend_hours, 2), 'h x ', ROUND(v_ot_rate_weekend * 100, 0), '% ') ELSE '' END,
            CASE WHEN ot.ot_holiday_hours > 0 THEN CONCAT('Lễ/Tết: ', ROUND(ot.ot_holiday_hours, 2), 'h x ', ROUND(v_ot_rate_holiday * 100, 0), '%') ELSE '' END
        ),
        ROUND(
            (p.contract_salary / v_standard_days / p.daily_standard_hours) * (
                (COALESCE(ot.ot_normal_hours, 0) * v_ot_rate_normal) +
                (COALESCE(ot.ot_weekend_hours, 0) * v_ot_rate_weekend) +
                (COALESCE(ot.ot_holiday_hours, 0) * v_ot_rate_holiday)
            ),
            0
        )
    FROM payrolls p
    JOIN (
        SELECT
            a.employee_id,
            SUM(CASE
                WHEN h.holiday_date IS NOT NULL THEN 0
                WHEN EXTRACT(DOW FROM a.work_date) = 0 THEN 0
                ELSE COALESCE(ota.approved_hours, 0)
            END) AS ot_normal_hours,
            SUM(CASE
                WHEN h.holiday_date IS NOT NULL THEN 0
                WHEN EXTRACT(DOW FROM a.work_date) = 0 THEN COALESCE(ota.approved_hours, 0)
                ELSE 0
            END) AS ot_weekend_hours,
            SUM(CASE
                WHEN h.holiday_date IS NOT NULL THEN COALESCE(ota.approved_hours, 0)
                ELSE 0
            END) AS ot_holiday_hours
        FROM attendances a
        JOIN attendance_overtime_approvals ota ON a.attendance_id = ota.attendance_id AND ota.decision = 'APPROVED'
        LEFT JOIN public.public_holidays h ON a.work_date = h.holiday_date
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = p_period
          AND (p_employee_id IS NULL OR a.employee_id = p_employee_id)
        GROUP BY a.employee_id
    ) ot ON p.employee_id = ot.employee_id
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND ((ot.ot_normal_hours * v_ot_rate_normal) + (ot.ot_weekend_hours * v_ot_rate_weekend) + (ot.ot_holiday_hours * v_ot_rate_holiday)) > 0;

    -- 6. LƯƠNG HỢP ĐỒNG (EARNING): CÓ KÈM ĐƠN GIÁ NGÀY/GIỜ RÕ RÀNG
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'CONTRACT_SALARY', 'Lương cơ bản theo hợp đồng lao động', 'EARNING',
           CONCAT('Mức lương quy định hợp đồng: ', p.contract_salary::BIGINT, ' đ | Đơn giá: ',
                  ROUND(p.contract_salary / v_standard_days, 0)::BIGINT, ' đ/ngày (Ca ', p.daily_standard_hours, 'h)'),
           p.contract_salary
    FROM payrolls p
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id);

    -- 7. KHẤU TRỪ LƯƠNG CƠ BẢN THEO GIỜ THIẾU (đã áp quyết định HR)
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT
        p.payroll_id,
        'BASE_SALARY_DEDUCTION',
        'Khấu trừ lương cơ bản dựa vào thời gian',
        'DEDUCTION',
        CASE
            WHEN EXISTS (SELECT 1 FROM public.payroll_import_overrides ov
                         WHERE ov.salary_period = p_period AND ov.employee_id = p.employee_id) THEN
                CONCAT('Khấu trừ theo dữ liệu Excel: thiếu ', p.unworked_hours, 'h × ',
                       ROUND(p.contract_salary / v_standard_days / p.daily_standard_hours, 0)::BIGINT, ' đ/giờ')
            ELSE
                CONCAT('Thiếu ', p.unworked_hours, 'h / chuẩn ', ROUND(v_standard_days * p.daily_standard_hours, 2),
                       'h (thực tế ', p.actual_work_hours, 'h',
                       CASE WHEN p.paid_leave_days > 0 THEN CONCAT(' + phép có lương ', p.paid_leave_days, ' ngày') ELSE '' END,
                       CASE WHEN p.holiday_paid_days > 0 THEN CONCAT(' + nghỉ Lễ ', p.holiday_paid_days, ' ngày') ELSE '' END,
                       ') × ', ROUND(p.contract_salary / v_standard_days / p.daily_standard_hours, 0)::BIGINT, ' đ/giờ')
        END,
        ROUND(p.unworked_hours * (p.contract_salary / v_standard_days / p.daily_standard_hours), 0)
    FROM payrolls p
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND ROUND(p.unworked_hours * (p.contract_salary / v_standard_days / p.daily_standard_hours), 0) > 0;

    -- 8. CÁC KHOẢN PHỤ CẤP (ALLOWANCE)
    -- Phụ cấp chức vụ
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'POSITION_ALLOWANCE', 'Phụ cấp trách nhiệm chức vụ', 'ALLOWANCE',
           CONCAT('Định mức chức danh: ', pos.position_name), COALESCE(pos.position_allowance, 0)
    FROM payrolls p
    JOIN employees e ON p.employee_id = e.employee_id
    JOIN positions pos ON pos.position_id = public.fn_employee_position_at(e.employee_id, v_period_end)
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(pos.position_allowance, 0) > 0;

    -- Phụ cấp thâm niên
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'SENIORITY_ALLOWANCE', 'Phụ cấp thâm niên công tác', 'ALLOWANCE',
           CASE
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 5 THEN CONCAT('Thâm niên ≥ 5 năm: ', v_seniority_5y::BIGINT, ' đ')
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 3 THEN CONCAT('Thâm niên ≥ 3 năm: ', v_seniority_3y::BIGINT, ' đ')
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 1 THEN CONCAT('Thâm niên ≥ 1 năm: ', v_seniority_1y::BIGINT, ' đ')
               ELSE 'Dưới 1 năm công tác'
           END,
           CASE
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 5 THEN v_seniority_5y
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 3 THEN v_seniority_3y
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 1 THEN v_seniority_1y
               ELSE 0
           END
    FROM payrolls p
    JOIN employees e ON p.employee_id = e.employee_id
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND (CASE
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 5 THEN v_seniority_5y
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 3 THEN v_seniority_3y
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 1 THEN v_seniority_1y
               ELSE 0
           END) > 0;

    -- Phụ cấp dự án
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'PROJECT_ALLOWANCE', 'Phụ cấp tham gia dự án & chiến dịch', 'ALLOWANCE',
           'Phụ cấp theo vai trò thành viên dự án đang chạy', pm.total_prj_allowance
    FROM payrolls p
    JOIN (
        SELECT pm_inner.employee_id,
               SUM(COALESCE(NULLIF(pm_inner.project_allowance, 0), pra.allowance_amount, 0)) AS total_prj_allowance
        FROM project_members pm_inner
        JOIN projects prj ON pm_inner.project_id = prj.project_id
        LEFT JOIN project_role_allowances pra
               ON pm_inner.project_id = pra.project_id AND pm_inner.project_role = pra.role_code
        WHERE pm_inner.is_active = TRUE AND prj.status IN ('IN_PROGRESS', 'ACTIVE')
          AND TO_CHAR(pm_inner.joined_date, 'YYYY-MM') <= p_period
          AND (pm_inner.left_date IS NULL OR TO_CHAR(pm_inner.left_date, 'YYYY-MM') >= p_period)
        GROUP BY pm_inner.employee_id
    ) pm ON p.employee_id = pm.employee_id
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND pm.total_prj_allowance > 0;

    -- Phụ cấp cơm trưa & xăng xe
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'MEAL_ALLOWANCE', 'Phụ cấp cơm trưa & xăng xe', 'ALLOWANCE',
           'Chế độ phúc lợi cố định toàn chuỗi', v_meal_allowance
    FROM payrolls p
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND v_meal_allowance > 0;

    -- 9. CÁC KHOẢN THƯỞNG (BONUS)
    -- Thưởng sự kiện / Lễ Tết
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, ppb.bonus_code, ppb.bonus_name, 'BONUS',
        CASE
            WHEN ppb.calculation_type = 'COEFFICIENT' THEN
                CONCAT(ppb.base_amount::BIGINT, ' VNĐ cơ sở * Hệ số (', COALESCE(pos.position_coefficient, 1.00), ')')
            WHEN ppb.calculation_type = 'CONTRACT_SALARY' THEN
                'Thưởng 1 tháng lương cơ bản theo HĐLĐ'
            ELSE
                CONCAT('Mức thưởng cố định: ', ppb.base_amount::BIGINT, ' VNĐ')
        END,
        ROUND(
            CASE
                WHEN ppb.calculation_type = 'COEFFICIENT' THEN ppb.base_amount * COALESCE(pos.position_coefficient, 1.00)
                WHEN ppb.calculation_type = 'CONTRACT_SALARY' THEN p.contract_salary
                ELSE ppb.base_amount
            END, 0
        )
    FROM payrolls p
    JOIN employees e ON p.employee_id = e.employee_id
    JOIN positions pos ON pos.position_id = public.fn_employee_position_at(e.employee_id, v_period_end)
    JOIN payroll_period_bonuses ppb ON ppb.salary_period = p_period AND ppb.is_active = TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id);

    -- Thưởng năng suất KPI & Hoa hồng
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'PRODUCTIVITY_BONUS', 'Thưởng năng suất hoàn thành vượt KPI', 'BONUS',
           'Thưởng nóng đạt/vượt định mức KPI doanh số', comm.kpi_bonus_amount
    FROM payrolls p
    JOIN commissions comm ON p.employee_id = comm.employee_id AND comm.salary_period = p_period
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(comm.kpi_bonus_amount, 0) > 0;

    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'COMMISSION', 'Hoa hồng bán lẻ thiết bị công nghệ', 'BONUS',
           '1% Điện thoại & Laptop + 3% Phụ kiện', comm.commission_amount
    FROM payrolls p
    JOIN commissions comm ON p.employee_id = comm.employee_id AND comm.salary_period = p_period
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(comm.commission_amount, 0) > 0;

    -- 10. BẢO HIỂM BẮT BUỘC (BHXH 8%, BHYT 1.5%, BHTN 1%)
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'BHXH', CONCAT('Bảo hiểm Xã hội (BHXH ', ROUND(v_bhxh_rate * 100, 2), '%)'), 'DEDUCTION',
           CONCAT(ROUND(v_bhxh_rate * 100, 2), '% * Lương đóng bảo hiểm'),
           ROUND(COALESCE(c.insurance_salary, c.basic_salary, 5000000) * v_bhxh_rate, 0)
    FROM payrolls p LEFT JOIN LATERAL public.fn_payroll_contract(p.employee_id, v_period_date, v_period_end) c ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND v_bhxh_rate > 0;

    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'BHYT', CONCAT('Bảo hiểm Y tế (BHYT ', ROUND(v_bhyt_rate * 100, 2), '%)'), 'DEDUCTION',
           CONCAT(ROUND(v_bhyt_rate * 100, 2), '% * Lương đóng bảo hiểm'),
           ROUND(COALESCE(c.insurance_salary, c.basic_salary, 5000000) * v_bhyt_rate, 0)
    FROM payrolls p LEFT JOIN LATERAL public.fn_payroll_contract(p.employee_id, v_period_date, v_period_end) c ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND v_bhyt_rate > 0;

    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'BHTN', CONCAT('Bảo hiểm Thất nghiệp (BHTN ', ROUND(v_bhtn_rate * 100, 2), '%)'), 'DEDUCTION',
           CONCAT(ROUND(v_bhtn_rate * 100, 2), '% * Lương đóng bảo hiểm'),
           ROUND(COALESCE(c.insurance_salary, c.basic_salary, 5000000) * v_bhtn_rate, 0)
    FROM payrolls p LEFT JOIN LATERAL public.fn_payroll_contract(p.employee_id, v_period_date, v_period_end) c ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND v_bhtn_rate > 0;

    -- 11. PHẠT VI PHẠM QUY CHẾ CHẤM CÔNG
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'PENALTY',
           CONCAT('Phạt vi phạm quy chế chấm công (Đi muộn > ', v_late_tolerance::INT, ' phút)'),
           'DEDUCTION',
           CONCAT(v_late_penalty::BIGINT, ' VNĐ / lần đi muộn quá hạn'),
           att.total_late_penalty
    FROM payrolls p
    JOIN (
        SELECT a.employee_id, SUM(CASE WHEN a.late_minutes > v_late_tolerance THEN v_late_penalty ELSE 0 END) AS total_late_penalty
        FROM attendances a
        WHERE TO_CHAR(a.work_date, 'YYYY-MM') = p_period
          AND (p_employee_id IS NULL OR a.employee_id = p_employee_id)
        GROUP BY a.employee_id
    ) att ON p.employee_id = att.employee_id
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(att.total_late_penalty, 0) > 0;

    -- 12. CÁC KHOẢN BỔ SUNG & KHẤU TRỪ TỪ EXCEL IMPORT OVERRIDES
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, x.code, x.name, x.type, COALESCE(ov.note, 'Nhập từ file Excel'), x.amount
    FROM payrolls p
    JOIN public.payroll_import_overrides ov ON ov.salary_period = p_period AND ov.employee_id = p.employee_id
    CROSS JOIN LATERAL (VALUES
        ('EXTRA_COMMISSION', 'Hoa hồng ngoài POS',          'BONUS',     ov.extra_commission),
        ('EXTRA_BONUS',      'Thưởng bổ sung',              'BONUS',     ov.extra_bonus),
        ('EXTRA_ALLOWANCE',  'Phụ cấp đặc thù',             'ALLOWANCE', ov.extra_allowance),
        ('EXTRA_PENALTY',    'Khấu trừ vi phạm / bồi hoàn', 'DEDUCTION', ov.extra_penalty)
    ) AS x(code, name, type, amount)
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND x.amount > 0;

    -- 13. BOTTOM-UP ROLL-UP LÊN BẢNG payrolls
    UPDATE payrolls p
    SET
        total_earnings = GREATEST(0.0,
            COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'CONTRACT_SALARY'), 0)
            - COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'BASE_SALARY_DEDUCTION'), 0)
            + COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'OVERTIME'), 0)
        ),
        total_allowances = COALESCE((
            SELECT SUM(amount) FROM payroll_details
            WHERE payroll_id = p.payroll_id AND item_type = 'ALLOWANCE'
        ), 0),
        total_bonuses = COALESCE((
            SELECT SUM(amount) FROM payroll_details
            WHERE payroll_id = p.payroll_id AND item_type = 'BONUS'
        ), 0),
        total_insurance = COALESCE((
            SELECT SUM(amount) FROM payroll_details
            WHERE payroll_id = p.payroll_id AND item_code IN ('BHXH', 'BHYT', 'BHTN', 'INSURANCE')
        ), 0),
        total_deductions = COALESCE((
            SELECT SUM(amount) FROM payroll_details
            WHERE payroll_id = p.payroll_id AND item_type = 'DEDUCTION' AND item_code != 'BASE_SALARY_DEDUCTION'
        ), 0),
        gross_income = (
            GREATEST(0.0,
                COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'CONTRACT_SALARY'), 0)
                - COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'BASE_SALARY_DEDUCTION'), 0)
                + COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'OVERTIME'), 0)
            )
            + COALESCE((SELECT SUM(amount) FROM payroll_details WHERE payroll_id = p.payroll_id AND item_type = 'ALLOWANCE'), 0)
            + COALESCE((SELECT SUM(amount) FROM payroll_details WHERE payroll_id = p.payroll_id AND item_type = 'BONUS'), 0)
        ),
        net_salary = (
            GREATEST(0.0,
                COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'CONTRACT_SALARY'), 0)
                - COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'BASE_SALARY_DEDUCTION'), 0)
                + COALESCE((SELECT amount FROM payroll_details WHERE payroll_id = p.payroll_id AND item_code = 'OVERTIME'), 0)
            )
            + COALESCE((SELECT SUM(amount) FROM payroll_details WHERE payroll_id = p.payroll_id AND item_type = 'ALLOWANCE'), 0)
            + COALESCE((SELECT SUM(amount) FROM payroll_details WHERE payroll_id = p.payroll_id AND item_type = 'BONUS'), 0)
            - COALESCE((SELECT SUM(amount) FROM payroll_details WHERE payroll_id = p.payroll_id AND item_type = 'DEDUCTION' AND item_code != 'BASE_SALARY_DEDUCTION'), 0)
        ),
        updated_at = clock_timestamp()
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id);
END;
$procedure$;

REVOKE ALL ON PROCEDURE public.sp_generate_monthly_payroll(character varying, integer, integer) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.fn_contract_effective_terms(integer, date) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.fn_employee_position_at(integer, date) FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.trg_contracts_protect_terms() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.trg_contract_amendments_guard() FROM PUBLIC, anon, authenticated;
REVOKE ALL ON FUNCTION public.trg_contracts_close_amendments() FROM PUBLIC, anon, authenticated;

COMMIT;
