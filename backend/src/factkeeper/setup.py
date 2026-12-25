"""What `factkeeper init`, `doctor` and `invite` do. No other command needs the database."""

from dataclasses import asdict
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError

from factkeeper import accounts, audit, health, logs
from factkeeper.config import Settings
from factkeeper.db import migrate, rights
from factkeeper.db.engine import make_engine, transaction
from factkeeper.db.models import Workspace


def init() -> tuple[str | None, str | None, dict[str, Any] | None]:
    """The revisions before and after, and a report when the database cannot be reached."""
    logs.configure("WARNING", as_json=False)
    settings = Settings()
    engine = make_engine(settings)
    try:
        before = migrate.current_revision(engine)
        migrate.upgrade(engine)
        with engine.begin() as connection:
            connection.execute(
                insert(Workspace)
                .values(slug="default", name="Default")
                .on_conflict_do_nothing(index_elements=["slug"])
            )
            if settings.service_password and settings.service_password.get_secret_value():
                password = settings.service_password.get_secret_value()
                rights.give(connection, settings.service_role, password)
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


def invite(name: str, role: str) -> str:
    """Whoever can open the database can do this. It shows in the activity log."""
    logs.configure("WARNING", as_json=False)
    settings = Settings()
    engine = make_engine(settings)
    try:
        with transaction(engine) as session:
            workspace = session.scalars(
                select(Workspace.id).where(Workspace.slug == settings.open_workspace)
            ).one()
            code = accounts.invite(session, workspace, name, role)
            audit.note(session, workspace, "system", "factkeeper invite", "invite", name, role=role)
    finally:
        engine.dispose()
    # What follows the "#" stays in the browser, so the code is in no log on the way.
    return f"{settings.web_origin}/join#{code}"
