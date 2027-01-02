import asyncio
from collections.abc import AsyncGenerator, Generator
from weakref import WeakValueDictionary

from fastapi import Depends, HTTPException, Request
from sqlalchemy import create_engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import QueuePool

from app.core.config import settings
from app.core.visitor import visitor


# A request needs several threads, one after the other, and keeps its connection between
# them. When every thread waits for a connection, those who have one never finish. So only
# as many requests may use the database at once as there are connections for them.
REQUESTS_AT_ONCE = 35
# For the health check and for work that no request asked for.
OTHER_CONNECTIONS = 5
KEPT_CONNECTIONS = 10
LONGEST_WAIT_SECONDS = 15
# The next requests of the same visitor wait, so that one visitor cannot stop all others.
REQUESTS_OF_ONE_VISITOR = 8


class Base(DeclarativeBase):
    pass


connect_args = (
    {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
)
engine = create_engine(
    settings.DATABASE_URL,
    pool_pre_ping=True,
    hide_parameters=True,
    poolclass=QueuePool,
    pool_size=KEPT_CONNECTIONS,
    max_overflow=REQUESTS_AT_ONCE + OTHER_CONNECTIONS - KEPT_CONNECTIONS,
    connect_args=connect_args,
)
SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)


def release_connection(db: Session) -> None:
    """Save, and hand the connection back before waiting for another service.

    There are only a few connections. A slow service must not keep them from everyone
    else. What was read stays usable, and the next query takes a connection again.
    """
    expires = db.expire_on_commit
    db.expire_on_commit = False
    try:
        db.commit()
    finally:
        db.expire_on_commit = expires


_turns = asyncio.Semaphore(REQUESTS_AT_ONCE)
# Each one is gone as soon as no request of its visitor is left.
_visitor_turns: WeakValueDictionary[str, asyncio.Semaphore] = WeakValueDictionary()


async def _wait_for(turns: asyncio.Semaphore, deadline: float) -> None:
    try:
        async with asyncio.timeout_at(deadline):
            await turns.acquire()
    except TimeoutError as exc:
        raise HTTPException(503, "The server is busy") from exc


async def database_turn(request: Request) -> AsyncGenerator[None, None]:
    """Wait for a free connection without keeping a thread from the other requests."""
    deadline = asyncio.get_running_loop().time() + LONGEST_WAIT_SECONDS
    own = _visitor_turns.setdefault(
        visitor(request), asyncio.Semaphore(REQUESTS_OF_ONE_VISITOR)
    )
    await _wait_for(own, deadline)
    try:
        await _wait_for(_turns, deadline)
        try:
            yield
        finally:
            _turns.release()
    finally:
        own.release()


def get_db(_turn: None = Depends(database_turn)) -> Generator[Session, None, None]:
    db = SessionLocal()
    try:
        yield db
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
