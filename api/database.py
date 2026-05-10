from __future__ import annotations

import os
from pathlib import Path

from sqlmodel import Session, SQLModel, create_engine

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
DEFAULT_SQLITE_URL = f"sqlite:///{DATA_DIR / 'intel.db'}"

_engine = None


def get_database_url() -> str:
    return os.environ.get("INTEL_DATABASE_URL", DEFAULT_SQLITE_URL)


def init_engine():
    global _engine
    if _engine is None:
        url = get_database_url()
        if url.startswith("sqlite"):
            DATA_DIR.mkdir(parents=True, exist_ok=True)
            connect_args = {"check_same_thread": False}
        else:
            connect_args = {}
        _engine = create_engine(url, connect_args=connect_args)
    return _engine


def create_db_and_tables() -> None:
    # Import models so table metadata is registered before create_all.
    import api.models  # noqa: F401

    engine = init_engine()
    SQLModel.metadata.create_all(engine)


def get_session():
    """FastAPI dependency: yields a SQLModel session."""
    engine = init_engine()
    with Session(engine) as session:
        yield session
