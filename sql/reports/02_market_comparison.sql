-- =====================================================================
-- Report 2: MARKET COMPARISON — Ethiopian Market Price Monitor (Section B Group 2)
-- For each month with comparable prices at two markets: price at the
-- first market minus price at the second market. Excluded months are
-- derived with a SET OPERATION (EXCEPT) against the full recursive
-- month axis. The matched-month count is reported as well.
--
-- Parameters: market_a, market_b, commodity_id, unit, price_type,
--             currency, flags[], start, end
-- =====================================================================
WITH RECURSIVE months(m) AS (
    SELECT date_trunc('month', %(start)s::date)
    UNION ALL
    SELECT (m + INTERVAL '1 month')
    FROM months
    WHERE m < date_trunc('month', %(end)s::date)
),
a AS (
    SELECT date_trunc('month', obs_date) AS m, price
    FROM price_observation
    WHERE market_id = %(market_a)s
      AND commodity_id = %(commodity_id)s AND unit = %(unit)s
      AND price_type = %(price_type)s   AND currency = %(currency)s
      AND price_flag = ANY(%(flags)s)
      AND date_trunc('month', obs_date) BETWEEN date_trunc('month', %(start)s::date)
                                            AND date_trunc('month', %(end)s::date)
),
b AS (
    SELECT date_trunc('month', obs_date) AS m, price
    FROM price_observation
    WHERE market_id = %(market_b)s
      AND commodity_id = %(commodity_id)s AND unit = %(unit)s
      AND price_type = %(price_type)s   AND currency = %(currency)s
      AND price_flag = ANY(%(flags)s)
      AND date_trunc('month', obs_date) BETWEEN date_trunc('month', %(start)s::date)
                                            AND date_trunc('month', %(end)s::date)
),
matched AS (
    SELECT a.m, a.price AS price_a, b.price AS price_b
    FROM a JOIN b ON a.m = b.m
)
-- ---- matched months with the price gap ------------------------------
SELECT 'MATCHED' AS section,
       m::date  AS month,
       price_a, price_b,
       (price_a - price_b) AS gap_a_minus_b
FROM matched
UNION ALL
-- ---- excluded months via EXCEPT (months in range without both prices)
SELECT 'EXCLUDED' AS section,
       x.m::date, NULL, NULL, NULL
FROM (
    SELECT m FROM months
    EXCEPT
    SELECT m FROM matched
) AS x
ORDER BY section DESC, month;
