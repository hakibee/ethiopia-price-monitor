-- =====================================================================
-- 03_views_triggers.sql — Ethiopian Market Price Monitor
-- Run after 01_schema.sql, as the database owner (SET ROLE monitor_owner
-- is applied by the setup script). Creates:
--   * v_price_month         — reporting view (1 inch above the raw table)
--   * mv_monthly_summary    — materialized monthly summaries per series
--   * refresh_monthly_summary() — SECURITY DEFINER refresher for importer
--   * audit trigger          — writes case_audit on FILED and RESOLVED
-- =====================================================================

-- ---------------------------------------------------------------------
-- Reporting view: price observations lifted to month granularity and
-- joined with market/commodity names. All four reports read from this
-- view; user inputs never touch raw string concatenation (bound
-- parameters in the application layer).
-- ---------------------------------------------------------------------
CREATE VIEW v_price_month AS
SELECT p.price_id,
       p.market_id,
       m.market_name,
       m.admin1,
       m.admin2,
       p.commodity_id,
       c.commodity_name,
       c.category,
       p.unit,
       date_trunc('month', p.obs_date)::date AS month,
       p.obs_date,
       p.price,
       p.usd_price,
       p.price_flag,
       p.price_type,
       p.currency,
       p.batch_id
FROM price_observation p
JOIN market    m USING (market_id)
JOIN commodity c USING (commodity_id);

-- ---------------------------------------------------------------------
-- Materialized view: monthly summary of every series
-- (commodity + unit + price type + currency). Refreshed by the importer
-- after every import run. Unique index enables REFRESH CONCURRENTLY.
-- ---------------------------------------------------------------------
CREATE MATERIALIZED VIEW mv_monthly_summary AS
SELECT market_id,
       market_name,
       commodity_id,
       commodity_name,
       unit,
       price_type,
       currency,
       month,
       count(*)                       AS n_obs,
       round(avg(price), 2)           AS avg_price,
       min(price)                     AS min_price,
       max(price)                     AS max_price,
       string_agg(DISTINCT price_flag, ',' ORDER BY price_flag) AS price_flags
FROM v_price_month
GROUP BY market_id, market_name, commodity_id, commodity_name,
         unit, price_type, currency, month;

CREATE UNIQUE INDEX uq_mv_monthly_summary
    ON mv_monthly_summary (market_id, commodity_id, unit, price_type, currency, month);

CREATE OR REPLACE FUNCTION refresh_monthly_summary()
RETURNS void
LANGUAGE SQL
SECURITY DEFINER                    -- runs as monitor_owner, not the caller
SET search_path = public
AS $$
    REFRESH MATERIALIZED VIEW public.mv_monthly_summary;
    ANALYZE public.price_observation;   -- fresh planner statistics after each load
$$;

-- ---------------------------------------------------------------------
-- Audit trigger: every case filing and every resolution (even one made
-- outside the application with plain SQL) lands in case_audit inside
-- the same transaction as the change itself.
-- ---------------------------------------------------------------------
CREATE OR REPLACE FUNCTION tg_case_audit_fn()
RETURNS trigger
LANGUAGE plpgsql
SECURITY DEFINER                    -- writes case_audit even when the
SET search_path = public            -- caller has no direct grants on it
AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        INSERT INTO case_audit (case_id, action, actor, detail)
        VALUES (NEW.case_id, 'FILED', NEW.filed_by,
                format('priority=%s; reason=%s', NEW.priority, NEW.filed_reason));
        RETURN NEW;
    ELSIF TG_OP = 'UPDATE' THEN
        IF OLD.status = 'open' AND NEW.status = 'resolved' THEN
            INSERT INTO case_audit (case_id, action, actor, detail)
            VALUES (NEW.case_id, 'RESOLVED', NEW.resolved_by,
                    format('decision=%s; reason=%s', NEW.decision, NEW.decision_reason));
        END IF;
        RETURN NEW;
    END IF;
    RETURN NULL;
END;
$$;

CREATE TRIGGER trg_case_audit_filed
    AFTER INSERT ON review_case
    FOR EACH ROW EXECUTE FUNCTION tg_case_audit_fn();

CREATE TRIGGER trg_case_audit_resolved
    AFTER UPDATE ON review_case
    FOR EACH ROW EXECUTE FUNCTION tg_case_audit_fn();
