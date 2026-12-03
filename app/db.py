from collections.abc import Callable
from datetime import datetime, timezone
from time import sleep
from typing import TypeVar

from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Connection
from sqlalchemy.exc import OperationalError

from app.settings import database_url

engine = create_engine(
    database_url(),
    isolation_level="READ COMMITTED",
    pool_pre_ping=True,
    pool_size=12,
    max_overflow=20,
    connect_args={"connect_timeout": 5},
)


@event.listens_for(engine, "connect")
def set_utc(connection, _record) -> None:
    with connection.cursor() as cursor:
        cursor.execute("SET time_zone = '+00:00'")


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def run(conn: Connection, query: str, **params):
    return conn.execute(text(query), params)


def one(conn: Connection, query: str, **params) -> dict | None:
    row = run(conn, query, **params).mappings().first()
    return dict(row) if row is not None else None


def many(conn: Connection, query: str, **params) -> list[dict]:
    return [dict(row) for row in run(conn, query, **params).mappings()]


T = TypeVar("T")


def transact(action: Callable[[Connection], T]) -> T:
    for attempt in range(3):
        try:
            with engine.begin() as conn:
                return action(conn)
        except OperationalError as exc:
            error_code = exc.orig.args[0]
            if error_code not in (1205, 1213) or attempt == 2:
                raise
            sleep(0.025 * (attempt + 1))
    raise RuntimeError("事务重试提前结束")
