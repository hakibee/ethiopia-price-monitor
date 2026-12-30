"""Command line application of the Ethiopian Market Price Monitor.

Usage:
    python -m app.cli

Login as analyst1 (read reports, drill down, check case status) or
reviewer1 (queue, file and resolve cases). Every statement runs under
the corresponding least-privilege database role (SET ROLE), with all
user input passed as bound parameters.
"""
from __future__ import annotations

from . import reports as R
from .db import APP_ROLES, connect

SERIES_LINE = ("Series: Onions (1 KG), Retail, ETB | months: 2025-01 .. 2025-12 | "
               + R._flags_note(R.DEFAULT_FLAGS))


def pick(prompt: str, options: dict[str, str]) -> str:
    """Ask until the user picks a valid key."""
    while True:
        raw = input(prompt).strip().lower()
        if raw in options:
            return raw
        print(f"  please enter one of: {', '.join(options)}")


def menu(title: str, entries: dict[str, str]) -> str:
    print(f"\n=== {title} ===")
    for key, label in entries.items():
        print(f"  {key}) {label}")
    return pick("> ", entries)


def run_report_price_history(conn) -> None:
    print(SERIES_LINE)
    market = R.ASAYTA if pick("market [a]sayta / [s]hahigubi: ",
                              {"a": "asayta", "s": "shahigubi"}) == "a" else R.SHAHIGUBI
    rows = R.price_history(conn, market)
    print(R.render([{**r, "price": r["price"] if r["price"] is not None else "MISSING"}
                    for r in rows]))
    missing = [str(r["month"])[:10] for r in rows if not r["has_qualifying_price"]]
    print(f"months with a missing price (never zero): {missing or 'none'}")


def run_report_market_comparison(conn) -> None:
    print(SERIES_LINE)
    res = R.market_comparison(conn, R.ASAYTA, R.SHAHIGUBI)
    print(R.render(res["matched"], ["month", "price_a", "price_b", "gap"]))
    print(f"\nexcluded months (EXCEPT): {[str(m)[:10] for m in res['excluded_months']]}")
    print(f"matched months: {res['n_matched']}   [{res['flags_note']}]")


def run_report_changes(conn) -> None:
    print(SERIES_LINE)
    print(f"threshold: month-over-month |change| >= {R.THRESHOLD:.0%}; "
          "months separated by a missing month are never compared")
    for market, name in ((R.ASAYTA, "Asayta"), (R.SHAHIGUBI, "Shahigubi")):
        rows = R.changes_to_review(conn, market)
        print(f"\n--- {name} ---")
        print(R.render(rows, ["prev_month", "month", "prev_price", "price",
                              "change_etb", "change_pct"]))


def run_report_coverage(conn) -> None:
    print(SERIES_LINE)
    scope = pick("rank [p]air (assigned two markets) or [a]rea Afar: ", {"p": "pair", "a": "area"})
    if scope == "p":
        res = R.coverage(conn, market_ids=[R.ASAYTA, R.SHAHIGUBI])
    else:
        area = input("admin1 area [Enter = Afar]: ").strip() or "Afar"
        res = R.coverage(conn, admin1=area)
    print(R.render(res["rows"], ["rank", "market_id", "market_name", "admin1",
                                 "qualifying_months"]))
    print(f"[{res['flags_note']}] rank 1 = markets with the most qualifying "
          "months; equal counts share the same rank (group rule)")
    if res["per_flag"]:
        print("\nper-flag breakdown:")
        print(R.render(res["per_flag"], ["market_name", "price_flag", "months"]))


def drill_down(conn) -> None:
    print(SERIES_LINE)
    market = R.ASAYTA if pick("market [a]sayta / [s]hahigubi: ",
                              {"a": "asayta", "s": "shahigubi"}) == "a" else R.SHAHIGUBI
    month = input("month of the result (YYYY-MM-DD or YYYY-MM): ").strip()
    if len(month) == 7:
        month += "-01"
    rows = R.drilldown(conn, market, month)
    print(R.render(rows))
    if not rows:
        print("no source observations for this month - a missing price, not a zero")


def analyst_menu(conn) -> None:
    entries = {
        "1": "Price history (recursive CTE, missing months shown)",
        "2": "Market comparison (Asayta vs Shahigubi, EXCEPT for excluded months)",
        "3": "Changes to review (LAG window function, +/-10% threshold)",
        "4": "Coverage + group rule (rank markets by qualifying months)",
        "5": "Drill down into a result (source observations + case history)",
        "6": "Case status overview",
        "7": "Monthly summaries (materialized view)",
        "q": "log out",
    }
    while True:
        choice = menu("ANALYST MENU (read-only role app_analyst)", entries)
        if choice == "1":
            run_report_price_history(conn)
        elif choice == "2":
            run_report_market_comparison(conn)
        elif choice == "3":
            run_report_changes(conn)
        elif choice == "4":
            run_report_coverage(conn)
        elif choice == "5":
            drill_down(conn)
        elif choice == "6":
            print(R.render(R.case_status(conn)))
        elif choice == "7":
            rows = conn.execute(
                """SELECT market_name, commodity_name, unit, price_type, currency,
                          month, n_obs, avg_price, price_flags
                   FROM mv_monthly_summary
                   WHERE commodity_id = %s AND unit = %s AND price_type = %s
                     AND currency = %s AND month >= '2025-01-01' AND month <= '2025-12-31'
                   ORDER BY market_name, month""",
                (R.SERIES["commodity_id"], R.SERIES["unit"], R.SERIES["price_type"],
                 R.SERIES["currency"]),
            ).fetchall()
            print(R.render([dict(zip(["market", "commodity", "unit", "type", "cur",
                                      "month", "n", "avg", "flags"], r)) for r in rows]))
        elif choice == "q":
            return


def reviewer_menu(conn, user: str) -> None:
    entries = {
        "1": "Review queue (high priority first, oldest first within priority)",
        "2": "Open a review case on an observation",
        "3": "Resolve a case (Keep / Follow up / Insufficient evidence)",
        "4": "Drill down to source observations",
        "q": "log out",
    }
    while True:
        choice = menu(f"REVIEWER MENU ({user}, role app_reviewer)", entries)
        if choice == "1":
            print(R.render(R.review_queue(conn)))
        elif choice == "2":
            market = R.ASAYTA if pick("market [a]sayta / [s]hahigubi: ",
                                      {"a": "asayta", "s": "shahigubi"}) == "a" else R.SHAHIGUBI
            obs_date = input("observation date of the source price (YYYY-MM-DD): ").strip()
            price_id = R.observation_id_for(conn, market, obs_date)
            if price_id is None:
                print("  no qualifying observation on that date - nothing to review")
                continue
            reason = input("reason for the review case: ").strip()
            priority = {"n": "normal", "h": "high"}[
                pick("priority [n]ormal / [h]igh: ", {"n": "normal", "h": "high"})]
            case_id = R.file_case(conn, price_id, reason, priority, user)
            conn.commit()
            print(f"  case {case_id} is open")
        elif choice == "3":
            case_id = int(input("case id: ").strip())
            decision = {"k": "Keep", "f": "Follow up", "i": "Insufficient evidence"}[
                pick("decision [k]eep / [f]ollow up / [i]nsufficient evidence: ",
                     {"k": "Keep", "f": "Follow up", "i": "Insufficient evidence"})]
            reason = input("reason for the decision: ").strip()
            ok = R.resolve_case(conn, case_id, decision, reason, user)
            conn.commit()
            print("  resolved" if ok else
                  "  not resolved: case already resolved or unknown (locked row re-checked)")
        elif choice == "4":
            drill_down(conn)
        elif choice == "q":
            return


def main() -> None:
    print("Ethiopian Market Price Monitor - Section B Group 2 (CS2030 Fall 2026)")
    who = pick("log in as [a]nalyst1 / [r]eviewer1 / [q]uit: ",
               {"a": "analyst1", "r": "reviewer1", "q": "quit"})
    if who == "q":
        return
    conn = connect(role="analyst" if who == "a" else "reviewer")
    try:
        if who == "a":
            analyst_menu(conn)
        else:
            reviewer_menu(conn, "reviewer1")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
