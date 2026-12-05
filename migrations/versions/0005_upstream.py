from alembic import op

from migrations.ddl import apply_sql


revision = "0005_upstream"
down_revision = "0004_usage"
branch_labels = None
depends_on = None


def upgrade():
    apply_sql("05_upstream.sql")


def downgrade():
    op.drop_table("upstream_dispatches")
    op.drop_column("api_requests", "dispatch_mode")
