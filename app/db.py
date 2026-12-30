"""Database connection helpers for the Ethiopian Market Price Monitor.

Connection parameters come from the environment (kept OUTSIDE the repo):

    PGHOST     default "localhost"   (a unix-socket directory also works)
    PGPORT     default "5432"
    PGUSER     default "postgres"    (superuser used for setup/verification)
    PGPASSWORD optional
    MONITOR_DB default "monitor_db"

Application roles (app_analyst / app_reviewer / app_importer) are used
via SET ROLE after login, so every privilege check genuinely applies.
"""
from __future__ import annotations

import os

import psycopg

APP_ROLES = {
    "analyst": "app_analyst",
    "reviewer": "app_reviewer",
    "importer": "app_importer",
}


def dsn(dbname: str | None = None) -> str:
    host = os.getenv("PGHOST", "localhost")
    port = os.getenv("PGPORT", "5432")
    user = os.getenv("PGUSER", "postgres")
    pwd = os.getenv("PGPASSWORD")
    dbname = dbname or os.getenv("MONITOR_DB", "monitor_db")
    parts = [f"host={host}", f"port={port}", f"user={user}", f"dbname={dbname}"]
    if pwd:
        parts.append(f"password={pwd}")
    return " ".join(parts)


def connect(dbname: str | None = None, role: str | None = None) -> psycopg.Connection:
    """Open a connection; if `role` is given ("analyst"/"reviewer"/"importer"),
    SET ROLE to the corresponding database role so that the least-privilege
    grants of sql/02_roles.sql really apply to this session."""
    conn = psycopg.connect(dsn(dbname))
    if role is not None:
        if role not in APP_ROLES:
            raise ValueError(f"unknown application role: {role}")
        # role names are identifiers: taken from the fixed allowlist above,
        # never from user input
        conn.execute(f"SET ROLE {APP_ROLES[role]}")
    return conn


def find_pg_tool(name: str) -> str:
    """Locate pg_dump/pg_restore: PATH first, then the pgserver bundle
    (development environments without a system-wide PostgreSQL install)."""
    import shutil

    path = shutil.which(name)
    if path:
        return path
    try:
        import pgserver  # type: ignore

        cand = os.path.join(os.path.dirname(pgserver.__file__), "pginstall", "bin", name)
        if os.path.exists(cand):
            return cand
    except ImportError:
        pass
    raise FileNotFoundError(f"{name} not found on PATH or pgserver bundle")
