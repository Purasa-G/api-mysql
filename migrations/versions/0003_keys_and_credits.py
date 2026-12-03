from migrations.ddl import apply_sql, drop_tables

revision = "0003_keys_credits"
down_revision = "0002_models"
branch_labels = None
depends_on = None


def upgrade():
    apply_sql("03_keys_and_credits.sql")


def downgrade():
    drop_tables("redeem_codes", "recharge_orders", "api_key_models", "api_keys")
