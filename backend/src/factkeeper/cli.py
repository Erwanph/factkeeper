"""The factkeeper command.

It is written for agents as much as for people. Every command takes --json, never asks a
question, keeps stdout for its result, and ends with one of the exit codes below.
"""

import io
import json
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from enum import IntEnum
from pathlib import Path
from typing import Annotated, Any

import typer

from factkeeper import __version__
from factkeeper.client import syncing
from factkeeper.client.http import Client, Unreachable
from factkeeper.config import Settings
from factkeeper.contract import Proposal
from factkeeper.errors import Refused


class ExitCode(IntEnum):
    OK = 0
    ERROR = 1  # a bug, with a traceback on stderr
    USAGE = 2  # wrong arguments, reported by Typer
    NOT_READY = 3  # the service or the database does not answer, or needs `factkeeper init`
    REFUSED = 4  # understood, but not possible or not allowed. The message says what to do
    NOT_SIGNED = 5  # `factkeeper verify` found something that no person signed


app = typer.Typer(
    no_args_is_help=True,
    add_completion=False,
    pretty_exceptions_enable=False,
    help="Agent memory you can audit.",
    epilog="Exit codes: 0 ok, 1 unexpected error, 2 wrong arguments, 3 not ready, 4 refused,"
    " 5 not signed.",
)

AsJson = Annotated[bool, typer.Option("--json", help="Print the result as one JSON object.")]
Budget = Annotated[int, typer.Option(min=100, max=8000, help="Most tokens to return.")]


@contextmanager
def _service(as_json: bool) -> Iterator[Client]:
    """Talk to the service, and turn what can go wrong into a message and an exit code."""
    try:
        with Client(Settings(), "cli") as client:
            yield client
    except Unreachable as error:
        hint = "Start it with `docker compose up -d --wait`, or correct FACTKEEPER_URL."
        _fail(str(error), hint, ExitCode.NOT_READY, as_json)
    except Refused as error:
        _fail(error.message, error.hint, ExitCode.REFUSED, as_json)


def _fail(message: str, hint: str, code: ExitCode, as_json: bool) -> None:
    if as_json:
        _print_json({"error": message, "hint": hint})
    else:
        typer.echo(f"{message} {hint}".strip(), err=True)
    raise typer.Exit(code)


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
    """Agent memory you can audit."""


# init and doctor look at the database themselves. Loading that code takes longer than a whole
# recall, so it lives in its own module and no other command waits for it.


@app.command()
def init(as_json: AsJson = False) -> None:
    """Create or upgrade the database, and add the default workspace. Safe to run again."""
    from factkeeper import setup

    before, after, report = setup.init()
    if report is not None:
        _show_checks(report, as_json)
        raise typer.Exit(ExitCode.NOT_READY)
    if as_json:
        _print_json({"revision": after, "previous_revision": before, "workspace": "default"})
    elif before == after:
        typer.echo(f"Nothing to do. The database is already at revision {after}.")
    else:
        typer.echo(f"The database went from revision {before or 'none'} to {after}.")


@app.command()
def doctor(as_json: AsJson = False) -> None:
    """Check that the service and its database work, and say what to fix."""
    from factkeeper import setup

    report = setup.doctor()
    _show_checks(report, as_json)
    if not report["ready"]:
        raise typer.Exit(ExitCode.NOT_READY)


@app.command()
def add(
    folder: Annotated[Path, typer.Argument(exists=True, file_okay=False, resolve_path=True)],
    name: Annotated[str | None, typer.Option(help="The scope to recall from later.")] = None,
    as_json: AsJson = False,
) -> None:
    """Take in the documents of a folder. Run it again to update.

    Reads Markdown and plain text, follows .gitignore, and refuses files that hold a secret.
    """
    with _service(as_json) as client:
        _show_results([syncing.send_folder(client, folder, name)], as_json)


@app.command()
def sync(
    scope: Annotated[str | None, typer.Argument(help="Leave out for all of them.")] = None,
    as_json: AsJson = False,
) -> None:
    """Bring folders that were added from this computer up to date."""
    with _service(as_json) as client:
        scopes = [s for s in client.scopes() if scope in (None, s["name"])]
        if scope is not None and not scopes:
            raise Refused(f"There is no scope called {scope!r}.", "See `factkeeper scopes`.")
        folders = {s["name"]: path for s in scopes if (path := syncing.path_of(s["uri"]))}
        if scope is not None and not folders:
            raise Refused(f"The folder of {scope!r} is not on this computer.")
        results = [syncing.send_folder(client, path, name) for name, path in folders.items()]
        _show_results(results, as_json)


@app.command()
def recall(
    question: str,
    budget: Budget = 800,
    scope: Annotated[str | None, typer.Option(help="Only this project.")] = None,
    as_of: Annotated[
        datetime | None, typer.Option(formats=["%Y-%m-%d"], help="What was true on this day.")
    ] = None,
    as_json: AsJson = False,
) -> None:
    """Search the memory. Each passage comes with a citation such as [P12]."""
    with _service(as_json) as client:
        answer = client.recall(question, budget, scope, as_of.date() if as_of else None)
    _print_json(answer) if as_json else typer.echo(answer["text"])


@app.command(name="open")
def open_(handle: str, budget: Budget = 1500, as_json: AsJson = False) -> None:
    """Read the text around a citation, with its file and line numbers."""
    with _service(as_json) as client:
        opened = client.open_source(handle, budget)
    _print_json(opened) if as_json else typer.echo(opened["text"])


@app.command()
def history(about: str, budget: Budget = 800, as_json: AsJson = False) -> None:
    """Show what was true about one thing over time. Takes a name, or a fact such as F12."""
    with _service(as_json) as client:
        found = client.history(about, budget)
    _print_json(found) if as_json else typer.echo(found["text"])


@app.command()
def propose(
    subject: Annotated[str, typer.Argument(help="The full name of a thing.")],
    relation: Annotated[str, typer.Argument(help='Such as "runs on" or "was chosen because".')],
    object_: Annotated[str, typer.Argument(metavar="OBJECT", help="A thing, value or reason.")],
    evidence: Annotated[
        str, typer.Option(help="The exact words it is based on, or a citation such as P12.")
    ],
    scope: Annotated[str | None, typer.Option(help="The project it belongs to.")] = None,
    since: Annotated[
        datetime | None, typer.Option(formats=["%Y-%m-%d"], help="The first day it was true.")
    ] = None,
    replaces: Annotated[str | None, typer.Option(help="An outdated fact, such as F12.")] = None,
    as_json: AsJson = False,
) -> None:
    """Propose a fact. It counts only after a person has approved it in the web app."""
    day = since.date() if since else None
    proposal = Proposal(subject, relation, object_, evidence, scope, day, replaces)
    with _service(as_json) as client:
        proposed = client.propose(proposal)
    _print_json(proposed) if as_json else typer.echo(proposed["text"])


@app.command()
def review(as_json: AsJson = False) -> None:
    """List what waits for a decision. Decide in the web app, where a person signs in."""
    with _service(as_json) as client:
        waiting = client.proposals()
    if as_json:
        _print_json({"proposals": waiting})
        return
    for fact in waiting:
        typer.echo(f"[{fact['handle']}] {fact['statement']} ({fact['when']})")
        for quote in fact["quotes"][:1]:
            typer.echo(f"  {quote['scope']}: {quote['path']}:{quote['first_line']}")
    typer.echo(f"{len(waiting)} waiting." if waiting else "Nothing is waiting.")


@app.command()
def extract(
    scope: str,
    most: Annotated[int, typer.Option(min=1, help="Stop after so many requests.")] = 1000,
    as_json: AsJson = False,
) -> None:
    """Let a model read the documents of a scope for facts. Needs a key for OpenRouter.

    Every request is saved, so it can be stopped at any time and run again. Text that did not change
    is not read twice.
    """
    with _service(as_json) as client:
        for number in range(1, most + 1):
            step = client.extract(scope)
            if as_json:
                _print_json(step)
            elif step["passages"]:
                dropped = sum(step["dropped"].values())
                typer.echo(
                    f"{number}: {step['facts']} facts from {step['passages']} passages,"
                    f" {dropped} dropped, {step['left']} passages left"
                )
            elif step["compared"]:
                typer.echo(f"{number}: compared {step['compared']} pairs of facts")
            if not step["passages"] and not step["compared"]:
                break


@app.command()
def export(
    scope: Annotated[str | None, typer.Option(help="Only this project.")] = None,
) -> None:
    """Print every trusted fact with its sources, as one JSON object per line."""
    with _service(as_json=True) as client:
        for fact in client.export(scope):
            _print_json(fact)


@app.command()
def verify(
    key: Annotated[
        list[str] | None,
        typer.Option(help="Accept only this fingerprint. Can be given more than once."),
    ] = None,
    as_json: AsJson = False,
) -> None:
    """Check on this computer that a person signed what counts as approved.

    Compare the fingerprint with the one the web app shows on the Access page.
    """
    # Checking signatures needs a library that no other command loads.
    from factkeeper.client import verifying

    with _service(as_json) as client:
        signed, facts, scopes = client.signatures(), client.export(None), client.scopes()
    report = verifying.verify(signed, facts, scopes, Settings().web_origin, key or ())
    if as_json:
        _print_json(asdict(report))
    else:
        for one in report.keys:
            typer.echo(
                f"key {one.fingerprint}  {one.signed_by}, {one.decisions} decisions in"
                f" {one.documents} signatures, the last on {one.last}"
            )
        typer.echo(f"{report.approved} approved facts, {report.unreviewed} that a rule trusts")
        for problem in report.problems:
            typer.echo(f"  {problem}", err=True)
        typer.echo("Something is not signed." if report.problems else "Everything is signed.")
    if report.problems:
        raise typer.Exit(ExitCode.NOT_SIGNED)


@app.command()
def invite(
    name: str,
    role: Annotated[str, typer.Option(help="owner, reviewer or reader")] = "owner",
    as_json: AsJson = False,
) -> None:
    """Make a link that lets somebody create a passkey. Needs the database, like init.

    The first owner of a service that others can reach needs one. Later, owners invite people in the
    web app.
    """
    from factkeeper import setup

    link = setup.invite(name, role)
    _print_json({"link": link}) if as_json else typer.echo(link)


@app.command()
def scopes(as_json: AsJson = False) -> None:
    """List what was added."""
    with _service(as_json) as client:
        listed = client.scopes()
    if as_json:
        _print_json({"scopes": listed})
    for scope in [] if as_json else listed:
        typer.echo(f"{scope['name']:<24} {scope['documents']:>5} documents  {scope['uri']}")


@app.command()
def mcp() -> None:
    """Serve the MCP tools over stdin and stdout, for agents that start their own servers."""
    # The MCP library takes a second to load, and no other command needs it.
    from factkeeper.client import stdio

    stdio.serve(Settings())


def _show_results(results: list[syncing.Result], as_json: bool) -> None:
    if as_json:
        _print_json({"scopes": [asdict(result) for result in results]})
        return
    for r in results:
        gone = f", {len(r.retired)} gone" if r.retired else ""
        typer.echo(f"{r.scope}: {r.stored} new or changed, {r.unchanged} unchanged{gone}")
        for path, reason in r.refused.items():
            typer.echo(f"  not stored: {path} ({reason})", err=True)


def _show_checks(report: dict[str, Any], as_json: bool) -> None:
    if as_json:
        _print_json(report)
        return
    for check in report["checks"]:
        typer.echo(f"{check['state']:<8} {check['name']:<9} {check['detail']}")
        if check["fix"]:
            typer.echo(f"{'':<8} fix: {check['fix']}")


def _print_json(value: dict[str, Any]) -> None:
    typer.echo(json.dumps(value))


def run() -> None:
    """Where the command starts. Windows gives a pipe an old code page, and an arrow in a document
    would then end the command with an error. Agents read pipes, so what goes out is always UTF-8.
    """
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding="utf-8")
    app()


if __name__ == "__main__":
    run()
