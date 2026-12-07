BEGIN;

-- Match the time zone used to serialize the timestamps in existing signatures.
ALTER FUNCTION public.ot_reconciliation_source_signature(BIGINT)
    SET TimeZone TO 'Asia/Ho_Chi_Minh';

COMMIT;
