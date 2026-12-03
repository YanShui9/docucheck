"""Human assessment records and explicit task archiving."""

import sqlalchemy as sa
from alembic import op

from backend.app.db.assessment_schema import define_assessments

revision = "0019_procurement_closure"
down_revision = "0018_upload_intents"
branch_labels = depends_on = None


def upgrade():
    op.add_column("cases", sa.Column("archived_at", sa.DateTime()))
    op.add_column("cases", sa.Column("archive_reason", sa.Text()))
    op.add_column("cases", sa.Column("archived_by", sa.String(255)))
    # Reference the existing Case table without redefining the historical schema.
    schema = sa.MetaData()
    sa.Table("cases", schema, sa.Column("id", sa.String(32), primary_key=True))
    define_assessments(schema).create(op.get_bind())


def downgrade():
    op.drop_table("procurement_assessments")
    for column in ("archived_by", "archive_reason", "archived_at"):
        op.drop_column("cases", column)
