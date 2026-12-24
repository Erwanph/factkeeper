"""Alembic entry point, used by `factkeeper init` and by `uv run alembic`."""

from alembic import context
from sqlalchemy import Connection

from factkeeper.config import Settings
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Base


def migrate(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata)
    with context.begin_transaction():
        context.run_migrations()


# factkeeper.db.migrate passes its own connection. The alembic command line does not.
given: Connection | None = context.config.attributes.get("connection")
if given is not None:
    migrate(given)
else:
    with make_engine(Settings()).begin() as own:
        migrate(own)
