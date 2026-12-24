"""Bring a database up to date: app role, tables, then row-level security.

    npm run db:migrate

Connects as the owner role through DATABASE_URL. Safe to run again at any time.
"""
import os
import sys
from pathlib import Path

import psycopg
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

LOCAL_OWNER_URL = "postgres://caseloop:caseloop@127.0.0.1:5432/caseloop"
DB_FOLDER = Path(__file__).resolve().parents[1] / "db"
MIGRATIONS = DB_FOLDER / "migrations"
POLICIES = DB_FOLDER / "policies.sql"

# Not the table owner, so row-level security applies to it. The owner bypasses
# those policies and must never serve requests.
APP_ROLE = """
DO $bootstrap$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'caseloop_app') THEN
    CREATE ROLE caseloop_app LOGIN PASSWORD 'caseloop_app';
  END IF;
END
$bootstrap$;
GRANT USAGE ON SCHEMA public TO caseloop_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO caseloop_app;
ALTER DEFAULT PRIVILEGES IN SCHEMA public GRANT USAGE, SELECT ON SEQUENCES TO caseloop_app;
CREATE SCHEMA IF NOT EXISTS migrations;
"""

# After the policies, because they create the app schema and its functions.
APP_GRANTS = """
GRANT USAGE ON SCHEMA app TO caseloop_app;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO caseloop_app;
GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO caseloop_app;
GRANT EXECUTE ON ALL FUNCTIONS IN SCHEMA app TO caseloop_app;
"""


class BuiltByDrizzle(Exception):
    pass


def refuse_drizzle_database(owner: psycopg.Connection) -> None:
    has_tables, has_history = owner.execute(
        "SELECT to_regclass('public.users') IS NOT NULL, to_regclass('migrations.alembic_version') IS NOT NULL"
    ).fetchone()
    if has_tables and not has_history:
        raise BuiltByDrizzle("This database was built by the old Drizzle migrations. Nothing was changed. "
                             "Reset it, or point DATABASE_URL at an empty database.")


def upgrade_tables(owner_url: str) -> None:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS).replace("%", "%%"))
    engine = create_engine("postgresql+psycopg://", creator=lambda: psycopg.connect(owner_url), poolclass=NullPool)
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")


def migrate(owner_url: str) -> None:
    # Autocommit, because policies.sql opens and commits its own transaction.
    with psycopg.connect(owner_url, autocommit=True) as owner:
        refuse_drizzle_database(owner)
        owner.execute(APP_ROLE)
        upgrade_tables(owner_url)
        owner.execute(POLICIES.read_text(encoding="utf-8"))
        owner.execute(APP_GRANTS)


def main() -> int:
    try:
        migrate(os.environ.get("DATABASE_URL") or LOCAL_OWNER_URL)
    except BuiltByDrizzle as refusal:
        print(refusal, file=sys.stderr)
        return 1
    print("Tables and row-level security are up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
