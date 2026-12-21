-- =============================================================================
-- Migration: 20261222_maternity_bhxh_payroll.sql
-- Mục đích: Cải tiến chế độ thai sản & hiển thị bảng lương căn cứ BHXH
-- Căn cứ pháp lý (cập nhật mới nhất đến 12/2026):
--   - Luật BHXH 2024 (41/2024/QH15, hiệu lực 01/07/2025): Điều 33, 50, 51, 52, 53, 58, 59, 60, K.13 Đ.141
--   - Nghị định 158/2025/NĐ-CP (25/06/2025) & Thông tư 12/2025/TT-BNV (30/06/2025)
--   - Luật sửa đổi Luật BHYT (51/2024/QH15, Điểm b Khoản 1 Điều 1)
--   - Nghị định 161/2026/NĐ-CP (hiệu lực 01/07/2026): Mức tham chiếu BHXH = 2.530.000 đ/tháng
--   - Thông tư 111/2013/TT-BTC (Điểm b Khoản 2 Điều 2): Miễn thuế TNCN trợ cấp thai sản BHXH
-- =============================================================================

-- 1. CHUẨN HÓA DANH MỤC LOẠI NGHỈ THAI SẢN
-- Đặt is_paid = FALSE để THAI_SAN không bị tính nhầm vào paid_leave_days (phép năm công ty trả).
-- Quyền lợi thai sản được tính riêng qua item_type = 'BHXH_BENEFIT'.
UPDATE public.leave_types
SET is_paid = FALSE,
    type_name = 'Nghỉ chế độ thai sản (Hưởng BHXH)'
WHERE type_code = 'THAI_SAN';

-- 2. TẠO BẢNG HỒ SƠ THAI SẢN (1-1 với leave_requests)
CREATE TABLE IF NOT EXISTS public.maternity_cases (
    case_id                    BIGSERIAL PRIMARY KEY,
    leave_request_id           BIGINT NOT NULL UNIQUE REFERENCES public.leave_requests(request_id) ON DELETE CASCADE,
    employee_id                INTEGER NOT NULL REFERENCES public.employees(employee_id) ON DELETE CASCADE,
    benefit_category           VARCHAR(30) NOT NULL DEFAULT 'CHILDBIRTH_FEMALE'
        CHECK (benefit_category IN (
            'CHILDBIRTH_FEMALE', 'PATERNITY_MALE', 'PRENATAL_CHECKUP',
            'MISCARRIAGE_STILLBIRTH', 'ADOPTION_UNDER_6M', 'CONTRACEPTION',
            'POSTPARTUM_RECOVERY'
        )),
    eligibility_rule           VARCHAR(30) NOT NULL DEFAULT 'STD_6_IN_12'
        CHECK (eligibility_rule IN (
            'STD_6_IN_12', 'MEDICAL_REST_3_IN_12', 'INFERTILITY_6_IN_24', 'NO_MIN_MONTHS'
        )),
    prior_bhxh_months_override INTEGER NOT NULL DEFAULT 0 CHECK (prior_bhxh_months_override >= 0),
    bhxh_contributed_months    INTEGER NOT NULL DEFAULT 0 CHECK (bhxh_contributed_months >= 0),
    is_eligible_bhxh           BOOLEAN NOT NULL DEFAULT TRUE,
    avg_insurance_salary_6m    NUMERIC(15, 2) NOT NULL DEFAULT 0.00 CHECK (avg_insurance_salary_6m >= 0),
    avg_salary_source          VARCHAR(30) NOT NULL DEFAULT 'AUTO_PAYROLL'
        CHECK (avg_salary_source IN ('AUTO_PAYROLL', 'AUTO_CONTRACT_FALLBACK', 'MANUAL_VERIFIED')),
    avg_salary_breakdown       JSONB,
    delivery_date              DATE,
    children_count             INTEGER NOT NULL DEFAULT 1 CHECK (children_count >= 1),
    is_cesarean_or_preterm     BOOLEAN NOT NULL DEFAULT FALSE,
    early_return_date          DATE,
    lump_sum_period            VARCHAR(7),
    lump_sum_amount            NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    payout_mode                VARCHAR(20) NOT NULL DEFAULT 'COMPANY_ADVANCE'
        CHECK (payout_mode IN ('COMPANY_ADVANCE', 'BHXH_DIRECT')),
    bhxh_claim_status          VARCHAR(30) NOT NULL DEFAULT 'DRAFT'
        CHECK (bhxh_claim_status IN (
            'DRAFT', 'SUBMITTED_TO_BHXH', 'BHXH_APPROVED',
            'REIMBURSED_TO_COMPANY', 'PAID_TO_EMPLOYEE'
        )),
    bhxh_claim_code            VARCHAR(50),
    verified_by                INTEGER REFERENCES public.employees(employee_id),
    verified_at                TIMESTAMPTZ,
    notes                      TEXT,
    created_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at                 TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_maternity_cases_employee ON public.maternity_cases(employee_id);
CREATE INDEX IF NOT EXISTS idx_maternity_cases_lump_sum_period ON public.maternity_cases(lump_sum_period);

-- 3. BỔ SUNG 7 THAM SỐ ĐỘNG NHÓM MATERNITY_BHXH VÀO payroll_policy_settings
INSERT INTO public.payroll_policy_settings (
    setting_key, setting_name, setting_group, numeric_value, unit, description, is_active
) VALUES
(
    'BHXH_REFERENCE_LEVEL',
    'Mức tham chiếu BHXH (Thay lương cơ sở)',
    'MATERNITY_BHXH',
    2530000.0000,
    'VND',
    'Theo Nghị định 161/2026/NĐ-CP (hiệu lực 01/07/2026) & Khoản 13 Điều 141 Luật BHXH 2024. (Giai đoạn 01/07/2025–30/06/2026 là 2.340.000 đ theo NĐ 73/2024/NĐ-CP).',
    TRUE
),
(
    'MATERNITY_LUMP_SUM_MULTIPLIER',
    'Hệ số trợ cấp thai sản một lần / mỗi con',
    'MATERNITY_BHXH',
    2.0000,
    'HE_SO',
    'Theo Điều 58 Luật BHXH 2024 (41/2024/QH15): Trợ cấp 1 lần = 2 × Mức tham chiếu cho mỗi con sinh ra hoặc nhận nuôi dưới 6 tháng tuổi.',
    TRUE
),
(
    'MATERNITY_RECOVERY_DAILY_RATE',
    'Tỷ lệ dưỡng sức sau thai sản / ngày',
    'MATERNITY_BHXH',
    0.3000,
    'TY_LE',
    'Theo Điều 60 Luật BHXH 2024: Mức hưởng 1 ngày nghỉ dưỡng sức, phục hồi sức khỏe sau thai sản = 30% × Mức tham chiếu (tối đa 5/7/10 ngày).',
    TRUE
),
(
    'INSURANCE_EXEMPT_WORKING_DAYS',
    'Ngưỡng ngày nghỉ miễn đóng BHXH/BHYT/BHTN',
    'MATERNITY_BHXH',
    14.0000,
    'NGAY',
    'Theo Điều 33 Luật BHXH 2024 & Điểm b Khoản 1 Điều 1 Luật BHYT 51/2024/QH15: Nghỉ thai sản từ 14 ngày làm việc trở lên/tháng → miễn đóng BHXH/BHTN, Quỹ BHXH đóng BHYT.',
    TRUE
),
(
    'MATERNITY_DEFAULT_PAYOUT_MODE',
    'Hình thức chi trả trợ cấp thai sản mặc định',
    'MATERNITY_BHXH',
    1.0000,
    'MODE',
    '1 = Công ty tạm ứng/chi hộ qua bảng lương (COMPANY_ADVANCE, sau đó thu hồi Quỹ BHXH); 2 = Cơ quan BHXH chuyển thẳng NLĐ (BHXH_DIRECT).',
    TRUE
),
(
    'MATERNITY_COMPANY_TOPUP_MODE',
    'Chính sách công ty hỗ trợ thêm thai sản',
    'MATERNITY_BHXH',
    0.0000,
    'MODE',
    '0 = Không hỗ trợ thêm (Chuẩn luật); 1 = Bù chênh lệch Lương HĐ - BHXH (GAP_FILL); 2 = Hỗ trợ theo % Lương HĐ; 3 = Hỗ trợ cố định (VNĐ/tháng).',
    TRUE
),
(
    'MATERNITY_COMPANY_TOPUP_VALUE',
    'Giá trị hỗ trợ thêm thai sản của công ty',
    'MATERNITY_BHXH',
    0.0000,
    'VND_OR_PCT',
    'Nhập % Lương HĐ (khi chế độ = 2) hoặc số tiền VNĐ/tháng (khi chế độ = 3). Bỏ qua khi chế độ = 0 hoặc 1.',
    TRUE
)
ON CONFLICT (setting_key) DO NOTHING;

-- 4. MỞ RỘNG BẢNG payrolls, payroll_details VÀ payroll_period_bonuses
ALTER TABLE public.payrolls
    ADD COLUMN IF NOT EXISTS maternity_leave_days      NUMERIC(5, 2)  NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS maternity_calendar_days   NUMERIC(5, 2)  NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS maternity_bhxh_benefit    NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS maternity_company_support NUMERIC(15, 2) NOT NULL DEFAULT 0.00,
    ADD COLUMN IF NOT EXISTS bhxh_payout_mode          VARCHAR(20)    NOT NULL DEFAULT 'COMPANY_ADVANCE',
    ADD COLUMN IF NOT EXISTS is_insurance_exempt       BOOLEAN        NOT NULL DEFAULT FALSE;

ALTER TABLE public.payroll_details
    DROP CONSTRAINT IF EXISTS payroll_details_item_type_check;
ALTER TABLE public.payroll_details
    ADD CONSTRAINT payroll_details_item_type_check
    CHECK ((item_type)::text = ANY (ARRAY[
        ('EARNING'::character varying)::text,
        ('ALLOWANCE'::character varying)::text,
        ('BONUS'::character varying)::text,
        ('DEDUCTION'::character varying)::text,
        ('BHXH_BENEFIT'::character varying)::text
    ]));

ALTER TABLE public.payroll_period_bonuses
    ADD COLUMN IF NOT EXISTS apply_to_maternity BOOLEAN NOT NULL DEFAULT TRUE;

-- 5. HÀM TRA CỨU LỊCH SỬ ĐÓNG BHXH & TÍNH MBQTL_6T (ĐIỀU 50 & ĐIỀU 59 LUẬT BHXH 2024)
CREATE OR REPLACE FUNCTION public.fn_maternity_bhxh_history(
    p_employee_id INTEGER,
    p_reference_date DATE
)
RETURNS TABLE (
    months_in_12m           INTEGER,
    months_in_24m           INTEGER,
    total_months            INTEGER,
    avg_insurance_salary_6m NUMERIC(15, 2),
    salary_source           VARCHAR(30),
    breakdown               JSONB
)
LANGUAGE plpgsql STABLE
AS $$
DECLARE
    v_ref_month DATE := date_trunc('month', COALESCE(p_reference_date, CURRENT_DATE))::DATE;
    v_m_12m     INTEGER := 0;
    v_m_24m     INTEGER := 0;
    v_m_total   INTEGER := 0;
    v_avg_6m    NUMERIC(15, 2) := 0;
    v_source    VARCHAR(30) := 'AUTO_PAYROLL';
    v_breakdown JSONB := '[]'::JSONB;
    v_has_pr    BOOLEAN := FALSE;
    v_has_fb    BOOLEAN := FALSE;
    v_fallback  NUMERIC(15, 2) := 0;
BEGIN
    WITH months AS (
        SELECT
            gs::DATE AS m_start,
            (gs + INTERVAL '1 month - 1 day')::DATE AS m_end,
            TO_CHAR(gs, 'YYYY-MM') AS period_str,
            ROW_NUMBER() OVER (ORDER BY gs DESC) AS rn_desc
        FROM generate_series(
            v_ref_month - INTERVAL '24 months',
            v_ref_month - INTERVAL '1 month',
            INTERVAL '1 month'
        ) gs
    ),
    monthly_data AS (
        SELECT
            m.period_str,
            m.rn_desc,
            p.payroll_id,
            p.total_insurance,
            c.insurance_salary AS contract_ins_sal,
            c.basic_salary AS contract_basic_sal,
            c.contract_type,
            CASE
                WHEN p.payroll_id IS NOT NULL AND COALESCE(p.total_insurance, 0) > 0 THEN TRUE
                WHEN p.payroll_id IS NULL
                     AND c.contract_id IS NOT NULL
                     AND c.contract_type <> 'PROBATION'
                     AND NOT EXISTS (
                         SELECT 1 FROM public.leave_requests lr
                         JOIN public.leave_types lt ON lr.leave_type_id = lt.leave_type_id
                         WHERE lr.employee_id = p_employee_id
                           AND lt.type_code = 'THAI_SAN'
                           AND lr.status = 'HR_APPROVED'
                           AND lr.start_date <= m.m_start
                           AND lr.end_date >= m.m_end
                     ) THEN TRUE
                ELSE FALSE
            END AS contributed,
            CASE
                WHEN p.payroll_id IS NOT NULL AND COALESCE(p.total_insurance, 0) > 0 THEN
                    COALESCE(NULLIF(c.insurance_salary, 0), NULLIF(c.basic_salary, 0), p.contract_salary, 0)
                WHEN p.payroll_id IS NULL AND c.contract_id IS NOT NULL AND c.contract_type <> 'PROBATION' THEN
                    COALESCE(NULLIF(c.insurance_salary, 0), NULLIF(c.basic_salary, 0), 0)
                ELSE 0
            END AS ins_salary,
            CASE
                WHEN p.payroll_id IS NOT NULL AND COALESCE(p.total_insurance, 0) > 0 THEN 'PAYROLL'
                WHEN p.payroll_id IS NULL AND c.contract_id IS NOT NULL AND c.contract_type <> 'PROBATION' THEN 'CONTRACT_FALLBACK'
                ELSE 'NONE'
            END AS src
        FROM months m
        LEFT JOIN public.payrolls p
               ON p.employee_id = p_employee_id AND p.salary_period = m.period_str
        LEFT JOIN LATERAL public.fn_payroll_contract(p_employee_id, m.m_start, m.m_end) c ON TRUE
    ),
    recent_6 AS (
        SELECT ins_salary, src
        FROM monthly_data
        WHERE contributed = TRUE AND ins_salary > 0
        ORDER BY rn_desc ASC
        LIMIT 6
    )
    SELECT
        COALESCE((SELECT COUNT(*) FROM monthly_data WHERE contributed = TRUE AND rn_desc <= 12), 0)::INT,
        COALESCE((SELECT COUNT(*) FROM monthly_data WHERE contributed = TRUE AND rn_desc <= 24), 0)::INT,
        COALESCE((SELECT ROUND(AVG(ins_salary), 0) FROM recent_6), 0)::NUMERIC(15, 2),
        COALESCE((SELECT BOOL_OR(src = 'PAYROLL') FROM recent_6), FALSE),
        COALESCE((SELECT BOOL_OR(src = 'CONTRACT_FALLBACK') FROM recent_6), FALSE),
        COALESCE((
            SELECT jsonb_agg(
                jsonb_build_object(
                    'period', period_str,
                    'insurance_salary', ROUND(ins_salary, 0),
                    'source', src
                ) ORDER BY period_str DESC
            )
            FROM (
                SELECT period_str, ins_salary, src
                FROM monthly_data
                WHERE contributed = TRUE
                ORDER BY rn_desc ASC
                LIMIT 6
            ) s6
        ), '[]'::JSONB)
    INTO v_m_12m, v_m_24m, v_avg_6m, v_has_pr, v_has_fb, v_breakdown;

    -- Tổng số tháng đã đóng BHXH (ước tính từ lịch sử bảng lương + hợp đồng chính thức trước ngày tham chiếu)
    SELECT COALESCE(COUNT(DISTINCT m_start), 0)::INT INTO v_m_total
    FROM (
        SELECT TO_DATE(p.salary_period || '-01', 'YYYY-MM-DD') AS m_start
        FROM public.payrolls p
        WHERE p.employee_id = p_employee_id
          AND TO_DATE(p.salary_period || '-01', 'YYYY-MM-DD') < v_ref_month
          AND (COALESCE(p.total_insurance, 0) > 0 OR COALESCE(p.maternity_leave_days, 0) >= 14)
        UNION
        SELECT gs::DATE AS m_start
        FROM public.contracts c
        CROSS JOIN LATERAL generate_series(
            date_trunc('month', c.start_date)::DATE,
            LEAST(v_ref_month - INTERVAL '1 month', date_trunc('month', COALESCE(c.termination_date, c.end_date, v_ref_month - INTERVAL '1 month')))::DATE,
            INTERVAL '1 month'
        ) gs
        WHERE c.employee_id = p_employee_id
          AND c.status IN ('ACTIVE', 'EXPIRED', 'TERMINATED')
          AND c.contract_type <> 'PROBATION'
          AND date_trunc('month', c.start_date)::DATE < v_ref_month
    ) t;

    IF v_avg_6m <= 0 THEN
        SELECT COALESCE(NULLIF(c.insurance_salary, 0), NULLIF(c.basic_salary, 0), 0)
        INTO v_fallback
        FROM public.fn_payroll_contract(p_employee_id, v_ref_month - INTERVAL '1 month', v_ref_month + INTERVAL '1 month - 1 day') c
        LIMIT 1;
        v_avg_6m := COALESCE(v_fallback, 0);
        v_source := 'AUTO_CONTRACT_FALLBACK';
    ELSIF v_has_fb AND NOT v_has_pr THEN
        v_source := 'AUTO_CONTRACT_FALLBACK';
    ELSE
        v_source := 'AUTO_PAYROLL';
    END IF;

    RETURN QUERY SELECT v_m_12m, v_m_24m, GREATEST(v_m_total, v_m_24m), v_avg_6m, v_source, v_breakdown;
END;
$$;

-- 6. HÀM TÍNH CHỈ SỐ THAI SẢN CỦA NHÂN VIÊN TRONG MỘT KỲ LƯƠNG
CREATE OR REPLACE FUNCTION public.fn_employee_maternity_period_metrics(
    p_employee_id INTEGER,
    p_period VARCHAR
)
RETURNS TABLE (
    case_id                 BIGINT,
    leave_request_id        BIGINT,
    benefit_category        VARCHAR(30),
    eligibility_rule        VARCHAR(30),
    is_eligible_bhxh        BOOLEAN,
    payout_mode             VARCHAR(20),
    avg_insurance_salary_6m NUMERIC(15, 2),
    maternity_working_days  NUMERIC(5, 2),
    maternity_calendar_days NUMERIC(5, 2),
    benefit_calendar_days   NUMERIC(5, 2),
    is_full_month           BOOLEAN,
    is_final_month          BOOLEAN,
    total_case_months       INTEGER,
    lump_sum_due            BOOLEAN,
    children_count          INTEGER,
    early_return_date       DATE
)
LANGUAGE plpgsql STABLE
AS $$
DECLARE
    v_p_start      DATE := TO_DATE(p_period || '-01', 'YYYY-MM-DD');
    v_p_end        DATE := (TO_DATE(p_period || '-01', 'YYYY-MM-DD') + INTERVAL '1 month - 1 day')::DATE;
    v_default_mode NUMERIC(15, 4);
    v_mode_str     VARCHAR(20);
BEGIN
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MATERNITY_DEFAULT_PAYOUT_MODE' AND is_active = TRUE), 1)
    INTO v_default_mode;
    v_mode_str := CASE WHEN v_default_mode = 2 THEN 'BHXH_DIRECT' ELSE 'COMPANY_ADVANCE' END;

    RETURN QUERY
    SELECT
        mc.case_id,
        lr.request_id AS leave_request_id,
        COALESCE(mc.benefit_category, 'CHILDBIRTH_FEMALE')::VARCHAR(30) AS benefit_category,
        COALESCE(mc.eligibility_rule, 'STD_6_IN_12')::VARCHAR(30) AS eligibility_rule,
        COALESCE(mc.is_eligible_bhxh, TRUE) AS is_eligible_bhxh,
        COALESCE(mc.payout_mode, v_mode_str)::VARCHAR(20) AS payout_mode,
        CASE
            WHEN COALESCE(mc.avg_insurance_salary_6m, 0) > 0 THEN mc.avg_insurance_salary_6m
            ELSE COALESCE((SELECT h.avg_insurance_salary_6m FROM public.fn_maternity_bhxh_history(p_employee_id, lr.start_date) h), 0)
        END::NUMERIC(15, 2) AS avg_insurance_salary_6m,
        -- Ngày làm việc thực sự nghỉ thai sản (có trừ đi làm sớm theo K.4 Đ.53)
        CASE
            WHEN mc.early_return_date IS NOT NULL AND mc.early_return_date <= GREATEST(lr.start_date, v_p_start) THEN 0.00
            ELSE COALESCE((
                SELECT COUNT(*)::NUMERIC(5, 2)
                FROM generate_series(
                    GREATEST(lr.start_date, v_p_start),
                    LEAST(lr.end_date, COALESCE(mc.early_return_date - 1, lr.end_date), v_p_end),
                    INTERVAL '1 day'
                ) d
                WHERE EXTRACT(DOW FROM d) <> 0
                  AND NOT EXISTS (SELECT 1 FROM public.public_holidays hd WHERE hd.holiday_date = d::DATE)
            ), 0.00)
        END::NUMERIC(5, 2) AS maternity_working_days,
        -- Ngày lịch thực sự nghỉ việc trong kỳ
        CASE
            WHEN mc.early_return_date IS NOT NULL AND mc.early_return_date <= GREATEST(lr.start_date, v_p_start) THEN 0.00
            ELSE GREATEST(0, (LEAST(lr.end_date, COALESCE(mc.early_return_date - 1, lr.end_date), v_p_end) - GREATEST(lr.start_date, v_p_start)) + 1)::NUMERIC(5, 2)
        END::NUMERIC(5, 2) AS maternity_calendar_days,
        -- Ngày lịch hưởng trợ cấp BHXH (đi làm sớm sau 4 tháng vẫn hưởng trợ cấp đến hết lr.end_date theo K.4 Đ.53)
        GREATEST(0, (LEAST(lr.end_date, v_p_end) - GREATEST(lr.start_date, v_p_start)) + 1)::NUMERIC(5, 2) AS benefit_calendar_days,
        -- Nghỉ trọn tháng dương lịch
        (lr.start_date <= v_p_start
         AND lr.end_date >= v_p_end
         AND (mc.early_return_date IS NULL OR mc.early_return_date > v_p_end)
         AND COALESCE(mc.benefit_category, 'CHILDBIRTH_FEMALE') IN ('CHILDBIRTH_FEMALE', 'ADOPTION_UNDER_6M')
        ) AS is_full_month,
        -- Kỳ cuối của đợt sinh con/nuôi con nuôi (để bù trần làm tròn)
        (TO_CHAR(lr.end_date, 'YYYY-MM') = p_period
         AND COALESCE(mc.benefit_category, 'CHILDBIRTH_FEMALE') IN ('CHILDBIRTH_FEMALE', 'ADOPTION_UNDER_6M')
         AND (lr.end_date - lr.start_date + 1) >= 150
        ) AS is_final_month,
        (6 + GREATEST(0, COALESCE(mc.children_count, 1) - 1))::INT AS total_case_months,
        -- Trợ cấp một lần khi sinh con / nhận nuôi con nuôi (Điều 58)
        (COALESCE(mc.is_eligible_bhxh, TRUE)
         AND COALESCE(mc.benefit_category, 'CHILDBIRTH_FEMALE') IN ('CHILDBIRTH_FEMALE', 'ADOPTION_UNDER_6M')
         AND COALESCE(mc.lump_sum_period, TO_CHAR(COALESCE(mc.delivery_date, lr.start_date), 'YYYY-MM')) = p_period
        ) AS lump_sum_due,
        COALESCE(mc.children_count, 1)::INT AS children_count,
        mc.early_return_date
    FROM public.leave_requests lr
    JOIN public.leave_types lt ON lr.leave_type_id = lt.leave_type_id
    LEFT JOIN public.maternity_cases mc ON mc.leave_request_id = lr.request_id
    WHERE lr.employee_id = p_employee_id
      AND lt.type_code = 'THAI_SAN'
      AND lr.status = 'HR_APPROVED'
      AND lr.start_date <= v_p_end
      AND lr.end_date >= v_p_start
    ORDER BY lr.start_date DESC
    LIMIT 1;
END;
$$;

-- 7. BACKFILL maternity_cases CHO CÁC ĐƠN THAI_SAN ĐÃ TỒN TẠI
INSERT INTO public.maternity_cases (
    leave_request_id, employee_id, benefit_category, eligibility_rule,
    bhxh_contributed_months, is_eligible_bhxh, avg_insurance_salary_6m,
    avg_salary_source, avg_salary_breakdown, delivery_date, children_count,
    lump_sum_period, lump_sum_amount, payout_mode, bhxh_claim_status, notes
)
SELECT
    lr.request_id,
    lr.employee_id,
    'CHILDBIRTH_FEMALE',
    'STD_6_IN_12',
    hist.months_in_12m,
    (hist.months_in_12m >= 6 OR hist.total_months >= 6),
    hist.avg_insurance_salary_6m,
    hist.salary_source,
    hist.breakdown,
    lr.start_date,
    1,
    TO_CHAR(lr.start_date, 'YYYY-MM'),
    CASE
        WHEN lr.start_date >= DATE '2026-07-01' THEN 5060000.00
        ELSE 4680000.00
    END,
    'COMPANY_ADVANCE',
    'DRAFT',
    'Tự động khởi tạo từ đơn nghỉ thai sản hiện có (migration 20261222)'
FROM public.leave_requests lr
JOIN public.leave_types lt ON lr.leave_type_id = lt.leave_type_id
CROSS JOIN LATERAL public.fn_maternity_bhxh_history(lr.employee_id, lr.start_date) hist
WHERE lt.type_code = 'THAI_SAN'
  AND NOT EXISTS (
      SELECT 1 FROM public.maternity_cases mc WHERE mc.leave_request_id = lr.request_id
  );

-- 8. CẬP NHẬT fn_payroll_employee_eligible
-- Bỏ mệnh đề loại nhân viên nghỉ thai sản trọn kỳ để luôn phát sinh phiếu lương theo dõi BHXH.
CREATE OR REPLACE FUNCTION public.fn_payroll_employee_eligible(p_employee_id integer, p_start date, p_end date)
RETURNS boolean
LANGUAGE sql STABLE
AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.employees e
        WHERE e.employee_id = p_employee_id
          AND e.join_date <= p_end
          AND (
              e.employment_status IN ('ACTIVE', 'PROBATION', 'ON_LEAVE')
              OR e.resignation_date >= p_start
              OR EXISTS (
                  SELECT 1 FROM public.leave_requests l
                  JOIN public.leave_types t USING (leave_type_id)
                  WHERE l.employee_id = e.employee_id
                    AND t.type_code = 'THAI_SAN'
                    AND l.status = 'HR_APPROVED'
                    AND l.start_date <= p_end
                    AND l.end_date >= p_start
              )
          )
    );
$$;

-- 9. CẬP NHẬT sp_generate_monthly_payroll
-- Bảo toàn 100% logic hiện hữu: OT chỉ tính giờ đã duyệt (attendance_overtime_approvals),
-- Excel override (payroll_import_overrides), ngày Lễ hưởng lương (holiday_paid_days),
-- phụ cấp dự án PA 2a, ngoại lệ Giám đốc — đồng thời tích hợp đầy đủ chế độ Thai sản BHXH 2024.
CREATE OR REPLACE PROCEDURE public.sp_generate_monthly_payroll(
    IN p_period character varying,
    IN p_hr_user_id integer,
    IN p_employee_id integer DEFAULT NULL::integer
)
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
    -- Tham số Thai sản & BHXH (Luật BHXH 2024 & NĐ 161/2026/NĐ-CP)
    v_bhxh_ref_level NUMERIC(15, 2);
    v_lump_sum_mult NUMERIC(10, 4);
    v_recovery_rate NUMERIC(10, 4);
    v_ins_exempt_days NUMERIC(5, 2);
    v_default_payout_mode NUMERIC(5, 2);
    v_topup_mode NUMERIC(5, 2);
    v_topup_value NUMERIC(15, 4);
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

    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'BHXH_REFERENCE_LEVEL' AND is_active = TRUE), 2530000.0) INTO v_bhxh_ref_level;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MATERNITY_LUMP_SUM_MULTIPLIER' AND is_active = TRUE), 2.0) INTO v_lump_sum_mult;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MATERNITY_RECOVERY_DAILY_RATE' AND is_active = TRUE), 0.30) INTO v_recovery_rate;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'INSURANCE_EXEMPT_WORKING_DAYS' AND is_active = TRUE), 14.0) INTO v_ins_exempt_days;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MATERNITY_DEFAULT_PAYOUT_MODE' AND is_active = TRUE), 1.0) INTO v_default_payout_mode;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MATERNITY_COMPANY_TOPUP_MODE' AND is_active = TRUE), 0.0) INTO v_topup_mode;
    SELECT COALESCE((SELECT numeric_value FROM public.payroll_policy_settings WHERE setting_key = 'MATERNITY_COMPANY_TOPUP_VALUE' AND is_active = TRUE), 0.0) INTO v_topup_value;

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

    -- 4. KHỞI TẠO BẢN GHI KHUNG TRONG payrolls
    INSERT INTO payrolls (
        employee_id, store_id, salary_period, standard_working_days, daily_standard_hours,
        actual_working_days, actual_work_hours, paid_leave_days, holiday_paid_days, unpaid_leave_days,
        absent_days, unworked_hours,
        maternity_leave_days, maternity_calendar_days, maternity_bhxh_benefit, maternity_company_support,
        bhxh_payout_mode, is_insurance_exempt,
        contract_salary, total_earnings, total_allowances, total_bonuses,
        total_insurance, total_deductions, gross_income, net_salary,
        payment_status, created_by
    )
    SELECT
        s.employee_id, s.store_id, p_period, v_standard_days, s.emp_daily_hours,
        s.actual_working_days, s.work_hours, s.paid, s.holiday_paid, s.unpaid,
        -- Không đếm nhầm ngày nghỉ thai sản vào ngày vắng không phép
        GREATEST(0.0, s.missing_working_days - s.unpaid - s.mat_working_days) AS absent_days,
        ROUND(CASE
            WHEN s.director_default THEN 0.0
            WHEN s.has_attendance_override THEN s.missing_working_days * s.emp_daily_hours + s.late_early_minutes / 60.0
            ELSE GREATEST(0.0, (v_standard_days - s.paid - s.holiday_paid) * s.emp_daily_hours - s.work_hours)
        END, 2),
        s.mat_working_days,
        s.mat_calendar_days,
        0, 0,
        s.payout_mode,
        (s.mat_working_days >= v_ins_exempt_days) AS is_insurance_exempt,
        s.contract_salary, 0, 0, 0, 0, 0, 0, 0, 'DRAFT', p_hr_user_id
    FROM (
        SELECT
            e.employee_id, e.store_id,
            COALESCE(ov.unpaid_leave_days,
                     GREATEST(COALESCE(att.unpaid_leave_days, 0), COALESCE(lr.unpaid_days, 0))) AS unpaid,
            COALESCE(ov.paid_leave_days,
                     GREATEST(COALESCE(att.paid_leave_days, 0), COALESCE(lr.paid_days, 0)))     AS paid,
            public.fn_employee_holiday_paid_days(e.employee_id, p_period) AS holiday_paid,
            COALESCE(mat.maternity_working_days, 0.00) AS mat_working_days,
            COALESCE(mat.maternity_calendar_days, 0.00) AS mat_calendar_days,
            COALESCE(mat.payout_mode, CASE WHEN v_default_payout_mode = 2 THEN 'BHXH_DIRECT' ELSE 'COMPANY_ADVANCE' END) AS payout_mode,
            CASE
                WHEN pos.position_code = 'DIRECTOR'
                     AND ov.unpaid_leave_days IS NULL AND ov.paid_leave_days IS NULL
                     AND COALESCE(mat.maternity_working_days, 0) = 0 THEN
                    GREATEST(0.0, v_standard_days - public.fn_employee_holiday_paid_days(e.employee_id, p_period))
                WHEN ov.unpaid_leave_days IS NOT NULL OR ov.paid_leave_days IS NOT NULL THEN
                    GREATEST(0.0, v_standard_days - (
                        COALESCE(ov.unpaid_leave_days, GREATEST(COALESCE(att.unpaid_leave_days, 0), COALESCE(lr.unpaid_days, 0)))
                        + COALESCE(ov.paid_leave_days, GREATEST(COALESCE(att.paid_leave_days, 0), COALESCE(lr.paid_days, 0)))
                        + public.fn_employee_holiday_paid_days(e.employee_id, p_period)
                        + COALESCE(mat.maternity_working_days, 0)
                    ))
                ELSE
                    COALESCE(wk.worked_days, 0.0)
            END AS actual_working_days,
            CASE
                WHEN pos.position_code = 'DIRECTOR'
                     AND ov.unpaid_leave_days IS NULL AND ov.paid_leave_days IS NULL
                     AND COALESCE(mat.maternity_working_days, 0) = 0 THEN
                    0.0
                ELSE
                    COALESCE(
                        ov.unpaid_leave_days,
                        GREATEST(0.0, v_standard_days - (
                            COALESCE(wk.worked_days, 0.0)
                            + COALESCE(ov.paid_leave_days, GREATEST(COALESCE(att.paid_leave_days, 0), COALESCE(lr.paid_days, 0)))
                            + public.fn_employee_holiday_paid_days(e.employee_id, p_period)
                        ))
                    )
            END AS missing_working_days,
            public.fn_employee_daily_standard_hours(e.employee_id, p_period) AS emp_daily_hours,
            COALESCE(wk.work_hours, 0.0) AS work_hours,
            (pos.position_code = 'DIRECTOR'
             AND ov.unpaid_leave_days IS NULL AND ov.paid_leave_days IS NULL
             AND COALESCE(mat.maternity_working_days, 0) = 0) AS director_default,
            (ov.unpaid_leave_days IS NOT NULL OR ov.paid_leave_days IS NOT NULL) AS has_attendance_override,
            CASE
                WHEN pos.position_code = 'DIRECTOR'
                     AND ov.unpaid_leave_days IS NULL AND ov.paid_leave_days IS NULL
                     AND COALESCE(mat.maternity_working_days, 0) = 0 THEN 0.0
                ELSE COALESCE(att.total_late_early_minutes, 0)
            END AS late_early_minutes,
            c.basic_salary AS contract_salary
        FROM employees e
        JOIN positions pos ON pos.position_id = public.fn_payroll_position_at(e.employee_id, v_period_end)
        JOIN LATERAL public.fn_payroll_contract(e.employee_id, v_period_date, v_period_end) c ON TRUE
        LEFT JOIN public.payroll_import_overrides ov
               ON ov.salary_period = p_period AND ov.employee_id = e.employee_id
        LEFT JOIN LATERAL public.fn_employee_maternity_period_metrics(e.employee_id, p_period) mat ON TRUE
        LEFT JOIN (
            SELECT
                a.employee_id,
                -- Chỉ đếm ANNUAL_LEAVE vào phép có lương công ty trả; MATERNITY_LEAVE tách riêng
                COUNT(CASE WHEN a.status = 'ANNUAL_LEAVE'
                           AND EXTRACT(DOW FROM a.work_date) <> 0
                           AND NOT EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = a.work_date)
                      THEN 1 END)::NUMERIC AS paid_leave_days,
                COUNT(CASE WHEN a.status IN ('UNPAID_LEAVE', 'SICK_LEAVE')
                           AND EXTRACT(DOW FROM a.work_date) <> 0
                           AND NOT EXISTS (SELECT 1 FROM public.public_holidays h WHERE h.holiday_date = a.work_date)
                      THEN 1 END)::NUMERIC AS unpaid_leave_days,
                SUM((CASE WHEN a.late_minutes > v_late_tolerance THEN a.late_minutes ELSE 0 END) + COALESCE(a.early_minutes, 0)) AS total_late_early_minutes,
                SUM(CASE WHEN a.late_minutes > v_late_tolerance THEN v_late_penalty ELSE 0 END) AS total_late_penalty
            FROM attendances a
            WHERE TO_CHAR(a.work_date, 'YYYY-MM') = p_period
              AND (p_employee_id IS NULL OR a.employee_id = p_employee_id)
            GROUP BY a.employee_id
        ) att ON e.employee_id = att.employee_id
        LEFT JOIN (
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
            -- Loại THAI_SAN khỏi cả paid_days lẫn unpaid_days (xử lý qua nhánh thai sản riêng)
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
              AND lt.type_code <> 'THAI_SAN'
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

    -- 5. TÍNH TIỀN LÀM THÊM GIỜ (OT) — CHỈ TÍNH GIỜ ĐÃ ĐƯỢC HR DUYỆT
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

    -- 6. LƯƠNG HỢP ĐỒNG (EARNING)
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'CONTRACT_SALARY', 'Lương cơ bản theo hợp đồng lao động', 'EARNING',
           CONCAT('Mức lương quy định hợp đồng: ', p.contract_salary::BIGINT, ' đ | Đơn giá: ',
                  ROUND(p.contract_salary / v_standard_days, 0)::BIGINT, ' đ/ngày (Ca ', p.daily_standard_hours, 'h)'),
           p.contract_salary
    FROM payrolls p
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id);

    -- 7. KHẤU TRỪ LƯƠNG CƠ BẢN THEO GIỜ THIẾU
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT
        p.payroll_id,
        'BASE_SALARY_DEDUCTION',
        'Khấu trừ lương cơ bản dựa vào thời gian',
        'DEDUCTION',
        CASE
            WHEN EXISTS (
                SELECT 1 FROM public.payroll_import_overrides ov
                WHERE ov.salary_period = p_period
                  AND ov.employee_id = p.employee_id
                  AND (ov.unpaid_leave_days IS NOT NULL OR ov.paid_leave_days IS NOT NULL)
            ) THEN
                CONCAT('Khấu trừ theo dữ liệu Excel: thiếu ', p.unworked_hours, 'h × ',
                       ROUND(p.contract_salary / v_standard_days / p.daily_standard_hours, 0)::BIGINT, ' đ/giờ')
            ELSE
                CONCAT('Thiếu ', p.unworked_hours, 'h / chuẩn ', ROUND(v_standard_days * p.daily_standard_hours, 2),
                       'h (thực tế ', p.actual_work_hours, 'h',
                       CASE WHEN p.paid_leave_days > 0 THEN CONCAT(' + phép có lương ', p.paid_leave_days, ' ngày') ELSE '' END,
                       CASE WHEN p.holiday_paid_days > 0 THEN CONCAT(' + nghỉ Lễ ', p.holiday_paid_days, ' ngày') ELSE '' END,
                       CASE WHEN p.maternity_leave_days > 0 THEN CONCAT(' | thai sản BHXH ', p.maternity_leave_days, ' ngày làm') ELSE '' END,
                       ') × ', ROUND(p.contract_salary / v_standard_days / p.daily_standard_hours, 0)::BIGINT, ' đ/giờ')
        END,
        ROUND(p.unworked_hours * (p.contract_salary / v_standard_days / p.daily_standard_hours), 0)
    FROM payrolls p
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND ROUND(p.unworked_hours * (p.contract_salary / v_standard_days / p.daily_standard_hours), 0) > 0;

    -- 8. CÁC KHOẢN PHỤ CẤP (ALLOWANCE) — Tỷ lệ theo ngày công hưởng lương công ty khi nghỉ thai sản
    -- 8a. Phụ cấp chức vụ
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'POSITION_ALLOWANCE', 'Phụ cấp trách nhiệm chức vụ', 'ALLOWANCE',
           CASE
               WHEN p.maternity_leave_days > 0 THEN
                   CONCAT('Định mức ', pos.position_name, ' × tỷ lệ công CTy (',
                          (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days), '/', v_standard_days, ' ngày)')
               ELSE CONCAT('Định mức chức danh: ', pos.position_name)
           END,
           CASE
               WHEN p.maternity_leave_days > 0 THEN
                   ROUND(COALESCE(pos.position_allowance, 0) * LEAST(1.0, (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days) / v_standard_days), 0)
               ELSE COALESCE(pos.position_allowance, 0)
           END
    FROM payrolls p
    JOIN employees e ON p.employee_id = e.employee_id
    JOIN positions pos ON pos.position_id = public.fn_payroll_position_at(e.employee_id, v_period_end)
    LEFT JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(mat.is_full_month, FALSE) = FALSE
      AND (CASE
               WHEN p.maternity_leave_days > 0 THEN
                   ROUND(COALESCE(pos.position_allowance, 0) * LEAST(1.0, (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days) / v_standard_days), 0)
               ELSE COALESCE(pos.position_allowance, 0)
           END) > 0;

    -- 8b. Phụ cấp thâm niên
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'SENIORITY_ALLOWANCE', 'Phụ cấp thâm niên công tác', 'ALLOWANCE',
           CONCAT(
               CASE
                   WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 5 THEN CONCAT('Thâm niên ≥ 5 năm: ', v_seniority_5y::BIGINT, ' đ')
                   WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 3 THEN CONCAT('Thâm niên ≥ 3 năm: ', v_seniority_3y::BIGINT, ' đ')
                   WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 1 THEN CONCAT('Thâm niên ≥ 1 năm: ', v_seniority_1y::BIGINT, ' đ')
                   ELSE 'Dưới 1 năm công tác'
               END,
               CASE
                   WHEN p.maternity_leave_days > 0 THEN
                       CONCAT(' × (', (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days), '/', v_standard_days, ' ngày)')
                   ELSE ''
               END
           ),
           ROUND(
               (CASE
                   WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 5 THEN v_seniority_5y
                   WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 3 THEN v_seniority_3y
                   WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 1 THEN v_seniority_1y
                   ELSE 0
               END)
               * (CASE
                   WHEN p.maternity_leave_days > 0 THEN LEAST(1.0, (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days) / v_standard_days)
                   ELSE 1.0
               END), 0)
    FROM payrolls p
    JOIN employees e ON p.employee_id = e.employee_id
    LEFT JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(mat.is_full_month, FALSE) = FALSE
      AND (CASE
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 5 THEN v_seniority_5y
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 3 THEN v_seniority_3y
               WHEN EXTRACT(YEAR FROM age(v_period_date, e.join_date)) >= 1 THEN v_seniority_1y
               ELSE 0
           END) > 0
      AND (p.maternity_leave_days = 0 OR (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days) > 0);

    -- 8c. Phụ cấp dự án (PA 2a: Bậc 0% / 50% / 100%)
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id,
           'PROJECT_ALLOWANCE',
           'Phụ cấp tham gia dự án & chiến dịch',
           'ALLOWANCE',
           LEFT(pm.formula_summary, 255),
           pm.total_prj_allowance
    FROM payrolls p
    LEFT JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    JOIN (
        SELECT
            calc.employee_id,
            SUM(calc.earned_amount) AS total_prj_allowance,
            STRING_AGG(
                CONCAT(
                    calc.project_code, ' (',
                    calc.active_days, '/', calc.month_days, ' ngày: ',
                    TO_CHAR(calc.eff_start, 'DD/MM'), '–', TO_CHAR(calc.eff_end, 'DD/MM'),
                    ' → ', calc.tier_pct, '%: ',
                    REPLACE(TO_CHAR(calc.earned_amount, 'FM999,999,999,999'), ',', '.'), ' đ)'
                ),
                ' + ' ORDER BY calc.project_code
            ) AS formula_summary
        FROM (
            SELECT
                base.employee_id,
                base.project_code,
                base.eff_start,
                base.eff_end,
                base.active_days,
                base.month_days,
                CASE
                    WHEN base.active_days = base.month_days THEN 100
                    WHEN base.active_days * 2 >= base.month_days THEN 50
                    ELSE 0
                END AS tier_pct,
                CASE
                    WHEN base.active_days = base.month_days THEN base.monthly_allowance
                    WHEN base.active_days * 2 >= base.month_days THEN ROUND(base.monthly_allowance * 0.5, 0)
                    ELSE 0
                END AS earned_amount
            FROM (
                SELECT
                    pm_inner.employee_id,
                    prj.project_code,
                    GREATEST(v_period_date, COALESCE(prj.start_date, v_period_date), COALESCE(pm_inner.joined_date, v_period_date)) AS eff_start,
                    LEAST(v_period_end, COALESCE(prj.end_date, v_period_end), COALESCE(pm_inner.left_date, v_period_end)) AS eff_end,
                    ((LEAST(v_period_end, COALESCE(prj.end_date, v_period_end), COALESCE(pm_inner.left_date, v_period_end))
                      - GREATEST(v_period_date, COALESCE(prj.start_date, v_period_date), COALESCE(pm_inner.joined_date, v_period_date))) + 1) AS active_days,
                    ((v_period_end - v_period_date) + 1) AS month_days,
                    COALESCE(NULLIF(pm_inner.project_allowance, 0), pra.allowance_amount, 0) AS monthly_allowance
                FROM project_members pm_inner
                JOIN projects prj ON pm_inner.project_id = prj.project_id
                LEFT JOIN project_role_allowances pra
                       ON pm_inner.project_id = pra.project_id AND pm_inner.project_role = pra.role_code
                WHERE prj.status IN ('IN_PROGRESS', 'ACTIVE', 'COMPLETED')
                  AND GREATEST(v_period_date, COALESCE(prj.start_date, v_period_date), COALESCE(pm_inner.joined_date, v_period_date))
                      <= LEAST(v_period_end, COALESCE(prj.end_date, v_period_end), COALESCE(pm_inner.left_date, v_period_end))
            ) base
        ) calc
        WHERE calc.earned_amount > 0
        GROUP BY calc.employee_id
    ) pm ON p.employee_id = pm.employee_id
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(mat.is_full_month, FALSE) = FALSE
      AND pm.total_prj_allowance > 0;

    -- 8d. Phụ cấp cơm trưa & xăng xe
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'MEAL_ALLOWANCE', 'Phụ cấp cơm trưa & xăng xe', 'ALLOWANCE',
           CASE
               WHEN p.maternity_leave_days > 0 THEN
                   CONCAT('Phúc lợi cố định × tỷ lệ công CTy (',
                          (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days), '/', v_standard_days, ' ngày)')
               ELSE 'Chế độ phúc lợi cố định toàn chuỗi'
           END,
           CASE
               WHEN p.maternity_leave_days > 0 THEN
                   ROUND(v_meal_allowance * LEAST(1.0, (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days) / v_standard_days), 0)
               ELSE v_meal_allowance
           END
    FROM payrolls p
    LEFT JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND COALESCE(mat.is_full_month, FALSE) = FALSE
      AND v_meal_allowance > 0
      AND (p.maternity_leave_days = 0 OR (p.actual_working_days + p.paid_leave_days + p.holiday_paid_days) > 0);

    -- 9. CÁC KHOẢN THƯỞNG (BONUS)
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
    JOIN positions pos ON pos.position_id = public.fn_payroll_position_at(e.employee_id, v_period_end)
    JOIN payroll_period_bonuses ppb ON ppb.salary_period = p_period AND ppb.is_active = TRUE
    LEFT JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND (COALESCE(mat.is_full_month, FALSE) = FALSE OR COALESCE(ppb.apply_to_maternity, TRUE) = TRUE);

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
    -- Theo Điều 33 Luật BHXH 2024 & Điểm b Khoản 1 Điều 1 Luật BHYT 51/2024/QH15:
    -- Miễn đóng khi nghỉ thai sản >= v_ins_exempt_days (14 ngày làm việc/tháng).
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'BHXH', CONCAT('Bảo hiểm Xã hội (BHXH ', ROUND(v_bhxh_rate * 100, 2), '%)'), 'DEDUCTION',
           CONCAT(ROUND(v_bhxh_rate * 100, 2), '% * Lương đóng bảo hiểm'),
           ROUND(COALESCE(c.insurance_salary, c.basic_salary, 5000000) * v_bhxh_rate, 0)
    FROM payrolls p LEFT JOIN LATERAL public.fn_payroll_contract(p.employee_id, v_period_date, v_period_end) c ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND p.is_insurance_exempt = FALSE
      AND v_bhxh_rate > 0;

    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'BHYT', CONCAT('Bảo hiểm Y tế (BHYT ', ROUND(v_bhyt_rate * 100, 2), '%)'), 'DEDUCTION',
           CONCAT(ROUND(v_bhyt_rate * 100, 2), '% * Lương đóng bảo hiểm'),
           ROUND(COALESCE(c.insurance_salary, c.basic_salary, 5000000) * v_bhyt_rate, 0)
    FROM payrolls p LEFT JOIN LATERAL public.fn_payroll_contract(p.employee_id, v_period_date, v_period_end) c ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND p.is_insurance_exempt = FALSE
      AND v_bhyt_rate > 0;

    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount)
    SELECT p.payroll_id, 'BHTN', CONCAT('Bảo hiểm Thất nghiệp (BHTN ', ROUND(v_bhtn_rate * 100, 2), '%)'), 'DEDUCTION',
           CONCAT(ROUND(v_bhtn_rate * 100, 2), '% * Lương đóng bảo hiểm'),
           ROUND(COALESCE(c.insurance_salary, c.basic_salary, 5000000) * v_bhtn_rate, 0)
    FROM payrolls p LEFT JOIN LATERAL public.fn_payroll_contract(p.employee_id, v_period_date, v_period_end) c ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND p.is_insurance_exempt = FALSE
      AND v_bhtn_rate > 0;

    -- 10B. CHẾ ĐỘ THAI SẢN CĂN CỨ BHXH (LUẬT BHXH 2024 — MIỄN THUẾ TNCN THEO TT 111/2013)
    -- 10B.1. Trợ cấp thai sản theo tháng / ngày (Điều 59 Luật BHXH 2024)
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount, notes)
    SELECT
        p.payroll_id,
        'MATERNITY_BHXH_MONTHLY',
        CASE mat.benefit_category
            WHEN 'PATERNITY_MALE' THEN 'Trợ cấp BHXH lao động nam khi vợ sinh (Đ.53.2)'
            WHEN 'PRENATAL_CHECKUP' THEN 'Trợ cấp BHXH khám thai (Đ.51)'
            WHEN 'MISCARRIAGE_STILLBIRTH' THEN 'Trợ cấp BHXH sảy thai / thai lưu (Đ.52)'
            WHEN 'ADOPTION_UNDER_6M' THEN 'Trợ cấp BHXH nhận nuôi con nuôi (Đ.50.1.đ)'
            WHEN 'CONTRACEPTION' THEN 'Trợ cấp BHXH biện pháp tránh thai (Đ.57)'
            ELSE 'Trợ cấp thai sản BHXH hằng tháng (Đ.59)'
        END,
        'BHXH_BENEFIT',
        LEFT(CASE
            WHEN mat.benefit_category IN ('PATERNITY_MALE', 'PRENATAL_CHECKUP') THEN
                CONCAT('Đ.59.2 Luật BHXH 2024: MBQTL_6T ', mat.avg_insurance_salary_6m::BIGINT,
                       ' đ ÷ 24 ngày × ', mat.maternity_working_days, ' ngày làm việc')
            WHEN mat.is_full_month THEN
                CONCAT('Đ.59.1 Luật BHXH 2024: 100% MBQTL_6T = ', mat.avg_insurance_salary_6m::BIGINT,
                       ' đ/tháng (', CASE WHEN mat.payout_mode = 'COMPANY_ADVANCE' THEN 'CTy chi hộ' ELSE 'BHXH trả thẳng' END, ')')
            ELSE
                CONCAT('Đ.59.3 Luật BHXH 2024: MBQTL_6T ', mat.avg_insurance_salary_6m::BIGINT,
                       ' đ ÷ 30 ngày × ', mat.benefit_calendar_days, ' ngày lịch (',
                       CASE WHEN mat.payout_mode = 'COMPANY_ADVANCE' THEN 'CTy chi hộ' ELSE 'BHXH trả thẳng' END, ')')
        END, 255),
        CASE
            WHEN mat.benefit_category IN ('PATERNITY_MALE', 'PRENATAL_CHECKUP') THEN
                ROUND((mat.avg_insurance_salary_6m / 24.0) * mat.maternity_working_days, 0)
            WHEN mat.is_full_month THEN
                ROUND(mat.avg_insurance_salary_6m, 0)
            WHEN mat.is_final_month AND EXISTS (
                SELECT 1 FROM public.payrolls pp
                JOIN public.payroll_details pd ON pd.payroll_id = pp.payroll_id
                WHERE pp.employee_id = p.employee_id
                  AND pp.salary_period < p_period
                  AND pd.item_code = 'MATERNITY_BHXH_MONTHLY'
                  AND TO_DATE(pp.salary_period || '-01', 'YYYY-MM-DD') >= (
                      SELECT date_trunc('month', lr2.start_date)::DATE
                      FROM public.leave_requests lr2 WHERE lr2.request_id = mat.leave_request_id
                  )
            ) THEN
                GREATEST(0, ROUND(mat.total_case_months * mat.avg_insurance_salary_6m, 0) - COALESCE((
                    SELECT SUM(pd.amount)
                    FROM public.payrolls pp
                    JOIN public.payroll_details pd ON pd.payroll_id = pp.payroll_id
                    WHERE pp.employee_id = p.employee_id
                      AND pp.salary_period < p_period
                      AND pd.item_code = 'MATERNITY_BHXH_MONTHLY'
                      AND TO_DATE(pp.salary_period || '-01', 'YYYY-MM-DD') >= (
                          SELECT date_trunc('month', lr2.start_date)::DATE
                          FROM public.leave_requests lr2 WHERE lr2.request_id = mat.leave_request_id
                      )
                ), 0))
            ELSE
                ROUND((mat.avg_insurance_salary_6m / 30.0) * mat.benefit_calendar_days, 0)
        END,
        'Miễn thuế TNCN (Điểm b K.2 Đ.2 TT 111/2013/TT-BTC)'
    FROM payrolls p
    JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND mat.is_eligible_bhxh = TRUE
      AND mat.avg_insurance_salary_6m > 0
      AND mat.benefit_category <> 'POSTPARTUM_RECOVERY';

    -- 10B.2. Trợ cấp dưỡng sức, phục hồi sức khỏe sau thai sản (Điều 60 Luật BHXH 2024)
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount, notes)
    SELECT
        p.payroll_id,
        'MATERNITY_BHXH_RECOVERY',
        'Trợ cấp dưỡng sức sau thai sản (Đ.60)',
        'BHXH_BENEFIT',
        CONCAT('Đ.60 Luật BHXH 2024: ', v_bhxh_ref_level::BIGINT, ' đ × ', ROUND(v_recovery_rate * 100, 0), '% × ', mat.benefit_calendar_days, ' ngày'),
        ROUND(v_bhxh_ref_level * v_recovery_rate * mat.benefit_calendar_days, 0),
        'Miễn thuế TNCN (Điểm b K.2 Đ.2 TT 111/2013/TT-BTC)'
    FROM payrolls p
    JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND mat.is_eligible_bhxh = TRUE
      AND mat.benefit_category = 'POSTPARTUM_RECOVERY';

    -- 10B.3. Trợ cấp một lần khi sinh con / nhận nuôi con nuôi (Điều 58 Luật BHXH 2024)
    -- Kỳ < 2026-07 áp mức tham chiếu cũ 2.340.000 đ (NĐ 73/2024/NĐ-CP);
    -- Kỳ >= 2026-07 áp mức tham chiếu mới v_bhxh_ref_level = 2.530.000 đ (NĐ 161/2026/NĐ-CP).
    INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount, notes)
    SELECT
        p.payroll_id,
        'MATERNITY_BHXH_LUMP_SUM',
        'Trợ cấp BHXH một lần khi sinh con (Đ.58)',
        'BHXH_BENEFIT',
        CONCAT('Đ.58 Luật BHXH 2024 & ',
               CASE WHEN p_period < '2026-07' THEN 'NĐ 73/2024' ELSE 'NĐ 161/2026' END,
               ': ', v_lump_sum_mult, ' × ',
               (CASE WHEN p_period < '2026-07' THEN 2340000.0 ELSE v_bhxh_ref_level END)::BIGINT,
               ' đ × ', mat.children_count, ' con'),
        ROUND((CASE WHEN p_period < '2026-07' THEN 2340000.0 ELSE v_bhxh_ref_level END) * v_lump_sum_mult * mat.children_count, 0),
        'Miễn thuế TNCN (Điểm b K.2 Đ.2 TT 111/2013/TT-BTC)'
    FROM payrolls p
    JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
      AND mat.lump_sum_due = TRUE;

    -- 10B.4. Chính sách phúc lợi hỗ trợ thêm tự nguyện của Công ty (tùy chọn cấu hình)
    IF v_topup_mode IN (1, 2, 3) THEN
        INSERT INTO payroll_details (payroll_id, item_code, item_name, item_type, calculation_formula, amount, notes)
        SELECT
            p.payroll_id,
            'MATERNITY_COMPANY_SUPPORT',
            'Hỗ trợ thêm thai sản (Chính sách Công ty)',
            'ALLOWANCE',
            CASE v_topup_mode
                WHEN 1 THEN CONCAT('GAP_FILL: Bù chênh lệch (', p.contract_salary::BIGINT, ' - ', mat.avg_insurance_salary_6m::BIGINT, ') × tỷ lệ nghỉ TS')
                WHEN 2 THEN CONCAT('Hỗ trợ ', v_topup_value, '% Lương HĐ × tỷ lệ nghỉ TS')
                ELSE CONCAT('Hỗ trợ cố định ', v_topup_value::BIGINT, ' đ/tháng × tỷ lệ nghỉ TS')
            END,
            ROUND(CASE v_topup_mode
                WHEN 1 THEN GREATEST(0, p.contract_salary - mat.avg_insurance_salary_6m)
                    * CASE WHEN mat.is_full_month THEN 1.0 ELSE LEAST(1.0, p.maternity_leave_days / v_standard_days) END
                WHEN 2 THEN p.contract_salary * (v_topup_value / 100.0)
                    * CASE WHEN mat.is_full_month THEN 1.0 ELSE LEAST(1.0, p.maternity_leave_days / v_standard_days) END
                ELSE v_topup_value
                    * CASE WHEN mat.is_full_month THEN 1.0 ELSE LEAST(1.0, p.maternity_leave_days / v_standard_days) END
            END, 0),
            'Phúc lợi doanh nghiệp tự nguyện (tính vào TCOW)'
        FROM payrolls p
        JOIN LATERAL public.fn_employee_maternity_period_metrics(p.employee_id, p_period) mat ON TRUE
        WHERE p.salary_period = p_period
          AND (p_employee_id IS NULL OR p.employee_id = p_employee_id)
          AND p.maternity_leave_days > 0
          AND ROUND(CASE v_topup_mode
                WHEN 1 THEN GREATEST(0, p.contract_salary - mat.avg_insurance_salary_6m)
                    * CASE WHEN mat.is_full_month THEN 1.0 ELSE LEAST(1.0, p.maternity_leave_days / v_standard_days) END
                WHEN 2 THEN p.contract_salary * (v_topup_value / 100.0)
                    * CASE WHEN mat.is_full_month THEN 1.0 ELSE LEAST(1.0, p.maternity_leave_days / v_standard_days) END
                ELSE v_topup_value
                    * CASE WHEN mat.is_full_month THEN 1.0 ELSE LEAST(1.0, p.maternity_leave_days / v_standard_days) END
            END, 0) > 0;
    END IF;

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
    -- gross_income = chỉ thu nhập từ Công ty (để tách bạch thuế TNCN & TCOW).
    -- net_salary = cộng thêm maternity_bhxh_benefit khi bhxh_payout_mode = 'COMPANY_ADVANCE'.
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
        maternity_bhxh_benefit = COALESCE((
            SELECT SUM(amount) FROM payroll_details
            WHERE payroll_id = p.payroll_id AND item_type = 'BHXH_BENEFIT'
        ), 0),
        maternity_company_support = COALESCE((
            SELECT SUM(amount) FROM payroll_details
            WHERE payroll_id = p.payroll_id AND item_code = 'MATERNITY_COMPANY_SUPPORT'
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
            + CASE
                WHEN p.bhxh_payout_mode = 'COMPANY_ADVANCE' THEN COALESCE((
                    SELECT SUM(amount) FROM payroll_details
                    WHERE payroll_id = p.payroll_id AND item_type = 'BHXH_BENEFIT'
                ), 0)
                ELSE 0
              END
        ),
        updated_at = clock_timestamp()
    WHERE p.salary_period = p_period
      AND (p_employee_id IS NULL OR p.employee_id = p_employee_id);
END;
$procedure$;
