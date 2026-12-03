from migrations.ddl import apply_sql, drop_tables

revision = "0001_accounts"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    apply_sql("01_accounts.sql")


def downgrade():
    drop_tables("wallets", "users", "user_groups", "roles")
