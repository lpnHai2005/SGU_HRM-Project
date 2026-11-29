BEGIN;

ALTER TABLE public.promotion_requests
    ADD COLUMN IF NOT EXISTS appointment_date date,
    DROP CONSTRAINT IF EXISTS chk_promotion_appointment_date,
    ADD CONSTRAINT chk_promotion_appointment_date
        CHECK (appointment_date IS NULL OR (
            request_type = 'PROMOTION'
            AND effective_date = (date_trunc('month', appointment_date::timestamp) + interval '1 month')::date
        ));

COMMENT ON COLUMN public.promotion_requests.appointment_date IS
    'Ngày đổi chức vụ và quyền. NULL dùng effective_date cho cả hồ sơ và lương.';

CREATE OR REPLACE FUNCTION public.fn_contract_effective_terms(p_contract_id integer, p_on date)
RETURNS TABLE (position_id integer, department_id integer, store_id integer, basic_salary numeric, insurance_salary numeric)
LANGUAGE sql STABLE
AS $fn$
    WITH applicable AS (
        SELECT a.*, COALESCE(r.appointment_date, a.effective_date) AS org_effective_date
        FROM public.contract_amendments a
        LEFT JOIN public.promotion_requests r ON r.request_id = a.promotion_request_id
        WHERE a.contract_id = p_contract_id AND a.status = 'ACTIVE'
          AND COALESCE(r.appointment_date, a.effective_date) <= p_on
          AND (r.appointment_date IS NULL OR r.status = 'APPLIED')
    )
    SELECT
        COALESCE((SELECT a.position_id FROM applicable a WHERE a.position_id IS NOT NULL
                  ORDER BY a.org_effective_date DESC, a.amendment_id DESC LIMIT 1), c.position_id),
        COALESCE((SELECT a.department_id FROM applicable a WHERE a.department_id IS NOT NULL
                  ORDER BY a.org_effective_date DESC, a.amendment_id DESC LIMIT 1), c.department_id),
        (SELECT a.store_id FROM applicable a WHERE a.store_id IS NOT NULL
         ORDER BY a.org_effective_date DESC, a.amendment_id DESC LIMIT 1),
        COALESCE((SELECT a.basic_salary FROM applicable a WHERE a.effective_date <= p_on AND a.basic_salary IS NOT NULL
                  ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1), c.basic_salary),
        COALESCE((SELECT a.insurance_salary FROM applicable a WHERE a.effective_date <= p_on AND a.insurance_salary IS NOT NULL
                  ORDER BY a.effective_date DESC, a.amendment_id DESC LIMIT 1), c.insurance_salary)
    FROM public.contracts c
    WHERE c.contract_id = p_contract_id;
$fn$;

CREATE OR REPLACE FUNCTION public.fn_payroll_position_at(p_employee_id integer, p_on date)
RETURNS integer
LANGUAGE sql STABLE
AS $fn$
    SELECT COALESCE(
        (SELECT h.old_position_id
           FROM public.position_histories h
           JOIN public.promotion_requests r ON r.request_id = h.promotion_request_id
          WHERE h.employee_id = p_employee_id AND r.status = 'APPLIED'
            AND r.appointment_date <= p_on AND r.effective_date > p_on
          ORDER BY h.effective_date, h.history_id
          LIMIT 1),
        public.fn_employee_position_at(p_employee_id, p_on)
    );
$fn$;

REVOKE ALL ON FUNCTION public.fn_payroll_position_at(integer, date) FROM PUBLIC, anon, authenticated;

-- Preserve the installed payroll procedure and change only its three position lookups.
DO $migration$
DECLARE
    old_call constant text := 'public.fn_employee_position_at(e.employee_id, v_period_end)';
    new_call constant text := 'public.fn_payroll_position_at(e.employee_id, v_period_end)';
    procedure_sql text := pg_get_functiondef('public.sp_generate_monthly_payroll(character varying,integer,integer)'::regprocedure);
BEGIN
    IF (length(procedure_sql) - length(replace(procedure_sql, old_call, ''))) / length(old_call) = 3 THEN
        EXECUTE replace(procedure_sql, old_call, new_call);
    ELSIF (length(procedure_sql) - length(replace(procedure_sql, new_call, ''))) / length(new_call) <> 3
          OR strpos(procedure_sql, old_call) > 0 THEN
        RAISE EXCEPTION 'Expected three position lookups in sp_generate_monthly_payroll';
    END IF;
END;
$migration$;

COMMIT;
