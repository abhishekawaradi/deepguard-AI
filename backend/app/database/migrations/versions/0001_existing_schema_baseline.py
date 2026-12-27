"""Create any tables missing from an existing DeepGuard database.

For a new database this creates the current model metadata. For an existing
database it preserves all rows and only creates absent tables, then records the
baseline revision so later reviewed changes can be applied incrementally.
"""

from alembic import op

from backend.app.database.database import Base
import backend.app.database.models  # noqa: F401 - populate Base.metadata


revision = "0001_existing_schema_baseline"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # This is the original baseline. Keep it frozen so later tables are added
    # by their own forward revisions, including on already-stamped databases.
    bind = op.get_bind()
    for table in Base.metadata.sorted_tables:
        if table.name != "case_members":
            table.create(bind=bind, checkfirst=True)


def downgrade() -> None:
    # This baseline is deliberately non-destructive: removing it must never
    # erase an existing examiner's cases, evidence, or custody records.
    pass
