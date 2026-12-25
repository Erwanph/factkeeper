"""Every vector stays inside its row, and facts have an index for their words.

Postgres moves large values out of a row. A search reads all vectors, and then has to fetch each one
from somewhere else.

Revision: 0006
Follows: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    for table in ("passages", "facts"):
        # Only a new value moves in, and the detour over an array makes it new. This writes the
        # table once more. It is no update, so the trigger that guards signed facts stays asleep.
        op.execute(
            f"ALTER TABLE {table} ALTER COLUMN embedding SET STORAGE PLAIN,"
            " ALTER COLUMN embedding TYPE vector(384) USING embedding::real[]::vector"
        )
    op.create_index(op.f("ix_facts_search"), "facts", ["search"], postgresql_using="gin")


def downgrade() -> None:
    op.drop_index(op.f("ix_facts_search"), "facts")
    for table in ("passages", "facts"):
        op.execute(f"ALTER TABLE {table} ALTER COLUMN embedding SET STORAGE DEFAULT")
