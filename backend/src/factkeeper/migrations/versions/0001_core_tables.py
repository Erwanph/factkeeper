"""The core tables: text, facts, people, and the logs that make the memory auditable.

Generated from factkeeper.db.models, then the extension and the audit trigger were added.

Revision: 0001
Follows: nothing
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Embeddings arrive in phase 1. Ask for the extension now, so a server that lacks it
    # fails during setup and not in the middle of an upgrade.
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "workspaces",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("slug", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("slug ~ '^[a-z0-9][a-z0-9-]{0,62}$'", name=op.f("ck_workspaces_slug")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_workspaces")),
        sa.UniqueConstraint("slug", name=op.f("uq_workspaces_slug")),
    )
    op.create_table(
        "audit_events",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "happened_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("actor_kind", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column(
            "detail",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "actor_kind IN ('member', 'agent', 'rule', 'system')",
            name=op.f("ck_audit_events_actor_kind"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_audit_events_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_audit_events")),
    )
    op.create_index(
        op.f("ix_audit_events_workspace_id_happened_at"),
        "audit_events",
        ["workspace_id", "happened_at"],
        unique=False,
    )
    op.create_table(
        "entities",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_entities_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_entities")),
        sa.UniqueConstraint(
            "workspace_id", "kind", "name", name=op.f("uq_entities_workspace_id_kind_name")
        ),
    )
    op.create_table(
        "members",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("role IN ('owner', 'reviewer', 'reader')", name=op.f("ck_members_role")),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_members_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_members")),
        sa.UniqueConstraint(
            "workspace_id", "subject", name=op.f("uq_members_workspace_id_subject")
        ),
    )
    op.create_table(
        "model_calls",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("workspace_id", sa.BigInteger(), nullable=True),
        sa.Column("run_id", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cached_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("billed_usd", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("list_price_usd", sa.Numeric(precision=12, scale=6), nullable=False),
        sa.Column("latency_ms", sa.BigInteger(), nullable=False),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "outcome IN ('ok', 'truncated', 'refused', 'error')",
            name=op.f("ck_model_calls_outcome"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_model_calls_workspace_id"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_model_calls")),
    )
    op.create_index(op.f("ix_model_calls_run_id"), "model_calls", ["run_id"], unique=False)
    op.create_table(
        "sources",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("uri", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("kind IN ('folder', 'note', 'session')", name=op.f("ck_sources_kind")),
        sa.CheckConstraint(
            "origin IN ('owner', 'imported', 'agent')", name=op.f("ck_sources_origin")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_sources_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_sources")),
        sa.UniqueConstraint("workspace_id", "uri", name=op.f("uq_sources_workspace_id_uri")),
    )
    op.create_table(
        "api_tokens",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("created_by_member_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("token_sha256", sa.LargeBinary(), nullable=False),
        sa.Column("scopes", sa.ARRAY(sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "cardinality(scopes) > 0 AND scopes <@ ARRAY['recall', 'propose']",
            name=op.f("ck_api_tokens_scopes"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "created_by_member_id"],
            ["members.workspace_id", "members.id"],
            name=op.f("fk_api_tokens_workspace_id_created_by_member_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_api_tokens_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_api_tokens")),
        sa.UniqueConstraint("token_sha256", name=op.f("uq_api_tokens_token_sha256")),
    )
    op.create_table(
        "documents",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("source_id", sa.BigInteger(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("sha256", sa.LargeBinary(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["workspace_id", "source_id"],
            ["sources.workspace_id", "sources.id"],
            name=op.f("fk_documents_workspace_id_source_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_documents_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_documents")),
    )
    op.create_index(
        "uq_documents_current_version",
        "documents",
        ["workspace_id", "source_id", "path"],
        unique=True,
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.create_table(
        "entity_aliases",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("entity_id", sa.BigInteger(), nullable=False),
        sa.Column("alias", sa.Text(), nullable=False),
        sa.ForeignKeyConstraint(
            ["workspace_id", "entity_id"],
            ["entities.workspace_id", "entities.id"],
            name=op.f("fk_entity_aliases_workspace_id_entity_id"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_entity_aliases_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_entity_aliases")),
        sa.UniqueConstraint(
            "workspace_id",
            "entity_id",
            "alias",
            name=op.f("uq_entity_aliases_workspace_id_entity_id_alias"),
        ),
    )
    op.create_index(
        "ix_entity_aliases_lower_alias",
        "entity_aliases",
        ["workspace_id", sa.literal_column("lower(alias)")],
        unique=False,
    )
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
    op.create_table(
        "facts",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("subject_id", sa.BigInteger(), nullable=False),
        sa.Column("predicate", sa.Text(), nullable=False),
        sa.Column("object_id", sa.BigInteger(), nullable=True),
        sa.Column("object_text", sa.Text(), nullable=True),
        sa.Column("statement", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=True),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("origin", sa.Text(), nullable=False),
        sa.Column(
            "recorded_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("proposed_by_member_id", sa.BigInteger(), nullable=True),
        sa.Column("proposed_by_token_id", sa.BigInteger(), nullable=True),
        sa.Column("decided_by_member_id", sa.BigInteger(), nullable=True),
        sa.Column("decided_by_rule", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_by_id", sa.BigInteger(), nullable=True),
        sa.Column("retired_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "CASE WHEN status = 'proposed' THEN decided_at IS NULL AND num_nonnulls(decided_by_member_id, decided_by_rule) = 0 ELSE decided_at IS NOT NULL AND num_nonnulls(decided_by_member_id, decided_by_rule) = 1 END",
            name=op.f("ck_facts_decision_is_recorded"),
        ),
        sa.CheckConstraint(
            "CASE WHEN status = 'superseded' THEN num_nonnulls(superseded_by_id, valid_to, retired_at) = 3 ELSE num_nonnulls(superseded_by_id, retired_at) = 0 END",
            name=op.f("ck_facts_superseded_is_closed"),
        ),
        sa.CheckConstraint(
            "decided_by_rule IS NULL OR origin = 'owner' OR status = 'rejected'",
            name=op.f("ck_facts_rule_trusts_only_owner"),
        ),
        sa.CheckConstraint(
            "origin IN ('owner', 'imported', 'agent')", name=op.f("ck_facts_origin")
        ),
        sa.CheckConstraint(
            "proposed_by_token_id IS NULL OR origin = 'agent'",
            name=op.f("ck_facts_token_writes_as_agent"),
        ),
        sa.CheckConstraint(
            "status IN ('proposed', 'active', 'superseded', 'rejected')",
            name=op.f("ck_facts_status"),
        ),
        sa.CheckConstraint(
            "num_nonnulls(object_id, object_text) = 1", name=op.f("ck_facts_one_object")
        ),
        sa.CheckConstraint(
            "num_nonnulls(proposed_by_member_id, proposed_by_token_id) <= 1",
            name=op.f("ck_facts_one_author"),
        ),
        sa.CheckConstraint("valid_to > valid_from", name=op.f("ck_facts_valid_range")),
        sa.ForeignKeyConstraint(
            ["workspace_id", "decided_by_member_id"],
            ["members.workspace_id", "members.id"],
            name=op.f("fk_facts_workspace_id_decided_by_member_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "object_id"],
            ["entities.workspace_id", "entities.id"],
            name=op.f("fk_facts_workspace_id_object_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "proposed_by_member_id"],
            ["members.workspace_id", "members.id"],
            name=op.f("fk_facts_workspace_id_proposed_by_member_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "proposed_by_token_id"],
            ["api_tokens.workspace_id", "api_tokens.id"],
            name=op.f("fk_facts_workspace_id_proposed_by_token_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "subject_id"],
            ["entities.workspace_id", "entities.id"],
            name=op.f("fk_facts_workspace_id_subject_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "superseded_by_id"],
            ["facts.workspace_id", "facts.id"],
            name=op.f("fk_facts_workspace_id_superseded_by_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_facts_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_facts")),
    )
    op.create_index(
        op.f("ix_facts_workspace_id_object_id_status"),
        "facts",
        ["workspace_id", "object_id", "status"],
        unique=False,
    )
    op.create_index(
        op.f("ix_facts_workspace_id_subject_id_status"),
        "facts",
        ["workspace_id", "subject_id", "status"],
        unique=False,
    )
    op.create_table(
        "recalls",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("token_id", sa.BigInteger(), nullable=True),
        sa.Column("interface", sa.Text(), nullable=False),
        sa.Column("query", sa.Text(), nullable=False),
        sa.Column("as_of", sa.Date(), nullable=True),
        sa.Column("budget_tokens", sa.BigInteger(), nullable=False),
        sa.Column("returned_tokens", sa.BigInteger(), nullable=False),
        sa.Column("item_count", sa.BigInteger(), nullable=False),
        sa.Column("latency_ms", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "interface IN ('mcp', 'cli', 'rest', 'web')", name=op.f("ck_recalls_interface")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "token_id"],
            ["api_tokens.workspace_id", "api_tokens.id"],
            name=op.f("fk_recalls_workspace_id_token_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_recalls_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_recalls")),
    )
    op.create_table(
        "fact_quotes",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("fact_id", sa.BigInteger(), nullable=False),
        sa.Column("document_id", sa.BigInteger(), nullable=False),
        sa.Column("start_char", sa.BigInteger(), nullable=False),
        sa.Column("end_char", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "start_char >= 0 AND end_char > start_char", name=op.f("ck_fact_quotes_range")
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "document_id"],
            ["documents.workspace_id", "documents.id"],
            name=op.f("fk_fact_quotes_workspace_id_document_id"),
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id", "fact_id"],
            ["facts.workspace_id", "facts.id"],
            name=op.f("fk_fact_quotes_workspace_id_fact_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "workspace_id", "fact_id", "document_id", "start_char", name=op.f("pk_fact_quotes")
        ),
    )

    # The audit trail can only grow. pg_trigger_depth() is 0 for a statement someone runs and
    # higher when a foreign key cascades, so a row still goes when its whole workspace goes.
    op.execute(
        """
        CREATE FUNCTION refuse_audit_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only' USING ERRCODE = 'restrict_violation';
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER audit_events_append_only BEFORE UPDATE OR DELETE ON audit_events
        FOR EACH ROW WHEN (pg_trigger_depth() = 0) EXECUTE FUNCTION refuse_audit_change()
        """
    )


def downgrade() -> None:
    op.drop_table("fact_quotes")
    op.drop_table("recalls")
    op.drop_index(op.f("ix_facts_workspace_id_subject_id_status"), table_name="facts")
    op.drop_index(op.f("ix_facts_workspace_id_object_id_status"), table_name="facts")
    op.drop_table("facts")
    op.drop_table("chunks")
    op.drop_index("ix_entity_aliases_lower_alias", table_name="entity_aliases")
    op.drop_table("entity_aliases")
    op.drop_index(
        "uq_documents_current_version",
        table_name="documents",
        postgresql_where=sa.text("retired_at IS NULL"),
    )
    op.drop_table("documents")
    op.drop_table("api_tokens")
    op.drop_table("sources")
    op.drop_index(op.f("ix_model_calls_run_id"), table_name="model_calls")
    op.drop_table("model_calls")
    op.drop_table("members")
    op.drop_table("entities")
    op.drop_index(op.f("ix_audit_events_workspace_id_happened_at"), table_name="audit_events")
    op.drop_table("audit_events")
    op.execute("DROP FUNCTION refuse_audit_change()")
    op.drop_table("workspaces")
