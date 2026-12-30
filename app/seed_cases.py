"""Seed the assignment-required review case ("evidence for a case") and a
second, lower-priority case that demonstrates the queue ordering.

Usage (after setup + import):
    python -m app.seed_cases

Case 1 (required evidence): the group-rule result is the coverage ranking
of the two assigned markets. This opens a case on the September 2025
Asayta observation that backs Asayta's count, records the tie, and cites
the April 2025 gap.
"""
from __future__ import annotations

import psycopg

from . import reports as R
from .db import connect

CASE1_REASON = (
    "Group-rule result (coverage ranking 2025-01..2025-12, flags: actual): Asayta "
    "and Shahigubi tie at 11 qualifying months and share rank 1. This September "
    "2025 observation (140 ETB/kg) is a source observation behind Asayta's count "
    "and shows a +40.0% month-over-month change vs August (100 ETB/kg), above the "
    "+/-10% review threshold. April 2025 is missing at BOTH markets (no zero "
    "assumed), so May is not compared against March."
)
CASE2_REASON = (
    "Shahigubi March 2025 fell 40.0% vs February (100 -> 60 ETB/kg), above the "
    "+/-10% threshold; verify whether the survey reflects a real market move."
)


def seed() -> None:
    conn = connect(role="reviewer")
    try:
        pid1 = R.observation_id_for(conn, R.ASAYTA, "2025-09-15")
        pid2 = R.observation_id_for(conn, R.SHAHIGUBI, "2025-03-15")
        if pid1 is None or pid2 is None:
            raise SystemExit("source observations missing - run the import first")
        c1 = R.file_case(conn, pid1, CASE1_REASON, "high", "reviewer1")
        c2 = R.file_case(conn, pid2, CASE2_REASON, "normal", "reviewer1")
        conn.commit()
        print(f"[seed] case {c1} (high) on Asayta 2025-09-15, case {c2} (normal) on Shahigubi 2025-03-15")
    finally:
        conn.close()


if __name__ == "__main__":
    seed()
