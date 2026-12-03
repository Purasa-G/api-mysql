from alembic import context
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from app.settings import database_url


def run_migrations() -> None:
    url = database_url(migration=True)
    if context.is_offline_mode():
        context.configure(url=url, literal_binds=True)
        with context.begin_transaction():
            context.run_migrations()
        return

    engine = create_engine(url, poolclass=NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


run_migrations()
