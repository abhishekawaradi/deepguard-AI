import os
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.engine import make_url
from sqlalchemy.orm import declarative_base, sessionmaker


BASE_DIR = Path(__file__).resolve().parents[3]
DATABASE_DIR = BASE_DIR / "database"
DATABASE_DIR.mkdir(parents=True, exist_ok=True)

DATABASE_PATH = DATABASE_DIR / "deepguard.db"
DATABASE_URL = os.getenv("DEEPGUARD_DATABASE_URL", f"sqlite:///{DATABASE_PATH.as_posix()}")
_database_url = make_url(DATABASE_URL)
if _database_url.get_backend_name() == "sqlite" and _database_url.database not in {None, ":memory:"}:
    configured_path = Path(_database_url.database)
    if not configured_path.is_absolute():
        configured_path = (BASE_DIR / configured_path).resolve()
    configured_path.parent.mkdir(parents=True, exist_ok=True)
    DATABASE_PATH = configured_path

engine_options = {"future": True}
if _database_url.get_backend_name() == "sqlite":
    # Serialize short concurrent forensic writes instead of failing immediately
    # with SQLITE_BUSY while another custody-chain append owns the writer slot.
    engine_options["connect_args"] = {"check_same_thread": False, "timeout": 30.0}
engine = create_engine(DATABASE_URL, **engine_options)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
    future=True,
)

Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db():
    """Apply the checked-in migration chain before serving API requests."""
    from alembic import command
    from alembic.config import Config

    project_root = Path(__file__).resolve().parents[3]
    config = Config(str(project_root / "alembic.ini"))
    config.set_main_option("script_location", str(Path(__file__).resolve().parent / "migrations"))
    with engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
