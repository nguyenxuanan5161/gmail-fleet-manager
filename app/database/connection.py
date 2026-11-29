"""SQLAlchemy database engine, session factory, and Base declaration."""

from collections.abc import Generator
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""


def create_db_engine(database_url: str | None = None):
    """Create a SQLAlchemy engine compatible with PostgreSQL and SQLite."""
    url = database_url or get_settings().database_url
    connect_args = {"check_same_thread": False} if url.startswith("sqlite") else {}
    return create_engine(url, connect_args=connect_args, pool_pre_ping=True)


engine = create_db_engine()
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    """Create all tables and apply lightweight additive columns for local dev DBs."""
    from app.models import account, audit, oauth  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    if "synced_emails" in inspector.get_table_names():
        cols = {c["name"] for c in inspector.get_columns("synced_emails")}
        if "recipient" not in cols:
            with engine.begin() as conn:
                conn.execute(text("ALTER TABLE synced_emails ADD COLUMN recipient VARCHAR(320)"))
