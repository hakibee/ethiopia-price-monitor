-- =====================================================================
-- 02_roles.sql — Ethiopian Market Price Monitor
-- Run as a superuser AFTER 01_schema.sql and 03_views_triggers.sql.
-- Three least-privilege application roles; credentials (passwords) are
-- assigned at install time via ALTER ROLE ... PASSWORD and are kept
-- OUTSIDE the repository (environment / secrets store).
--
--   app_analyst   : read reports and case status, cannot write anything
--   app_reviewer  : queue + file and resolve cases, cannot touch prices
--                   or existing audit records
--   app_importer  : load course snapshot files + refresh monthly summary,
--                   cannot file or resolve review cases
-- =====================================================================

GRANT USAGE ON SCHEMA public TO app_analyst, app_reviewer, app_importer;

-- ----- analyst: read-only over reports, directory and case status -----
GRANT SELECT ON
    market, commodity, price_observation, review_case, case_audit,
    import_batch, app_user, v_price_month, mv_monthly_summary
    TO app_analyst;

-- ----- reviewer: everything the analyst can read, plus case handling -----
GRANT SELECT ON
    market, commodity, price_observation, review_case, case_audit,
    import_batch, app_user, v_price_month, mv_monthly_summary
    TO app_reviewer;
GRANT INSERT ON review_case TO app_reviewer;
-- column-level grant: a reviewer can move a case through the workflow
-- but can never rewrite who filed it or when
GRANT UPDATE (status, priority, decision, decision_reason, resolved_by, resolved_at)
    ON review_case TO app_reviewer;
GRANT USAGE, SELECT ON SEQUENCE review_case_case_id_seq TO app_reviewer;
-- No INSERT/UPDATE/DELETE on case_audit: audit rows are written only by
-- the SECURITY DEFINER trigger, so reviewers cannot forge or change them.

-- ----- importer: load the snapshot, refresh the materialized view -----
GRANT SELECT, INSERT ON market, commodity TO app_importer;
GRANT SELECT, INSERT ON price_observation TO app_importer;
GRANT USAGE, SELECT ON SEQUENCE price_observation_price_id_seq TO app_importer;
GRANT SELECT, INSERT, UPDATE ON import_batch TO app_importer;
GRANT USAGE, SELECT ON SEQUENCE import_batch_batch_id_seq TO app_importer;
GRANT EXECUTE ON FUNCTION refresh_monthly_summary() TO app_importer;
-- importer can neither read the queue nor open/resolve cases:
REVOKE SELECT ON review_case FROM app_importer;

-- ----- hard denials (defence in depth; these are not granted anyway) -----
REVOKE UPDATE, DELETE, TRUNCATE ON price_observation
    FROM app_analyst, app_reviewer, app_importer;
REVOKE UPDATE, DELETE, TRUNCATE ON case_audit
    FROM app_analyst, app_reviewer, app_importer;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON case_audit
    FROM app_analyst, app_importer;
