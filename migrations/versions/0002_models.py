from migrations.ddl import apply_sql, drop_tables

revision = "0002_models"
down_revision = "0001_accounts"
branch_labels = None
depends_on = None


def upgrade():
    apply_sql("02_models.sql")


def downgrade():
    drop_tables("group_model_prices", "channel_models", "channels", "models")
