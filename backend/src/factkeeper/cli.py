"""The factkeeper command.

It is written for agents as much as for people. Every command takes --json, never asks a
question, keeps stdout for its result, and ends with one of the exit codes below.
"""

import json
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from enum import IntEnum
from typing import Annotated, Any

import typer
from sqlalchemy import Engine
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError

from factkeeper import __version__, health, logs
from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Workspace


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1  # a bug, with a traceback on stderr
    USAGE = 2  # wrong arguments, reported by Typer
    NOT_READY = 3  # the database is unreachable or its schema is out of date


app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    help="Agent memory you can audit.",
    epilog="Exit codes: 0 ok, 1 unexpected error, 2 wrong arguments, 3 not ready.",
)

AsJson = Annotated[bool, typer.Option("--json", help="Print the result as one JSON object.")]


@contextmanager
def _database() -> Iterator[Engine]:
    engine = make_engine(Settings())
    try:
        yield engine
    finally:
        engine.dispose()


def _print_version(wanted: bool) -> None:
    if wanted:
        typer.echo(__version__)
        raise typer.Exit


@app.callback()
def main(
    version: Annotated[
        bool, typer.Option("--version", callback=_print_version, is_eager=True)
    ] = False,
) -> None:
    logs.configure("WARNING", as_json=False)


@app.command()
def init(as_json: AsJson = False) -> None:
    """Create or upgrade the database, and add the default workspace. Safe to run again."""
    with _database() as engine:
        try:
            before = migrate.current_revision(engine)
            migrate.upgrade(engine)
            with engine.begin() as connection:
                connection.execute(
                    insert(Workspace)
                    .values(slug="default", name="Default")
                    .on_conflict_do_nothing(index_elements=["slug"])
                )
            after = migrate.current_revision(engine)
        except OperationalError:
            # Explain it the way doctor does, instead of printing a driver traceback.
            _show_report(health.run_checks(engine), as_json)
            raise typer.Exit(ExitCode.NOT_READY) from None

    if as_json:
        _print_json({"revision": after, "previous_revision": before, "workspace": "default"})
    elif before == after:
        typer.echo(f"Nothing to do. The database is already at revision {after}.")
    else:
        typer.echo(f"The database went from revision {before or 'none'} to {after}.")


@app.command()
def doctor(as_json: AsJson = False) -> None:
    """Check that the database is reachable and up to date, and say what to fix."""
    with _database() as engine:
        report = health.run_checks(engine)
    _show_report(report, as_json)
    if not report.ready:
        raise typer.Exit(ExitCode.NOT_READY)


def _show_report(report: health.Report, as_json: bool) -> None:
    if as_json:
        _print_json(asdict(report))
        return
    for check in report.checks:
        typer.echo(f"{check.state:<8} {check.name:<9} {check.detail}")
        if check.fix:
            typer.echo(f"{'':<8} fix: {check.fix}")


def _print_json(value: dict[str, Any]) -> None:
    typer.echo(json.dumps(value))


if __name__ == "__main__":
    app()
