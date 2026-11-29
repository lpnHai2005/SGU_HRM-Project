BEGIN;

ALTER TABLE public.promotion_requests
    DROP CONSTRAINT IF EXISTS promotion_requests_effective_date_check,
    ADD CONSTRAINT promotion_requests_effective_date_check
        CHECK (request_type = 'TRANSFER' OR EXTRACT(DAY FROM effective_date) = 1);

ALTER TABLE public.contract_amendments
    DROP CONSTRAINT IF EXISTS contract_amendments_effective_date_check,
    ADD CONSTRAINT contract_amendments_effective_date_check
        CHECK (EXTRACT(DAY FROM effective_date) = 1 OR (
            promotion_request_id IS NOT NULL AND position_id IS NULL
            AND basic_salary IS NULL AND insurance_salary IS NULL
        ));

COMMIT;
