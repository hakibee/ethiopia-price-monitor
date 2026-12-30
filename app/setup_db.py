"""Create monitor_db from an empty PostgreSQL instance (repeatable setup).

Usage:
    python -m app.setup_db            # create if missing
    python -m app.setup_db --reset    # drop and recreate from scratch

Steps:
 1. create the NOLOGIN owner role monitor_owner and the three app roles
 2. create database monitor_db if it does not exist
 3. apply sql/01_schema.sql and sql/03_views_triggers.sql as monitor_owner
 4. apply sql/02_roles.sql (grants) as superuser
 5. seed app_user (analyst1 / reviewer1)
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import psycopg

from .db import connect

REPO = Path(__file__).resolve().parent.parent
SQL_DIR = REPO / "sql"

CREATE_ROLES = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'monitor_owner') THEN
        CREATE ROLE monitor_owner NOLOGIN;
    END IF;
    -- LOGIN roles authenticate over the local socket in the lab without
    -- passwords; in production assign passwords with
    --   ALTER ROLE app_analyst PASSWORD '...'   (kept outside the repository)
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_analyst') THEN
        CREATE ROLE app_analyst LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_reviewer') THEN
        CREATE ROLE app_reviewer LOGIN;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'app_importer') THEN
        CREATE ROLE app_importer LOGIN;
    END IF;
    -- make sure previous NOLOGIN incarnations are usable for the tests
    ALTER ROLE app_analyst LOGIN;
    ALTER ROLE app_reviewer LOGIN;
    ALTER ROLE app_importer LOGIN;
END
$$;
"""


def database_exists(conn: psycopg.Connection, name: str) -> bool:
    row = conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone()
    return row is not None


def run_sql_file(conn: psycopg.Connection, path: Path) -> None:
    conn.execute(path.read_text(encoding="utf-8"))


def setup(reset: bool = False) -> None:
    dbname = os.getenv("MONITOR_DB", "monitor_db")
    admin = connect(dbname="postgres")
    admin.autocommit = True

    if reset:
        admin.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = %s AND pid <> pg_backend_pid()",
            (dbname,),
        )
        admin.execute(f"DROP DATABASE IF EXISTS {dbname}")
    admin.execute(CREATE_ROLES)

    if not database_exists(admin, dbname):
        admin.execute(f"CREATE DATABASE {dbname} OWNER monitor_owner")
        print(f"[setup] created database {dbname}")
    elif reset:
        print(f"[setup] recreated database {dbname}")
    else:
        print(f"[setup] database {dbname} already exists - applying schema files")
    admin.close()

    # schema objects as the owner role
    db = connect(dbname=dbname)
    db.execute("SET ROLE monitor_owner")
    run_sql_file(db, SQL_DIR / "01_schema.sql")
    run_sql_file(db, SQL_DIR / "03_views_triggers.sql")
    db.commit()

    # grants as superuser, then seed the CLI user directory
    run_sql_file(db, SQL_DIR / "02_roles.sql")
    db.execute(
        """
        INSERT INTO app_user (username, display_name, role_name) VALUES
            ('analyst1',  'Analyst One',  'analyst'),
            ('reviewer1', 'Reviewer One', 'reviewer')
        ON CONFLICT (username) DO NOTHING
        """
    )
    db.commit()
    db.close()
    print(f"[setup] schema, views, triggers, roles and seed users are in place in {dbname}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--reset", action="store_true", help="drop and recreate monitor_db")
    args = ap.parse_args()
    try:
        setup(reset=args.reset)
    except psycopg.OperationalError as exc:
        print(f"[setup] cannot reach PostgreSQL: {exc}", file=sys.stderr)
        raise SystemExit(2)


if __name__ == "__main__":
    main()
