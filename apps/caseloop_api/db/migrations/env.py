"""Runs migrations on the connection that scripts/migrate.py hands over."""
from alembic import context

connection = context.config.attributes.get("connection")
if connection is None:
    # A bare `alembic upgrade` would skip the app role, the grants and row-level security.
    raise SystemExit("Run migrations with: python -m caseloop_api.scripts.migrate")

# The history sits outside `public`, where caseloop_app is granted write access to every table.
context.configure(connection=connection, version_table_schema="migrations")
with context.begin_transaction():
    context.run_migrations()
