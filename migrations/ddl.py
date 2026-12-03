from alembic import op

from app.settings import ROOT


def apply_sql(filename: str) -> None:
    script = (ROOT / "sql" / filename).read_text(encoding="utf-8")
    for statement in script.split(";"):
        if statement.strip():
            op.execute(statement.strip())


def drop_tables(*names: str) -> None:
    for name in names:
        op.drop_table(name)
