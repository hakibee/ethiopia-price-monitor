-- =====================================================================
-- Report 3: CHANGES TO REVIEW — Ethiopian Market Price Monitor (Section B Group 2)
-- Detects LARGE changes between CONSECUTIVE CALENDAR MONTHS at the same
-- market with a WINDOW FUNCTION (LAG). Two months separated by a
-- missing month are never compared: the adjacency test
--     prev_date = obs_date - INTERVAL '1 month'
-- rejects such pairs (it also makes January 2025 the first evaluated
-- month, since December 2024 lies outside the assigned range).
--
-- Stated threshold (group decision): |price - prev_price| / prev_price
-- must be >= 0.10, i.e. a month-over-month move of +/- 10 % or more.
-- Parameters: market_id, commodity_id, unit, price_type, currency,
--             flags[], start, end, threshold
-- =====================================================================
WITH lagged AS (
    SELECT obs_date,
           price,
           LAG(obs_date) OVER w AS prev_date,
           LAG(price)    OVER w AS prev_price
    FROM price_observation
    WHERE market_id    = %(market_id)s
      AND commodity_id = %(commodity_id)s
      AND unit         = %(unit)s
      AND price_type   = %(price_type)s
      AND currency     = %(currency)s
      AND price_flag   = ANY(%(flags)s)
      AND obs_date     >= %(start)s::date
      AND obs_date     <= %(end)s::date
    WINDOW w AS (ORDER BY obs_date)
)
SELECT  prev_date::date                        AS prev_month,
        obs_date::date                         AS month,
        prev_price                             AS prev_price_etb,
        price                                  AS price_etb,
        (price - prev_price)                   AS change_etb,
        round(100.0 * (price - prev_price) / prev_price, 1) AS change_pct
FROM lagged
WHERE prev_date = obs_date - INTERVAL '1 month'   -- consecutive months only
  AND prev_price > 0
  AND abs(price - prev_price) / prev_price >= %(threshold)s
ORDER BY obs_date;
