"""The schema Drizzle built, as one starting point."""
from pathlib import Path

from alembic import op

revision = "0001"
down_revision = None


def upgrade() -> None:
    statements = Path(__file__).with_suffix(".sql").read_text(encoding="utf-8")
    # Straight to psycopg: SQLAlchemy would read ":" and "%" in the SQL as parameters.
    op.get_bind().connection.driver_connection.execute(statements)
