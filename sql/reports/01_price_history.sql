-- =====================================================================
-- Report 1: PRICE HISTORY — Ethiopian Market Price Monitor (Section B Group 2)
-- Every calendar month of the selected range for ONE market, including
-- months with a missing price. Missing price = no qualifying
-- observation; a missing price is never a zero.
-- The month axis is generated with a RECURSIVE CTE.
--
-- Parameters (bound by the application, never string-concatenated):
--   market_id, commodity_id, unit, price_type, currency, flags[], start, end
-- Source price flags included: whatever the analyst selects
--   (group assignment default: {actual}).
-- =====================================================================
WITH RECURSIVE months(m) AS (
    SELECT date_trunc('month', %(start)s::date)
    UNION ALL
    SELECT (m + INTERVAL '1 month')
    FROM months
    WHERE m < date_trunc('month', %(end)s::date)
)
SELECT  months.m::date                       AS month,
        p.price                              AS price_etb,
        p.usd_price,
        p.price_flag,
        p.price_type,
        p.currency,
        (p.price_id IS NOT NULL)             AS has_qualifying_price
FROM months
LEFT JOIN price_observation p
       ON date_trunc('month', p.obs_date) = months.m
      AND p.market_id    = %(market_id)s
      AND p.commodity_id = %(commodity_id)s
      AND p.unit         = %(unit)s
      AND p.price_type   = %(price_type)s
      AND p.currency     = %(currency)s
      AND p.price_flag   = ANY(%(flags)s)
ORDER BY months.m;
