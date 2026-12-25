"""The role of the running service cannot change the rules, nor what has happened.

That it can do its own work is not tested here: test_people.py and test_cli.py run all of it with
this role.
"""

from collections.abc import Iterator

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from conftest import as_service
from factkeeper.config import Settings
from factkeeper.db import migrate, rights
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Base

INSUFFICIENT_PRIVILEGE = "42501"


@pytest.fixture(scope="module")
def service_role(database: Settings) -> Iterator[Engine]:
    engine = make_engine(as_service(database))
    yield engine
    engine.dispose()


@pytest.mark.parametrize(
    "statement",
    [
        "UPDATE audit_events SET actor = 'x'",
        "DELETE FROM audit_events",
        "TRUNCATE audit_events",
        "UPDATE signatures SET document = 'x'",
        "DELETE FROM facts",
        "DELETE FROM documents",
        "DELETE FROM members",
        # It would take everything else along.
        "DELETE FROM workspaces",
        "ALTER TABLE audit_events DISABLE TRIGGER ALL",
        "SET session_replication_role = replica",
        "DROP TRIGGER facts_keep_what_a_person_decided ON facts",
        "ALTER TABLE facts DROP CONSTRAINT ck_facts_person_signed",
        "UPDATE alembic_version SET version_num = '0000'",
        "CREATE TABLE mine (id int)",
        "SET ROLE factkeeper",
    ],
)
def test_the_service_cannot(service_role: Engine, statement: str) -> None:
    with service_role.connect() as connection, pytest.raises(ProgrammingError) as refused:
        connection.execute(text(statement))
    assert getattr(refused.value.orig, "sqlstate", None) == INSUFFICIENT_PRIVILEGE


def test_a_new_password_replaces_the_old_one(empty_database: Settings) -> None:
    owner = make_engine(empty_database)
    migrate.upgrade(owner)
    owner.dispose()
    before, after = make_engine(as_service(empty_database)), make_engine(as_service(empty_database))
    with after.connect() as connection:
        assert str(connection.scalar(text("SELECT current_user"))).endswith("_service")
    with pytest.raises(OperationalError, match="password authentication failed"):
        before.connect()
    before.dispose()
    after.dispose()


def test_every_table_has_its_line() -> None:
    known = {*rights.ADDS, *rights.ADDS_AND_CHANGES, "workspaces"}
    assert known == set(Base.metadata.tables)
