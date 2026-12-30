-- =====================================================================
-- Report 4: COVERAGE + GROUP RULE — Ethiopian Market Price Monitor (Section B Group 2)
-- For EACH market of the selected administrative area: the number of
-- DISTINCT months with a qualifying price. Markets with ZERO
-- qualifying months also appear (LEFT JOIN from the market directory).
-- When the selection includes more than one source flag, the
-- application additionally runs 04b below for the per-flag counts.
--
-- GROUP RULE (Section B, Group 2), attached to this report:
--   "Rank the two markets by the number of months with a qualifying
--    price. Give equal counts the same rank."
-- Implemented with RANK() OVER (ORDER BY qualifying_months DESC):
-- equal counts share the same rank, a strictly lower count receives a
-- rank with a gap (standard competition ranking).
--
-- Parameters: commodity_id, unit, price_type, currency, flags[],
--             start, end, admin1 (NULL = all areas), market_ids[] (optional:
--             set to the two assigned markets to rank exactly that pair)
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
),
per_market AS (
    SELECT mk.market_id,
           mk.market_name,
           mk.admin1,
           count(DISTINCT h.m) AS qualifying_months
    FROM market mk
    LEFT JOIN hits h ON h.market_id = mk.market_id
    WHERE (%(admin1)s::text IS NULL OR mk.admin1 = %(admin1)s::text)
      AND (cardinality(%(market_ids)s::int[]) IS NULL
           OR mk.market_id = ANY(%(market_ids)s::int[]))
    GROUP BY mk.market_id, mk.market_name, mk.admin1
)
SELECT  market_id,
        market_name,
        admin1,
        qualifying_months,
        RANK() OVER (ORDER BY qualifying_months DESC) AS rank
FROM per_market
ORDER BY rank, market_name;
