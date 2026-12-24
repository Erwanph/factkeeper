"""What reading facts needs: search over facts, keys for names, and pairs of facts to compare.

No version could fill these tables yet, so the new columns need no default.

Revision: 0003
Follows: 0002
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "fact_pairs",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("older_id", sa.BigInteger(), nullable=False),
        sa.Column("newer_id", sa.BigInteger(), nullable=False),
        sa.Column("verdict", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "verdict IN ('same', 'replaced', 'contradiction', 'fine')",
            name=op.f("ck_fact_pairs_verdict"),
        ),
        sa.CheckConstraint("older_id < newer_id", name=op.f("ck_fact_pairs_order")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "newer_id"],
            ["facts.workspace_id", "facts.id"],
            name=op.f("fk_fact_pairs_workspace_id_newer_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "older_id"],
            ["facts.workspace_id", "facts.id"],
            name=op.f("fk_fact_pairs_workspace_id_older_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "older_id", "newer_id", name=op.f("pk_fact_pairs")),
    )
    op.drop_constraint(op.f("uq_entities_workspace_id_kind_name"), "entities", type_="unique")
    op.create_check_constraint(
        op.f("ck_entities_kind"),
        "entities",
        "kind IN ('person', 'team', 'system', 'tool', 'decision', 'topic')",
    )
    op.add_column("entity_aliases", sa.Column("key", sa.Text(), nullable=False))
    op.drop_index("ix_entity_aliases_lower_alias", table_name="entity_aliases")
    op.create_index(
        op.f("ix_entity_aliases_workspace_id_key"), "entity_aliases", ["workspace_id", "key"]
    )
    op.add_column("facts", sa.Column("source_id", sa.BigInteger(), nullable=True))
    op.add_column("facts", sa.Column("stated_on", sa.Date(), nullable=False))
    op.add_column("facts", sa.Column("replaces_id", sa.BigInteger(), nullable=True))
    op.add_column("facts", sa.Column("tokens", sa.BigInteger(), nullable=False))
    op.add_column("facts", sa.Column("search", postgresql.TSVECTOR(), nullable=False))
    op.add_column("facts", sa.Column("embedding", Vector(384), nullable=False))
    for column, table in (("replaces_id", "facts"), ("source_id", "sources")):
        op.create_foreign_key(
            op.f(f"fk_facts_workspace_id_{column}"),
            "facts",
            table,
            ["workspace_id", column],
            ["workspace_id", "id"],
        )
    op.add_column("passages", sa.Column("read_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column(
        "fact_quotes",
        sa.Column("by_agent", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.create_index(
        op.f("ix_fact_quotes_workspace_id_document_id"),
        "fact_quotes",
        ["workspace_id", "document_id"],
    )

    # What a person decided stays decided. A check constraint sees one row, and this needs two.
    op.execute(
        """
        CREATE FUNCTION keep_what_a_person_decided() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF NEW.decided_by_member_id IS NULL OR NEW.statement <> OLD.statement
                OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
                OR NEW.valid_to IS DISTINCT FROM OLD.valid_to AND NEW.status <> 'superseded'
            THEN
                RAISE EXCEPTION 'only a person can change what a person decided'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.status = 'superseded' AND NOT EXISTS (
                SELECT FROM facts
                WHERE workspace_id = NEW.workspace_id AND id = NEW.superseded_by_id
                    AND decided_by_member_id IS NOT NULL
            ) THEN
                RAISE EXCEPTION 'an unreviewed fact cannot replace one that a person approved'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER facts_keep_what_a_person_decided BEFORE UPDATE ON facts
        FOR EACH ROW WHEN (OLD.decided_by_member_id IS NOT NULL)
        EXECUTE FUNCTION keep_what_a_person_decided()
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER facts_keep_what_a_person_decided ON facts")
    op.execute("DROP FUNCTION keep_what_a_person_decided()")
    op.drop_index(op.f("ix_fact_quotes_workspace_id_document_id"), table_name="fact_quotes")
    op.drop_column("fact_quotes", "by_agent")
    op.drop_column("passages", "read_at")
    for column in ("embedding", "search", "tokens", "replaces_id", "stated_on", "source_id"):
        op.drop_column("facts", column)
    op.drop_index(op.f("ix_entity_aliases_workspace_id_key"), table_name="entity_aliases")
    op.create_index(
        "ix_entity_aliases_lower_alias",
        "entity_aliases",
        ["workspace_id", sa.literal_column("lower(alias)")],
    )
    op.drop_column("entity_aliases", "key")
    op.drop_constraint(op.f("ck_entities_kind"), "entities", type_="check")
    op.create_unique_constraint(
        op.f("uq_entities_workspace_id_kind_name"), "entities", ["workspace_id", "kind", "name"]
    )
    op.drop_table("fact_pairs")
