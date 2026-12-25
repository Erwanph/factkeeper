"""Can Factkeeper work right now? Shared by `factkeeper doctor` and GET /health/ready."""

from dataclasses import dataclass, replace
from typing import Literal

import httpx2 as httpx
import structlog
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError

from factkeeper import __version__
from factkeeper.db import migrate

log = structlog.get_logger(__name__)

CHECKS = ("database", "vector", "schema")
START_SERVICE = "Start it with `docker compose up -d --wait`, or correct FACTKEEPER_URL."
START_DATABASE = "Start it with `docker compose up -d db`, or correct FACTKEEPER_DATABASE_URL."


@dataclass(frozen=True)
class Check:
    name: str
    state: Literal["ok", "failed", "skipped"]
    detail: str
    fix: str | None = None


@dataclass(frozen=True)
class Report:
    ready: bool
    version: str
    checks: list[Check]


def run_checks(engine: Engine) -> Report:
    """Run the checks in order. Each one needs the one before it, so a failure ends the run."""
    done: list[Check] = []
    for check in (_database, _vector, _schema):
        done.append(check(engine))
        if done[-1].state == "failed":
            break
    return _report(done)


def no_answer(seconds: float) -> Report:
    """The report for a database that keeps us waiting longer than the caller will wait."""
    detail = f"no answer within {seconds:g} seconds"
    log.warning("the database does not answer", waited_s=seconds)
    return _report([Check("database", "failed", detail, START_DATABASE)])


def for_strangers(report: Report) -> Report:
    """Whether it works, without what an attacker would look up: versions, names and reasons."""
    checks = [Check(check.name, check.state, "") for check in report.checks]
    return Report(report.ready, "", checks)


def ask_service(url: str) -> Report | None:
    """The report of a running service, or nothing when none answers."""
    try:
        answer = httpx.get(f"{url}/health/ready", timeout=10)
        found = answer.json()
        checks = [Check(**check) for check in found["checks"]]
    except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
        log.info("the service does not answer", error=str(error))
        return None
    version = f", version {found['version']}" if found["version"] else ""
    service = Check("service", "ok", f"{url}{version}")
    return Report(found["ready"], found["version"], [service, *checks])


def without_service(url: str, database: Report) -> Report:
    service = Check("service", "failed", f"no answer from {url}", START_SERVICE)
    return replace(database, ready=False, checks=[service, *database.checks])


def _report(done: list[Check]) -> Report:
    last = done[-1]
    skipped = [
        Check(name, "skipped", f"waits for the {last.name} check") for name in CHECKS[len(done) :]
    ]
    return Report(last.state == "ok", __version__, done + skipped)


def _database(engine: Engine) -> Check:
    try:
        with engine.connect() as connection:
            version, role = connection.execute(
                text("SELECT current_setting('server_version'), current_user")
            ).one()
    except OperationalError as error:
        # The driver's message names the host and the user, so it goes to the log only.
        log.warning("cannot connect to the database", error=str(error.orig))
        return Check("database", "failed", "cannot connect", START_DATABASE)
    return Check("database", "ok", f"PostgreSQL {version.split()[0]}, as {role}")


def _vector(engine: Engine) -> Check:
    with engine.connect() as connection:
        version = connection.scalar(
            text("SELECT extversion FROM pg_extension WHERE extname = 'vector'")
        )
    if version is None:
        return Check("vector", "failed", "pgvector is not enabled", "Run `factkeeper init`.")
    return Check("vector", "ok", f"pgvector {version}")


def _schema(engine: Engine) -> Check:
    """Newer tables are fine, because a migration only adds. So the version before goes on working
    while a new one is on its way in, and it can come back."""
    current, needed = migrate.current_revision(engine), migrate.head_revision()
    if current and not migrate.is_known(current):
        return Check("schema", "ok", f"revision {current}, newer than this version")
    if current != needed:
        detail = f"at revision {current or 'none'}, this version needs {needed}"
        return Check("schema", "failed", detail, "Run `factkeeper init`.")
    return Check("schema", "ok", f"revision {current}")
