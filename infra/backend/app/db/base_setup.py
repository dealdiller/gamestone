import os
from collections.abc import Iterator
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker

from app.models.pairing import Base

# With no explicit URL, libpq uses PGHOST, PGUSER, PGPASSWORD and PGDATABASE.
url = make_url(os.environ.get("DATABASE_URL") or "postgresql+psycopg://")
if url.drivername == "postgresql":
    url = url.set(drivername="postgresql+psycopg")
engine = create_engine(url, pool_pre_ping=True, hide_parameters=True, connect_args={"connect_timeout": 3})
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def init_db_and_tables() -> None:
    config = Config(str(Path(__file__).resolve().parents[2] / "alembic.ini"))
    command.upgrade(config, "head")


def get_db() -> Iterator[Session]:
    with SessionLocal() as db:
        yield db


if __name__ == "__main__":
    init_db_and_tables()
