"""People, their passkeys, and what they signed.

A decision of a person, a folder that counts as the owner's own, and an access token now need a
signature. Nobody could make any of the three before this version, except with SQL. A folder that
was marked that way is an imported folder again, and a database that holds such tokens refuses this
migration.

Revision: 0004
Follows: 0003
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

WHEN = sa.DateTime(timezone=True)


def upgrade() -> None:
    _in_workspace(
        "passkeys",
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("credential_id", sa.LargeBinary(), nullable=False),
        sa.Column("public_key", sa.LargeBinary(), nullable=False),
        sa.Column("sign_count", sa.BigInteger(), nullable=False),
        _now("created_at"),
        sa.Column("last_used_at", WHEN, nullable=True),
        sa.Column("revoked_at", WHEN, nullable=True),
        _refers("passkeys", "member_id", "members"),
        sa.UniqueConstraint("credential_id", name=op.f("uq_passkeys_credential_id")),
    )
    _in_workspace(
        "signatures",
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("passkey_id", sa.BigInteger(), nullable=False),
        sa.Column("document", sa.Text(), nullable=False),
        sa.Column("client_data", sa.LargeBinary(), nullable=False),
        sa.Column("authenticator_data", sa.LargeBinary(), nullable=False),
        sa.Column("signature", sa.LargeBinary(), nullable=False),
        _now("signed_at"),
        _refers("signatures", "member_id", "members"),
        _refers("signatures", "passkey_id", "passkeys"),
    )
    op.execute(
        """
        CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = 'restrict_violation';
        END $$
        """
    )
    op.execute(
        """
        CREATE TRIGGER signatures_append_only BEFORE UPDATE OR DELETE ON signatures
        FOR EACH ROW WHEN (pg_trigger_depth() = 0) EXECUTE FUNCTION refuse_change()
        """
    )
    _in_workspace(
        "invitations",
        sa.Column("signature_id", sa.BigInteger(), nullable=True),
        sa.Column("member_id", sa.BigInteger(), nullable=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("code_sha256", sa.LargeBinary(), nullable=False),
        _now("created_at"),
        sa.Column("expires_at", WHEN, nullable=False),
        sa.Column("used_at", WHEN, nullable=True),
        sa.CheckConstraint(
            "role IN ('owner', 'reviewer', 'reader')", name=op.f("ck_invitations_role")
        ),
        _refers("invitations", "signature_id", "signatures"),
        _refers("invitations", "member_id", "members"),
        sa.UniqueConstraint("code_sha256", name=op.f("uq_invitations_code_sha256")),
    )
    _in_workspace(
        "sign_ins",
        sa.Column("member_id", sa.BigInteger(), nullable=False),
        sa.Column("token_sha256", sa.LargeBinary(), nullable=False),
        _now("created_at"),
        sa.Column("expires_at", WHEN, nullable=False),
        _refers("sign_ins", "member_id", "members", ondelete="CASCADE"),
        sa.UniqueConstraint("token_sha256", name=op.f("uq_sign_ins_token_sha256")),
    )
    op.create_table(
        "challenges",
        sa.Column("value", sa.LargeBinary(), nullable=False),
        sa.Column("purpose", sa.Text(), nullable=False),
        sa.Column("detail", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("expires_at", WHEN, nullable=False),
        sa.CheckConstraint(
            "purpose IN ('join', 'sign_in', 'sign')", name=op.f("ck_challenges_purpose")
        ),
        sa.PrimaryKeyConstraint("value", name=op.f("pk_challenges")),
    )
    op.add_column("members", sa.Column("removed_at", WHEN, nullable=True))

    op.add_column("facts", sa.Column("proposed_with", sa.Text(), nullable=True))
    _signed("facts", nullable=True)
    op.create_check_constraint(
        op.f("ck_facts_person_signed"),
        "facts",
        "num_nonnulls(decided_by_member_id, signature_id) <> 1",
    )
    op.drop_constraint(op.f("ck_sources_owner_is_vouched_for"), "sources", type_="check")
    op.drop_column("sources", "vouched_by_member_id")
    op.execute("UPDATE sources SET origin = 'imported' WHERE origin = 'owner'")
    _signed("sources", nullable=True)
    op.create_check_constraint(
        op.f("ck_sources_owner_signed"), "sources", "origin <> 'owner' OR signature_id IS NOT NULL"
    )
    op.drop_column("api_tokens", "created_by_member_id")
    _signed("api_tokens", nullable=False)

    # Without this, a workspace with quotes could not be deleted. Its documents went first, and
    # the quotes still pointed at them.
    op.create_foreign_key(
        op.f("fk_fact_quotes_workspace_id"),
        "fact_quotes",
        "workspaces",
        ["workspace_id"],
        ["id"],
        ondelete="CASCADE",
    )
    # A person can change their mind, and has to sign that as well.
    _keep_what_a_person_decided(
        """
            IF NEW.decided_by_member_id IS NULL OR NEW.statement <> OLD.statement
                OR NEW.signature_id = OLD.signature_id AND (
                    NEW.status NOT IN (OLD.status, 'superseded')
                    OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
                    OR NEW.valid_to IS DISTINCT FROM OLD.valid_to AND NEW.status <> 'superseded')
        """
    )


def _in_workspace(name: str, *columns: sa.schema.SchemaItem) -> None:
    op.create_table(
        name,
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        *columns,
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f(f"fk_{name}_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f(f"pk_{name}")),
    )


def _refers(
    table: str, column: str, target: str, ondelete: str | None = None
) -> sa.ForeignKeyConstraint:
    return sa.ForeignKeyConstraint(
        ["workspace_id", column],
        [f"{target}.workspace_id", f"{target}.id"],
        name=op.f(f"fk_{table}_workspace_id_{column}"),
        ondelete=ondelete,
    )


def _signed(table: str, nullable: bool) -> None:
    op.add_column(table, sa.Column("signature_id", sa.BigInteger(), nullable=nullable))
    op.create_foreign_key(
        op.f(f"fk_{table}_workspace_id_signature_id"),
        table,
        "signatures",
        ["workspace_id", "signature_id"],
        ["workspace_id", "id"],
    )


def _now(name: str) -> sa.Column[object]:
    return sa.Column(name, WHEN, server_default=sa.text("now()"), nullable=False)


def _keep_what_a_person_decided(unless: str) -> None:
    op.execute(
        f"""
        CREATE OR REPLACE FUNCTION keep_what_a_person_decided() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            {unless}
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


def downgrade() -> None:
    _keep_what_a_person_decided(
        """
            IF NEW.decided_by_member_id IS NULL OR NEW.statement <> OLD.statement
                OR NEW.valid_from IS DISTINCT FROM OLD.valid_from
                OR NEW.valid_to IS DISTINCT FROM OLD.valid_to AND NEW.status <> 'superseded'
        """
    )
    op.drop_constraint(op.f("fk_fact_quotes_workspace_id"), "fact_quotes", type_="foreignkey")

    for table, column, needed in (
        ("api_tokens", "created_by_member_id", True),
        ("sources", "vouched_by_member_id", False),
    ):
        op.add_column(table, sa.Column(column, sa.BigInteger(), nullable=True))
        op.execute(
            f"UPDATE {table} t SET {column} = s.member_id FROM signatures s"  # noqa: S608
            " WHERE (s.workspace_id, s.id) = (t.workspace_id, t.signature_id)"
        )
        if needed:
            op.alter_column(table, column, nullable=False)
        op.create_foreign_key(
            op.f(f"fk_{table}_workspace_id_{column}"),
            table,
            "members",
            ["workspace_id", column],
            ["workspace_id", "id"],
        )
    op.drop_constraint(op.f("ck_sources_owner_signed"), "sources", type_="check")
    op.create_check_constraint(
        op.f("ck_sources_owner_is_vouched_for"),
        "sources",
        "origin <> 'owner' OR vouched_by_member_id IS NOT NULL",
    )
    for table in ("api_tokens", "sources", "facts"):
        op.drop_column(table, "signature_id")
    op.drop_column("facts", "proposed_with")
    op.drop_column("members", "removed_at")
    for table in ("challenges", "sign_ins", "invitations", "signatures", "passkeys"):
        op.drop_table(table)
    op.execute("DROP FUNCTION refuse_change()")
