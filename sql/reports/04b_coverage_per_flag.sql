-- =====================================================================
-- Report 4b: COVERAGE PER-FLAG BREAKDOWN — Ethiopian Market Price Monitor
-- Companion to 04_coverage_group_rule.sql. Run only when the analyst
-- selects MORE THAN ONE source flag: it gives the qualifying-month
-- count for each flag separately ("give the count for each flag").
-- Parameters: same as report 4 (flags[] may contain several values).
-- =====================================================================
WITH hits AS (
    SELECT market_id, price_flag, date_trunc('month', obs_date) AS m
    FROM price_observation
    WHERE commodity_id = %(commodity_id)s
      AND unit         = %(unit)s
      AND price_type   = %(price_type)s
      AND currency     = %(currency)s
      AND price_flag   = ANY(%(flags)s)
      AND date_trunc('month', obs_date)
          BETWEEN date_trunc('month', %(start)s::date)
              AND date_trunc('month', %(end)s::date)
)
SELECT  mk.market_id,
        mk.market_name,
        h.price_flag,
        count(DISTINCT h.m) AS months_with_this_flag
FROM market mk
JOIN hits h ON h.market_id = mk.market_id
WHERE (%(admin1)s::text IS NULL OR mk.admin1 = %(admin1)s::text)
GROUP BY mk.market_id, mk.market_name, h.price_flag
ORDER BY mk.market_name, h.price_flag;
