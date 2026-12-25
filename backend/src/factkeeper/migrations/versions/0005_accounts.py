"""Agents that sign in through an identity provider.

Undoing this removes the accounts that were let in, together with what names them, so it is refused
while there are any.

Revision: 0005
Follows: 0004
"""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("api_tokens", "token_sha256", nullable=True)
    op.add_column("api_tokens", sa.Column("issuer", sa.Text(), nullable=True))
    op.add_column("api_tokens", sa.Column("subject", sa.Text(), nullable=True))
    op.create_check_constraint(
        op.f("ck_api_tokens_secret_or_account"),
        "api_tokens",
        "num_nonnulls(token_sha256, subject) = 1 AND (issuer IS NULL) = (subject IS NULL)",
    )
    op.create_index(
        "uq_api_tokens_account",
        "api_tokens",
        ["workspace_id", "issuer", "subject"],
        unique=True,
        postgresql_where=sa.text("revoked_at IS NULL"),
    )
    op.create_table(
        "access_requests",
        sa.Column("workspace_id", sa.BigInteger(), nullable=False),
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column("issuer", sa.Text(), nullable=False),
        sa.Column("subject", sa.Text(), nullable=False),
        sa.Column("client", sa.Text(), nullable=False),
        sa.Column(
            "last_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.ForeignKeyConstraint(
            ["workspace_id"],
            ["workspaces.id"],
            name=op.f("fk_access_requests_workspace_id"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("workspace_id", "id", name=op.f("pk_access_requests")),
        sa.UniqueConstraint(
            "workspace_id",
            "issuer",
            "subject",
            name=op.f("uq_access_requests_workspace_id_issuer_subject"),
        ),
    )


def downgrade() -> None:
    op.drop_table("access_requests")
    op.drop_index("uq_api_tokens_account", "api_tokens")
    op.drop_constraint(op.f("ck_api_tokens_secret_or_account"), "api_tokens", type_="check")
    op.drop_column("api_tokens", "subject")
    op.drop_column("api_tokens", "issuer")
    op.alter_column("api_tokens", "token_sha256", nullable=False)
