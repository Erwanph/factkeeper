"""What recall needs: searchable passages, dates of documents, and named sources.

The table chunks becomes passages. No version could fill it yet, so there is nothing to move.

Revision: 0002
Follows: 0001
"""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.drop_table("chunks")
    op.create_table(
        "passages",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("start_char", sa.BigInteger(), nullable=False),
        sa.Column("end_char", sa.BigInteger(), nullable=False),
        sa.Column("tokens", sa.BigInteger(), nullable=False),
        sa.Column("search", postgresql.TSVECTOR(), nullable=False),
        sa.Column("embedding", Vector(384), nullable=False),
        sa.CheckConstraint(
            "start_char >= 0 AND end_char - start_char = char_length(body)",
            name=op.f("ck_passages_range"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name=op.f("fk_passages_workspace_id_document_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_passages_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_passages")),
        sa.UniqueConstraint(
            "workspace_id",
            "document_id",
            "position",
            name=op.f("uq_passages_workspace_id_document_id_position"),
        ),
    )
    op.create_index(op.f("ix_passages_search"), "passages", ["search"], postgresql_using="gin")

    op.add_column("documents", sa.Column("written_on", sa.Date(), nullable=True))
    op.add_column("documents", sa.Column("ended_on", sa.Date(), nullable=True))
    op.add_column("recalls", sa.Column("client", sa.Text(), nullable=True))
    op.add_column("recalls", sa.Column("scope", sa.Text(), nullable=True))

    op.add_column("sources", sa.Column("name", sa.Text(), nullable=False))
    op.add_column("sources", sa.Column("vouched_by_member_id", sa.BigInteger(), nullable=True))
    op.add_column("sources", sa.Column("synced_at", sa.DateTime(timezone=True), nullable=True))
    op.create_unique_constraint(
        op.f("uq_sources_workspace_id_name"), "sources", ["workspace_id", "name"]
    )
    op.create_foreign_key(
        op.f("fk_sources_workspace_id_vouched_by_member_id"),
        "sources",
        "members",
        ["workspace_id", "vouched_by_member_id"],
        ["workspace_id", "id"],
    )
    op.create_check_constraint(
        op.f("ck_sources_name"), "sources", "name ~ '^[a-z0-9][a-z0-9._-]{0,62}$'"
    )
    op.create_check_constraint(
        op.f("ck_sources_owner_is_vouched_for"),
        "sources",
        "origin <> 'owner' OR vouched_by_member_id IS NOT NULL",
    )
    allow_scopes("'recall', 'propose', 'sync'")


def downgrade() -> None:
    op.execute("DELETE FROM api_tokens WHERE 'sync' = ANY (scopes)")
    allow_scopes("'recall', 'propose'")
    op.drop_constraint(op.f("ck_sources_owner_is_vouched_for"), "sources", type_="check")
    op.drop_constraint(op.f("ck_sources_name"), "sources", type_="check")
    op.drop_constraint(
        op.f("fk_sources_workspace_id_vouched_by_member_id"), "sources", type_="foreignkey"
    )
    op.drop_constraint(op.f("uq_sources_workspace_id_name"), "sources", type_="unique")
    for table, column in [
        ("sources", "synced_at"),
        ("sources", "vouched_by_member_id"),
        ("sources", "name"),
        ("recalls", "scope"),
        ("recalls", "client"),
        ("documents", "ended_on"),
        ("documents", "written_on"),
    ]:
        op.drop_column(table, column)
    op.drop_table("passages")
    op.create_table(
        "chunks",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("heading", sa.Text(), nullable=True),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("start_char", sa.BigInteger(), nullable=False),
        sa.Column("end_char", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "start_char >= 0 AND end_char - start_char = char_length(body)",
            name=op.f("ck_chunks_range"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name=op.f("fk_chunks_workspace_id_document_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_chunks_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_chunks")),
        sa.UniqueConstraint(
            "workspace_id",
            "document_id",
            "position",
            name=op.f("uq_chunks_workspace_id_document_id_position"),
        ),
    )


def allow_scopes(scopes: str) -> None:
    op.drop_constraint(op.f("ck_api_tokens_scopes"), "api_tokens", type_="check")
    op.create_check_constraint(
        op.f("ck_api_tokens_scopes"),
        "api_tokens",
        f"cardinality(scopes) > 0 AND scopes <@ ARRAY[{scopes}]",
    )
