"""What the running service may do in the database.

`factkeeper init` works as the owner of the tables. The service gets a role of its own that owns
nothing. So a bug in it, or somebody who gets hold of its password, cannot switch off a trigger,
drop a constraint, or rewrite what happened. A new table needs a line here. The tests run the whole
service with this role, so they notice when it is missing.
"""

from typing import Any

from psycopg import sql
from sqlalchemy import Connection

# What happened stays as it was written down.
ADDS = ("audit_events", "signatures", "recalls", "model_calls")
ADDS_AND_CHANGES = (
    "access_requests",
    "api_tokens",
    "challenges",
    "documents",
    "entities",
    "entity_aliases",
    "fact_pairs",
    "fact_quotes",
    "facts",
    "invitations",
    "members",
    "passages",
    "passkeys",
    "sign_ins",
    "sources",
)
# A sign-in that ended, a challenge that was answered, an account that is in or gave up, and the
# second of two names for one thing.
DELETES = ("sign_ins", "challenges", "access_requests", "entities")


def give(connection: Connection, role: str, password: str) -> None:
    """Create the role, or bring it up to date. Safe to run again."""
    database: Any = connection.connection.driver_connection
    name = sql.Identifier(role)
    known = database.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (role,)).fetchone()

    def run(statement: str, **parts: sql.Composable) -> None:
        database.execute(sql.SQL(statement).format(role=name, **parts))

    def tables(names: tuple[str, ...]) -> sql.Composed:
        return sql.SQL(", ").join(map(sql.Identifier, names))

    # The password goes in as it is, because Neon does not take one that is hashed already.
    change = "ALTER" if known else "CREATE"
    run(change + " ROLE {role} LOGIN PASSWORD {password}", password=sql.Literal(password))
    run("REVOKE ALL ON ALL TABLES IN SCHEMA public FROM {role}")
    run("GRANT USAGE ON SCHEMA public TO {role}")
    run("GRANT SELECT ON ALL TABLES IN SCHEMA public TO {role}")
    run("GRANT INSERT ON {tables} TO {role}", tables=tables(ADDS + ADDS_AND_CHANGES))
    run("GRANT UPDATE ON {tables} TO {role}", tables=tables(ADDS_AND_CHANGES))
    run("GRANT DELETE ON {tables} TO {role}", tables=tables(DELETES))
    # Locking the row of a workspace takes the right to change something in it.
    run("GRANT UPDATE (name) ON workspaces TO {role}")
