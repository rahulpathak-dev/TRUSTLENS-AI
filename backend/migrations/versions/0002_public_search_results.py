"""Persist normalized results from authorized public search providers."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0002_public_search_results"
down_revision = "0001_normalized_uuid_schema"
branch_labels = None
depends_on = None


def upgrade():
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("visual_searches")}
    if "provider_results" not in columns:
        op.add_column(
            "visual_searches",
            sa.Column("provider_results", sa.JSON(), nullable=False, server_default="{}"),
        )


def downgrade():
    columns = {column["name"] for column in inspect(op.get_bind()).get_columns("visual_searches")}
    if "provider_results" in columns:
        op.drop_column("visual_searches", "provider_results")
