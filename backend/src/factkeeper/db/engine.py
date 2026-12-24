"""How Factkeeper connects to Postgres."""

from sqlalchemy import Engine, create_engine

from factkeeper.config import Settings


def make_engine(settings: Settings) -> Engine:
    return create_engine(
        settings.database_url.get_secret_value(),
        # Neon and Cloud Run both drop idle connections. Test each one before using it.
        pool_pre_ping=True,
        # A Neon database that went to sleep needs a moment to wake up.
        connect_args={"connect_timeout": 10, "application_name": "factkeeper"},
    )
