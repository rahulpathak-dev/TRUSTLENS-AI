"""Persist image-match evidence and saved search results."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision = "0003_match_evidence_saved_results"
down_revision = "0002_public_search_results"
branch_labels = None
depends_on = None


def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    match_columns = {column["name"] for column in inspector.get_columns("image_matches")}
    if "combined_score" not in match_columns:
        op.add_column("image_matches", sa.Column("combined_score", sa.Float(), nullable=True))
    if "match_category" not in match_columns:
        op.add_column(
            "image_matches",
            sa.Column("match_category", sa.String(50), nullable=False, server_default="possible_related_image"),
        )
    if "evidence" not in match_columns:
        op.add_column(
            "image_matches",
            sa.Column("evidence", sa.JSON(), nullable=False, server_default="{}"),
        )

    if "saved_search_results" not in set(inspect(bind).get_table_names()):
        op.create_table(
            "saved_search_results",
            sa.Column("id", sa.Uuid(), nullable=False),
            sa.Column("user_id", sa.Uuid(), nullable=False),
            sa.Column("search_id", sa.Uuid(), nullable=False),
            sa.Column("result_key", sa.String(128), nullable=False),
            sa.Column("result_type", sa.String(40), nullable=False),
            sa.Column("result_data", sa.JSON(), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.ForeignKeyConstraint(["search_id"], ["visual_searches.id"], ondelete="CASCADE"),
            sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
            sa.PrimaryKeyConstraint("id"),
            sa.UniqueConstraint("user_id", "search_id", "result_key", name="uq_saved_result_owner_search_key"),
        )
        op.create_index("ix_saved_search_results_user_id", "saved_search_results", ["user_id"])
        op.create_index("ix_saved_search_results_search_id", "saved_search_results", ["search_id"])
        op.create_index("ix_saved_search_results_created_at", "saved_search_results", ["created_at"])


def downgrade():
    bind = op.get_bind()
    tables = set(inspect(bind).get_table_names())
    if "saved_search_results" in tables:
        for index in ("ix_saved_search_results_created_at", "ix_saved_search_results_search_id", "ix_saved_search_results_user_id"):
            op.drop_index(index, table_name="saved_search_results")
        op.drop_table("saved_search_results")
    columns = {column["name"] for column in inspect(bind).get_columns("image_matches")}
    for column in ("evidence", "match_category", "combined_score"):
        if column in columns:
            op.drop_column("image_matches", column)
