"""Create normalized UUID schema, preserving the starter schema as legacy tables."""
from alembic import op
from sqlalchemy import inspect
from app.db import Base
from app import models  # noqa: F401

revision = "0001_normalized_uuid_schema"
down_revision = None
branch_labels = None
depends_on = None

LEGACY_TABLES = ("admin_audit", "user_reports", "verification_requests", "analyses", "users")

def upgrade():
    bind = op.get_bind()
    inspector = inspect(bind)
    if "users" in inspector.get_table_names():
        columns = inspector.get_columns("users")
        id_column = next(column for column in columns if column["name"] == "id")
        id_type = str(id_column["type"]).lower()
        if "uuid" not in id_type:
            existing = set(inspector.get_table_names())
            legacy_indexes = {name: [index["name"] for index in inspector.get_indexes(name)
                                     if index.get("name") and not index.get("duplicates_constraint")]
                              for name in LEGACY_TABLES if name in existing}
            for name in LEGACY_TABLES:
                if name in existing:
                    op.rename_table(name, f"legacy_{name}")
            # Old indexes may have schema-global names that collide with the UUID tables.
            # The archived table data stays intact and the legacy path is intentionally read-only.
            for name, indexes in legacy_indexes.items():
                for index_name in indexes:
                    op.drop_index(index_name, table_name=f"legacy_{name}")
    Base.metadata.create_all(bind=bind)

def downgrade():
    bind = op.get_bind()
    Base.metadata.drop_all(bind=bind)
    existing = set(inspect(bind).get_table_names())
    for name in reversed(LEGACY_TABLES):
        legacy = f"legacy_{name}"
        if legacy in existing and name not in existing:
            op.rename_table(legacy, name)
