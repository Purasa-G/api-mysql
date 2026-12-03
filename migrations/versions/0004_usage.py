from migrations.ddl import apply_sql, drop_tables

revision = "0004_usage"
down_revision = "0003_keys_credits"
branch_labels = None
depends_on = None


def upgrade():
    apply_sql("04_usage.sql")


def downgrade():
    drop_tables("operation_logs", "quota_ledger", "demo_dispatches", "api_requests")
