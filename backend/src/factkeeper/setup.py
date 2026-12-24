"""What `factkeeper init` and `factkeeper doctor` do. No other command needs the database."""

from dataclasses import asdict
from typing import Any

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError

from factkeeper import health, logs
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Workspace


def init() -> tuple[str | None, str | None, dict[str, Any] | None]:
    """The revisions before and after, and a report when the database cannot be reached."""
    logs.configure("WARNING", as_json=False)
    engine = make_engine(Settings())
    try:
        before = migrate.current_revision(engine)
        migrate.upgrade(engine)
        with engine.begin() as connection:
            connection.execute(
                insert(Workspace)
                .values(slug="default", name="Default")
                .on_conflict_do_nothing(index_elements=["slug"])
            )
        return before, migrate.current_revision(engine), None
    except OperationalError:
        # Explain it the way doctor does, instead of printing a driver traceback.
        return None, None, asdict(health.run_checks(engine))
    finally:
        engine.dispose()


def doctor() -> dict[str, Any]:
    logs.configure("WARNING", as_json=False)
    settings = Settings()
    report = health.ask_service(settings.url)
    if report is None:
        # Without the service, look at the database from here. It is the usual reason.
        engine = make_engine(settings)
        report = health.without_service(settings.url, health.run_checks(engine))
        engine.dispose()
    return asdict(report)
