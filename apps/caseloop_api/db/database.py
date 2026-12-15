import os
from collections.abc import Iterator
from contextlib import contextmanager
from uuid import UUID

from psycopg import Connection
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


def create_pool() -> ConnectionPool:
    conninfo = os.environ.get(
        "DATABASE_APP_URL",
        "postgresql://caseloop_app:caseloop_app@127.0.0.1:5432/caseloop",
    )
    if conninfo_to_dict(conninfo).get("user") != "caseloop_app":
        raise ValueError("DATABASE_APP_URL must connect as caseloop_app.")
    return ConnectionPool(
        conninfo, kwargs={"row_factory": dict_row, "connect_timeout": 5}, open=False,
        min_size=0, max_size=10, timeout=5,
    )


@contextmanager
def with_rls(pool: ConnectionPool, user_id: UUID) -> Iterator[Connection]:
    with pool.connection() as connection, connection.transaction():
        # Account and case reads use the non-elevated membership policies for every role.
        connection.execute(
            "SELECT set_config('app.user_id', %s, true), "
            "set_config('app.user_role', 'client', true)",
            (str(user_id),),
        )
        yield connection


@contextmanager
def with_service(pool: ConnectionPool) -> Iterator[Connection]:
    """The server's elevated context (policies.sql: 'service').

    Only auth uses it, for the steps that happen before anyone is signed in:
    finding an account by email, reading a session cookie, and single-use tokens.
    Never open it with anything a request supplied as the role.
    """
    with pool.connection() as connection, connection.transaction():
        connection.execute("SELECT set_config('app.user_id', '', true), set_config('app.user_role', 'service', true)")
        yield connection
