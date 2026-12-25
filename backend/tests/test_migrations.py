"""The migrations and the models describe the same database."""

from sqlalchemy import Engine, text

from factkeeper.config import Settings
from factkeeper.db import migrate
from factkeeper.db.engine import make_engine
from factkeeper.db.models import Base

# Alembic's own comparison skips check constraints, and those carry the trust rules.
DESCRIBE = {
    "columns": """
        SELECT attrelid::regclass::text, attname, format_type(atttypid, atttypmod), attnotnull,
               attidentity, pg_get_expr(adbin, adrelid)
        FROM pg_attribute JOIN pg_class ON pg_class.oid = attrelid
        LEFT JOIN pg_attrdef ON (adrelid, adnum) = (attrelid, attnum)
        WHERE relnamespace = 'public'::regnamespace AND relkind = 'r'
          AND attnum > 0 AND NOT attisdropped""",
    "constraints": """
        SELECT conrelid::regclass::text, conname, pg_get_constraintdef(oid)
        FROM pg_constraint WHERE connamespace = 'public'::regnamespace""",
    "indexes": "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = 'public'",
}


def describe(engine: Engine) -> dict[str, set[tuple[object, ...]]]:
    with engine.connect() as connection:
        found = {
            kind: {tuple(row) for row in connection.execute(text(query))}
            for kind, query in DESCRIBE.items()
        }
    return {kind: {r for r in rows if r[0] != "alembic_version"} for kind, rows in found.items()}


def test_migrations_build_exactly_what_the_models_describe(
    engine: Engine, empty_database: Settings
) -> None:
    from_models = make_engine(empty_database)
    with from_models.begin() as connection:
        connection.execute(text("CREATE EXTENSION vector"))
    Base.metadata.create_all(from_models)
    migrated, modelled = describe(engine), describe(from_models)
    from_models.dispose()
    for kind in DESCRIBE:
        assert migrated[kind] == modelled[kind], kind


def test_vectors_stay_inside_their_rows(engine: Engine) -> None:
    """The models cannot say this, and nothing but the speed of a search would show it."""
    query = """
        SELECT attrelid::regclass::text, attstorage FROM pg_attribute
        WHERE atttypid = 'vector'::regtype AND attrelid::regclass::text IN ('passages', 'facts')"""
    with engine.connect() as connection:
        found = {tuple(row) for row in connection.execute(text(query))}
    assert found == {("passages", "p"), ("facts", "p")}


def test_every_migration_can_be_undone(empty_database: Settings) -> None:
    engine = make_engine(empty_database)
    migrate.upgrade(engine)
    first = describe(engine)
    migrate.downgrade(engine, "base")
    assert describe(engine) == {"columns": set(), "constraints": set(), "indexes": set()}
    migrate.upgrade(engine)
    assert describe(engine) == first
    engine.dispose()
