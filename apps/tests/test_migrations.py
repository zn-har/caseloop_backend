"""The Python migration runner, each time on its own empty database."""
import os
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import make_conninfo

from caseloop_api.scripts.migrate import BuiltByDrizzle, migrate

OWNER_URL = os.getenv("DATABASE_URL", "postgres://caseloop:caseloop@127.0.0.1:5432/caseloop")


@pytest.fixture
def empty_database():
    name = f"migration_test_{uuid4().hex}"
    with psycopg.connect(OWNER_URL, autocommit=True) as server:
        server.execute(f"CREATE DATABASE {name}")
        try:
            yield make_conninfo(OWNER_URL, dbname=name)
        finally:
            server.execute(f"DROP DATABASE {name} WITH (FORCE)")


def test_every_table_is_protected_by_row_level_security(empty_database):
    migrate(empty_database)
    with psycopg.connect(empty_database) as owner:
        tables = dict(owner.execute("SELECT relname, relrowsecurity FROM pg_class "
                                    "WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'").fetchall())
    assert "case_members" in tables
    assert [name for name, protected in tables.items() if not protected] == []


def test_running_again_keeps_existing_data(empty_database):
    migrate(empty_database)
    with psycopg.connect(empty_database) as owner:
        owner.execute("INSERT INTO users(email, name) VALUES ('asha@migrations.test', 'Asha Rao')")
    migrate(empty_database)
    with psycopg.connect(empty_database) as owner:
        assert owner.execute("SELECT name FROM users").fetchall() == [("Asha Rao",)]


def test_the_app_role_cannot_touch_the_migration_history(empty_database):
    migrate(empty_database)
    with psycopg.connect(empty_database) as connection:
        connection.execute("SET ROLE caseloop_app")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("DELETE FROM migrations.alembic_version")


def test_a_database_built_by_drizzle_is_left_unchanged(empty_database):
    with psycopg.connect(empty_database) as owner:
        owner.execute("CREATE TABLE users (id uuid)")
    with pytest.raises(BuiltByDrizzle):
        migrate(empty_database)
    with psycopg.connect(empty_database) as owner:
        assert owner.execute("SELECT to_regnamespace('migrations')").fetchone() == (None,)
