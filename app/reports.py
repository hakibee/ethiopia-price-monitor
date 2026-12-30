"""Report and workflow functions of the Ethiopian Market Price Monitor.

All SQL uses bound parameters (psycopg named placeholders) — user input
is never string-concatenated, which is the required SQL-injection
protection. The four reports of the assignment live here, plus the
review workflow (file case, queue, resolve, drill-down, case status).

Group assignment (Section B, Group 2):
    series  = Onions (1 KG), Retail, ETB, priceflag = actual
    months  = 2025-01 .. 2025-12
    markets = Asayta (1831) and Shahigubi (9129)
    rule    = rank the two markets by the number of months with a
              qualifying price; equal counts share the same rank
"""
from __future__ import annotations

from datetime import date

import psycopg

SERIES = dict(commodity_id=173, unit="KG", price_type="Retail", currency="ETB")
DEFAULT_FLAGS = ["actual"]
DEFAULT_START, DEFAULT_END = "2025-01-01", "2025-12-31"
THRESHOLD = 0.10  # +/-10 % month-over-month defines a "large change"

ASAYTA, SHAHIGUBI = 1831, 9129


def _flags_note(flags: list[str]) -> str:
    return "flags included: " + ", ".join(flags)


# ---------------------------------------------------------------------
# Report 1: price history (recursive CTE generates every month)
# ---------------------------------------------------------------------
def price_history(conn: psycopg.Connection, market_id: int,
                  start: str = DEFAULT_START, end: str = DEFAULT_END,
                  flags: list[str] | None = None,
                  series: dict | None = None) -> list[dict]:
    flags = flags or DEFAULT_FLAGS
    series = series or SERIES
    sql = """
    WITH RECURSIVE months(m) AS (
        SELECT date_trunc('month', %(start)s::date)
        UNION ALL
        SELECT (m + INTERVAL '1 month') FROM months
        WHERE m < date_trunc('month', %(end)s::date)
    )
    SELECT months.m::date AS month, p.price, p.usd_price,
           p.price_flag, p.price_type, p.currency,
           (p.price_id IS NOT NULL) AS has_qualifying_price
    FROM months
    LEFT JOIN price_observation p
           ON date_trunc('month', p.obs_date) = months.m
          AND p.market_id    = %(market_id)s
          AND p.commodity_id = %(commodity_id)s
          AND p.unit         = %(unit)s
          AND p.price_type   = %(price_type)s
          AND p.currency     = %(currency)s
          AND p.price_flag   = ANY(%(flags)s)
    ORDER BY months.m"""
    rows = conn.execute(sql, {**series, "market_id": market_id,
                              "flags": flags, "start": start, "end": end}).fetchall()
    cols = ["month", "price", "usd_price", "price_flag", "price_type", "currency",
            "has_qualifying_price"]
    return [dict(zip(cols, r)) for r in rows]


# ---------------------------------------------------------------------
# Report 2: market comparison (EXCEPT lists the excluded months)
# ---------------------------------------------------------------------
def market_comparison(conn: psycopg.Connection, market_a: int, market_b: int,
                      start: str = DEFAULT_START, end: str = DEFAULT_END,
                      flags: list[str] | None = None,
                      series: dict | None = None) -> dict:
    flags = flags or DEFAULT_FLAGS
    series = series or SERIES
    sql = """
    WITH RECURSIVE months(m) AS (
        SELECT date_trunc('month', %(start)s::date)
        UNION ALL
        SELECT (m + INTERVAL '1 month') FROM months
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
    SELECT 'MATCHED' AS section, m::date AS month, price_a, price_b,
           (price_a - price_b) AS gap
    FROM matched
    UNION ALL
    SELECT 'EXCLUDED', x.m::date, NULL, NULL, NULL
    FROM (SELECT m FROM months EXCEPT SELECT m FROM matched) AS x
    ORDER BY section DESC, month"""
    rows = conn.execute(sql, {**series, "market_a": market_a, "market_b": market_b,
                              "flags": flags, "start": start, "end": end}).fetchall()
    matched = [{"month": r[1], "price_a": r[2], "price_b": r[3], "gap": r[4]}
               for r in rows if r[0] == "MATCHED"]
    excluded = [r[1] for r in rows if r[0] == "EXCLUDED"]
    return {"matched": matched, "excluded_months": excluded,
            "n_matched": len(matched), "flags_note": _flags_note(flags)}


# ---------------------------------------------------------------------
# Report 3: changes to review (LAG window function, +/-10 % threshold,
# never compares two months separated by a missing month)
# ---------------------------------------------------------------------
def changes_to_review(conn: psycopg.Connection, market_id: int,
                      threshold: float = THRESHOLD,
                      start: str = DEFAULT_START, end: str = DEFAULT_END,
                      flags: list[str] | None = None,
                      series: dict | None = None) -> list[dict]:
    flags = flags or DEFAULT_FLAGS
    series = series or SERIES
    sql = """
    WITH lagged AS (
        SELECT obs_date, price,
               LAG(obs_date) OVER w AS prev_date,
               LAG(price)    OVER w AS prev_price
        FROM price_observation
        WHERE market_id = %(market_id)s AND commodity_id = %(commodity_id)s
          AND unit = %(unit)s AND price_type = %(price_type)s
          AND currency = %(currency)s AND price_flag = ANY(%(flags)s)
          AND obs_date >= %(start)s::date
          AND obs_date <= %(end)s::date
        WINDOW w AS (ORDER BY obs_date)
    )
    SELECT prev_date::date AS prev_month, obs_date::date AS month,
           prev_price, price,
           (price - prev_price) AS change_etb,
           round(100.0 * (price - prev_price) / prev_price, 1) AS change_pct
    FROM lagged
    WHERE prev_date = obs_date - INTERVAL '1 month'
      AND prev_price > 0
      AND abs(price - prev_price) / prev_price >= %(threshold)s
    ORDER BY obs_date"""
    rows = conn.execute(sql, {**series, "market_id": market_id, "flags": flags,
                              "start": start, "end": end, "threshold": threshold}).fetchall()
    cols = ["prev_month", "month", "prev_price", "price", "change_etb", "change_pct"]
    out = [dict(zip(cols, r)) for r in rows]
    for r in out:
        r["flags_note"] = _flags_note(flags)
    return out


# ---------------------------------------------------------------------
# Report 4: coverage + GROUP RULE (rank with ties sharing a rank)
# ---------------------------------------------------------------------
def coverage(conn: psycopg.Connection, admin1: str | None = None,
             market_ids: list[int] | None = None,
             start: str = DEFAULT_START, end: str = DEFAULT_END,
             flags: list[str] | None = None,
             series: dict | None = None) -> dict:
    flags = flags or DEFAULT_FLAGS
    series = series or SERIES
    main = """
    WITH hits AS (
        SELECT market_id, date_trunc('month', obs_date) AS m
        FROM price_observation
        WHERE commodity_id = %(commodity_id)s AND unit = %(unit)s
          AND price_type = %(price_type)s AND currency = %(currency)s
          AND price_flag = ANY(%(flags)s)
          AND date_trunc('month', obs_date) BETWEEN date_trunc('month', %(start)s::date)
                                                AND date_trunc('month', %(end)s::date)
    ),
    per_market AS (
        SELECT mk.market_id, mk.market_name, mk.admin1,
               count(DISTINCT h.m) AS qualifying_months
        FROM market mk
        LEFT JOIN hits h ON h.market_id = mk.market_id
        WHERE (%(admin1)s::text IS NULL OR mk.admin1 = %(admin1)s::text)
          AND (cardinality(%(market_ids)s::int[]) IS NULL
               OR mk.market_id = ANY(%(market_ids)s::int[]))
        GROUP BY mk.market_id, mk.market_name, mk.admin1
    )
    SELECT market_id, market_name, admin1, qualifying_months,
           RANK() OVER (ORDER BY qualifying_months DESC) AS rank
    FROM per_market
    ORDER BY rank, market_name"""
    rows = conn.execute(main, {**series, "flags": flags, "start": start,
                               "end": end, "admin1": admin1,
                               "market_ids": market_ids}).fetchall()
    cols = ["market_id", "market_name", "admin1", "qualifying_months", "rank"]
    out = {"rows": [dict(zip(cols, r)) for r in rows],
           "flags_note": _flags_note(flags), "per_flag": []}
    if len(flags) > 1:  # per-flag counts when more than one flag is selected
        per_flag_sql = """
        WITH hits AS (
            SELECT market_id, price_flag, date_trunc('month', obs_date) AS m
            FROM price_observation
            WHERE commodity_id = %(commodity_id)s AND unit = %(unit)s
              AND price_type = %(price_type)s AND currency = %(currency)s
              AND price_flag = ANY(%(flags)s)
              AND date_trunc('month', obs_date) BETWEEN date_trunc('month', %(start)s::date)
                                                    AND date_trunc('month', %(end)s::date)
        )
        SELECT mk.market_id, mk.market_name, h.price_flag, count(DISTINCT h.m)
        FROM market mk JOIN hits h ON h.market_id = mk.market_id
        WHERE (%(admin1)s::text IS NULL OR mk.admin1 = %(admin1)s::text)
          AND (cardinality(%(market_ids)s::int[]) IS NULL
               OR mk.market_id = ANY(%(market_ids)s::int[]))
        GROUP BY mk.market_id, mk.market_name, h.price_flag
        ORDER BY mk.market_name, h.price_flag"""
        rows2 = conn.execute(per_flag_sql, {**series, "flags": flags, "start": start,
                                            "end": end, "admin1": admin1,
                                            "market_ids": market_ids}).fetchall()
        out["per_flag"] = [{"market_id": r[0], "market_name": r[1],
                            "price_flag": r[2], "months": r[3]} for r in rows2]
    return out


# ---------------------------------------------------------------------
# Drill-down: the months and markets behind every report result
# ---------------------------------------------------------------------
def drilldown(conn: psycopg.Connection, market_id: int, month: str,
              flags: list[str] | None = None, series: dict | None = None) -> list[dict]:
    """Show every source observation behind one report result (all price
    flags and price types are listed so the analyst sees WHY a month did
    or did not qualify), together with any open review case."""
    series = series or SERIES
    sql = """
    SELECT p.obs_date, p.price, p.usd_price, p.price_flag, p.price_type, p.currency,
           (SELECT count(*) FROM review_case c
             WHERE c.price_id = p.price_id AND c.status = 'open')  AS open_cases,
           (SELECT string_agg(c.case_id::text || '/' || c.status || '/' ||
                              coalesce(c.decision, '-'), ', ')
              FROM review_case c WHERE c.price_id = p.price_id)     AS case_history
    FROM price_observation p
    WHERE p.market_id = %(market_id)s AND p.commodity_id = %(commodity_id)s
      AND p.unit = %(unit)s
      AND date_trunc('month', p.obs_date) = %(month)s::date
    ORDER BY p.price_type, p.price_flag, p.currency"""
    rows = conn.execute(sql, {**series, "market_id": market_id, "month": month}).fetchall()
    cols = ["obs_date", "price", "usd_price", "price_flag", "price_type", "currency",
            "open_cases", "case_history"]
    return [dict(zip(cols, r)) for r in rows]


# ---------------------------------------------------------------------
# Review workflow
# ---------------------------------------------------------------------
def file_case(conn: psycopg.Connection, price_id: int, reason: str,
              priority: str, filed_by: str) -> int:
    """Open a review case. If an open case already exists for the
    observation, return its id instead of creating a duplicate (the
    partial unique index makes this race-safe; ON CONFLICT handles a
    concurrent filer between the SELECT and the INSERT)."""
    sql = """
    INSERT INTO review_case (price_id, status, priority, filed_reason, filed_by)
    VALUES (%s, 'open', %s, %s, %s)
    ON CONFLICT (price_id) WHERE status = 'open' DO NOTHING
    RETURNING case_id"""
    row = conn.execute(sql, (price_id, priority, reason, filed_by)).fetchone()
    if row:
        return row[0]
    existing = conn.execute(
        "SELECT case_id FROM review_case WHERE price_id = %s AND status = 'open'",
        (price_id,),
    ).fetchone()
    if not existing:  # paranoid: should not happen
        raise RuntimeError("case insert failed without an existing open case")
    return existing[0]


def review_queue(conn: psycopg.Connection) -> list[dict]:
    """Open cases: high priority first, oldest first within a priority."""
    sql = """
    SELECT c.case_id, c.price_id, c.priority, c.filed_reason, c.filed_by, c.filed_at,
           m.market_name, p.obs_date, p.price, p.price_flag
    FROM review_case c
    JOIN price_observation p USING (price_id)
    JOIN market m USING (market_id)
    WHERE c.status = 'open'
    ORDER BY CASE c.priority WHEN 'high' THEN 0 ELSE 1 END, c.filed_at"""
    rows = conn.execute(sql).fetchall()
    cols = ["case_id", "price_id", "priority", "filed_reason", "filed_by",
            "filed_at", "market_name", "obs_date", "price", "price_flag"]
    return [dict(zip(cols, r)) for r in rows]


def resolve_case(conn: psycopg.Connection, case_id: int, decision: str,
                 reason: str, resolved_by: str) -> bool:
    """Resolve a case in ONE transaction with an audit record.

    SELECT ... FOR UPDATE locks the case row, so a concurrent second
    resolver waits; when it acquires the lock it re-reads status and
    sees the case is already resolved and aborts without writing.
    Isolation level READ COMMITTED is sufficient: the row lock (not a
    higher isolation level) serializes the two resolvers, and re-checking
    the status after acquiring the lock closes the race. The audit row is
    written by trg_case_audit_resolved within the same transaction."""
    sql = """
    WITH locked AS (
        SELECT case_id, status FROM review_case
        WHERE case_id = %s
        FOR UPDATE
    )
    UPDATE review_case c
    SET status = 'resolved', decision = %s, decision_reason = %s,
        resolved_by = %s, resolved_at = now()
    FROM locked l
    WHERE c.case_id = l.case_id AND l.status = 'open'
    RETURNING c.case_id"""
    row = conn.execute(sql, (case_id, decision, reason, resolved_by)).fetchone()
    return row is not None


def case_status(conn: psycopg.Connection, price_id: int | None = None) -> list[dict]:
    """Case status and decisions (what the analyst sees on re-opening)."""
    sql = """
    SELECT c.case_id, c.price_id, c.status, c.priority, c.filed_reason,
           c.filed_by, c.filed_at, c.decision, c.decision_reason,
           c.resolved_by, c.resolved_at,
           m.market_name, p.obs_date, p.price, p.price_flag, p.price_type
    FROM review_case c
    JOIN price_observation p USING (price_id)
    JOIN market m USING (market_id)
    WHERE (%(price_id)s::bigint IS NULL OR c.price_id = %(price_id)s)
    ORDER BY c.case_id"""
    rows = conn.execute(sql, {"price_id": price_id}).fetchall()
    cols = ["case_id", "price_id", "status", "priority", "filed_reason", "filed_by",
            "filed_at", "decision", "decision_reason", "resolved_by", "resolved_at",
            "market_name", "obs_date", "price", "price_flag", "price_type"]
    return [dict(zip(cols, r)) for r in rows]


def observation_id_for(conn: psycopg.Connection, market_id: int, obs_date: str,
                       flags: list[str] | None = None,
                       series: dict | None = None) -> int | None:
    series = series or SERIES
    flags = flags or DEFAULT_FLAGS
    row = conn.execute(
        """SELECT price_id FROM price_observation
           WHERE market_id = %s AND commodity_id = %s AND unit = %s
             AND price_type = %s AND currency = %s
             AND price_flag = ANY(%s) AND obs_date = %s::date""",
        (market_id, series["commodity_id"], series["unit"], series["price_type"],
         series["currency"], flags, obs_date),
    ).fetchone()
    return row[0] if row else None


# ---------------------------------------------------------------------
# plain-text table rendering for the CLI
# ---------------------------------------------------------------------
def render(rows: list[dict], columns: list[str] | None = None) -> str:
    if not rows:
        return "(no rows)"
    cols = columns or list(rows[0].keys())
    widths = {c: max(len(c), *(len(str(r.get(c, ""))) for r in rows)) for c in cols}
    out = [" | ".join(c.ljust(widths[c]) for c in cols)]
    out.append("-+-".join("-" * widths[c] for c in cols))
    for r in rows:
        out.append(" | ".join(str(r.get(c, "")).ljust(widths[c]) for c in cols))
    return "\n".join(out)
