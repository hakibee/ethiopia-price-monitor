"""Repeatable, idempotent importer for the WFP course snapshot.

Usage:
    python -m app.importer --markets data/wfp_markets_eth.csv \
                           --prices data/wfp_food_prices_eth.csv \
                           [--verify-checksums] [--report PATH]

Behaviour:
 * runs under the app_importer role (least-privilege grants really apply)
 * records one import_batch row per file with its SHA-256 (provenance)
 * stores missing optional fields as NULL (e.g. blank admin2, latitude)
 * rejects rows with an explicit reason: invalid date, non-numeric or
   negative price, unknown market/commodity ID, name mismatch with the
   market directory, duplicate of an existing observation, duplicate
   within the file
 * reports loaded rows vs rejected rows with reasons, then refreshes the
   materialized monthly summary
 * a second import of the same snapshot loads 0 rows, changes nothing
   and preserves observations and review history
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import os
import re
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

import psycopg

from .db import connect

PRICE_COLUMNS = ["date", "market_id", "commodity_id", "unit", "priceflag",
                 "pricetype", "currency", "price", "usdprice"]
MARKET_COLUMNS = ["market_id", "market", "countryiso3", "admin1", "admin2",
                  "latitude", "longitude"]


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_expected_checksums(source_txt: Path) -> dict[str, str]:
    """Parse Data_Source.txt: filename followed later by 'SHA-256: <hex>'."""
    expected: dict[str, str] = {}
    current: str | None = None
    for raw in source_txt.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        m = re.match(r"^(wfp_[a-z_]+\.csv)$", line)
        if m:
            current = m.group(1)
        m2 = re.match(r"^SHA-256:\s*([0-9a-fA-F]{64})$", line)
        if m2 and current:
            expected[current] = m2.group(1).lower()
            current = None
    return expected


def parse_date(value: str) -> date | None:
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        return None


def parse_num(value: str) -> tuple[bool, float | None]:
    if value.strip() == "":
        return True, None                      # missing optional -> NULL
    try:
        return True, float(value)
    except ValueError:
        return False, None


class ImportReport:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def log(self, text: str = "") -> None:
        self.lines.append(text)
        print(text)

    def write(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(self.lines) + "\n", encoding="utf-8")


def import_markets(conn: psycopg.Connection, csv_path: Path, report: ImportReport) -> dict[int, str]:
    report.log(f"--- market directory import: {csv_path.name} ---")
    digest = sha256_of(csv_path)
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO import_batch (source_file, sha256, note)
           VALUES (%s, %s, 'market directory (wfp_markets_eth.csv)')
           RETURNING batch_id""",
        (csv_path.name, digest),
    )
    batch_id = cur.fetchone()[0]

    markets = {int(r[0]): r[1] for r in conn.execute("SELECT market_id, market_name FROM market").fetchall()}
    loaded = skipped = rejected = 0
    reasons: list[str] = []
    seen_in_file: set[int] = set()
    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        for i, row in enumerate(csv.DictReader(fh), start=2):
            mid_raw = (row.get("market_id") or "").strip()
            name = (row.get("market") or "").strip()
            if not mid_raw or not name:
                rejected += 1
                reasons.append(f"line {i}: missing_required_field(market_id|market)")
                continue
            try:
                mid = int(mid_raw)
            except ValueError:
                rejected += 1
                reasons.append(f"line {i}: invalid_market_id({mid_raw!r})")
                continue
            if mid in seen_in_file:
                rejected += 1
                reasons.append(f"line {i}: duplicate_within_file(market_id={mid})")
                continue
            seen_in_file.add(mid)
            lat_ok, lat = parse_num(row.get("latitude") or "")
            lon_ok, lon = parse_num(row.get("longitude") or "")
            if not lat_ok or not lon_ok:
                rejected += 1
                reasons.append(f"line {i}: non_numeric_coordinate(market_id={mid})")
                continue
            if mid in markets:
                skipped += 1
                continue
            cur.execute(
                """INSERT INTO market (market_id, market_name, country_iso3, admin1, admin2, latitude, longitude)
                   VALUES (%s, %s, %s, NULLIF(%s, ''), NULLIF(%s, ''), %s, %s)
                   ON CONFLICT (market_id) DO NOTHING""",
                (mid, name, (row.get("countryiso3") or "ETH").strip() or "ETH",
                 row.get("admin1"), row.get("admin2"), lat, lon),
            )
            loaded += cur.rowcount
            markets[mid] = name
    conn.execute(
        "UPDATE import_batch SET loaded_rows=%s, rejected_rows=%s WHERE batch_id=%s",
        (loaded, rejected, batch_id),
    )
    report.log(f"    loaded={loaded}  already_present={skipped}  rejected={rejected}  batch_id={batch_id}")
    for r in reasons[:100]:
        report.log("    REJECT " + r)
    return markets


def import_commodities(conn: psycopg.Connection, csv_path: Path, report: ImportReport) -> None:
    cur = conn.cursor()
    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        distinct: dict[int, tuple[str, str]] = {}
        for row in csv.DictReader(fh):
            cid = int(row["commodity_id"])
            distinct.setdefault(cid, (row["category"].strip(), row["commodity"].strip()))
    known = {int(r[0]) for r in conn.execute("SELECT commodity_id FROM commodity").fetchall()}
    loaded = 0
    for cid, (cat, name) in sorted(distinct.items()):
        if cid in known:
            continue
        cur.execute(
            "INSERT INTO commodity (commodity_id, category, commodity_name) VALUES (%s, %s, %s) "
            "ON CONFLICT (commodity_id) DO NOTHING",
            (cid, cat, name),
        )
        loaded += cur.rowcount
    report.log(f"--- commodity catalogue: loaded={loaded}  already_present={len(distinct) - loaded} ---")


def import_prices(conn: psycopg.Connection, csv_path: Path,
                  markets: dict[int, str], report: ImportReport,
                  verify_checksums: bool) -> None:
    report.log(f"--- price observation import: {csv_path.name} ---")
    digest = sha256_of(csv_path)
    report.log(f"    sha256={digest}")
    source_txt = csv_path.parent / "Data_Source.txt"
    if verify_checksums and source_txt.exists():
        expected = load_expected_checksums(source_txt)
        exp = expected.get(csv_path.name)
        report.log("    checksum vs Data_Source.txt: "
                   + ("MATCH" if exp == digest else (f"MISMATCH (expected {exp})" if exp else "not listed")))
    cur = conn.cursor()
    cur.execute(
        """INSERT INTO import_batch (source_file, sha256, note)
           VALUES (%s, %s, 'price observations (wfp_food_prices_eth.csv)')
           RETURNING batch_id""",
        (csv_path.name, digest),
    )
    batch_id = cur.fetchone()[0]

    existing_keys = {
        (r[0], r[1], r[2], r[3], r[4], r[5], r[6])
        for r in conn.execute(
            "SELECT market_id, commodity_id, unit, obs_date, price_flag, price_type, currency "
            "FROM price_observation"
        ).fetchall()
    }
    commodity_ids = {int(r[0]) for r in conn.execute("SELECT commodity_id FROM commodity").fetchall()}

    valid_rows: list[tuple] = []
    reasons: list[str] = []
    reason_counts: Counter = Counter()
    seen_in_file: set[tuple] = set()
    n_loaded_before = 0

    with csv_path.open(newline="", encoding="utf-8-sig") as fh:
        for i, row in enumerate(csv.DictReader(fh), start=2):
            line_no = i
            def reject(reason: str) -> None:
                reasons.append(f"line {line_no}: {reason}")
                reason_counts[reason.split("(")[0]] += 1

            # required text fields
            vals = {c: (row.get(c) or "").strip() for c in PRICE_COLUMNS}
            # a blank price is NOT a zero price: it gets its own reason below
            missing = [c for c in ("date", "market_id", "commodity_id", "unit",
                                   "priceflag", "pricetype", "currency") if not vals[c]]
            if missing:
                reject(f"missing_required_field({','.join(missing)})")
                continue
            obs_date = parse_date(vals["date"])
            if obs_date is None:
                reject(f"invalid_date({vals['date']})")
                continue
            try:
                mid = int(vals["market_id"])
                cid = int(vals["commodity_id"])
            except ValueError:
                reject("invalid_market_or_commodity_id")
                continue
            if mid not in markets:
                reject(f"unknown_market_id({mid})")
                continue
            if (row.get("market") or "").strip() and markets.get(mid) != (row.get("market") or "").strip():
                reject(f"market_name_mismatch(market_id={mid})")
                continue
            if cid not in commodity_ids:
                reject(f"unknown_commodity_id({cid})")
                continue
            price_ok, price = parse_num(vals["price"])
            if not price_ok:
                reject(f"non_numeric_price({vals['price']})")
                continue
            if price is None:
                reject("missing_price")
                continue
            if price < 0:
                reject(f"negative_price({vals['price']})")
                continue
            usd_ok, usd = parse_num(vals["usdprice"])
            if not usd_ok:
                reject(f"invalid_usdprice({vals['usdprice']})")
                continue
            if usd is not None and usd < 0:
                reject(f"negative_usdprice({vals['usdprice']})")
                continue
            key = (mid, cid, vals["unit"], obs_date, vals["priceflag"], vals["pricetype"], vals["currency"])
            if key in existing_keys:
                reject(f"duplicate_of_existing_observation(market_id={mid}, date={obs_date}, "
                       f"commodity_id={cid}, unit={vals['unit']}, flag={vals['priceflag']})")
                continue
            if key in seen_in_file:
                reject(f"duplicate_within_file(market_id={mid}, date={obs_date}, commodity_id={cid}, "
                       f"unit={vals['unit']}, flag={vals['priceflag']})")
                continue
            seen_in_file.add(key)
            valid_rows.append((mid, cid, vals["unit"], obs_date, vals["priceflag"],
                               vals["pricetype"], vals["currency"], price, usd, batch_id))

    with conn.cursor() as cur:
        cur.execute(
            """CREATE TEMP TABLE tmp_price (
                   market_id int, commodity_id int, unit text, obs_date date,
                   price_flag text, price_type text, currency text,
                   price numeric(14,2), usd_price numeric(14,2), batch_id int)"""
        )
        with cur.copy(
            "COPY tmp_price (market_id, commodity_id, unit, obs_date, price_flag, price_type, "
            "currency, price, usd_price, batch_id) FROM STDIN"
        ) as cp:
            for r in valid_rows:
                cp.write_row(r)
        cur.execute(
            """INSERT INTO price_observation
                   (market_id, commodity_id, unit, obs_date, price_flag, price_type,
                    currency, price, usd_price, batch_id)
               SELECT market_id, commodity_id, unit, obs_date, price_flag, price_type,
                      currency, price, usd_price, batch_id
               FROM tmp_price
               ON CONFLICT (market_id, commodity_id, unit, obs_date, price_flag, price_type, currency)
               DO NOTHING"""
        )
        n_loaded_before = cur.rowcount

    rejected = len(reasons)
    conn.execute(
        "UPDATE import_batch SET loaded_rows=%s, rejected_rows=%s WHERE batch_id=%s",
        (n_loaded_before, rejected, batch_id),
    )
    # refresh monthly summaries + statistics (SECURITY DEFINER function)
    conn.execute("SELECT refresh_monthly_summary()")
    report.log(f"    loaded={n_loaded_before}  rejected={rejected}  batch_id={batch_id}")
    report.log("    rejection reasons by type: "
               + (", ".join(f"{k}={v}" for k, v in sorted(reason_counts.items())) or "none"))
    for r in reasons[:100]:
        report.log("    REJECT " + r)
    if len(reasons) > 100:
        report.log(f"    ... {len(reasons) - 100} more rejection lines in this report file")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    here = Path(__file__).resolve().parent.parent / "data"
    ap.add_argument("--markets", type=Path, default=here / "wfp_markets_eth.csv")
    ap.add_argument("--prices", type=Path, default=here / "wfp_food_prices_eth.csv")
    ap.add_argument("--verify-checksums", action="store_true",
                    help="compare file SHA-256 against Data_Source.txt")
    ap.add_argument("--report", type=Path,
                    default=Path("docs/verification/import_report.txt"))
    args = ap.parse_args()

    report = ImportReport()
    started = datetime.now(timezone.utc)
    report.log(f"import started {started.isoformat()} as role app_importer")
    conn = connect(role="importer")
    try:
        markets = import_markets(conn, args.markets, report)
        import_commodities(conn, args.prices, report)
        import_prices(conn, args.prices, markets, report, args.verify_checksums)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    report.log(f"import finished in {(datetime.now(timezone.utc) - started).total_seconds():.1f}s")
    report.write(args.report)


if __name__ == "__main__":
    main()
