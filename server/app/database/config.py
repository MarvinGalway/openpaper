import logging
import os
from pathlib import Path

from alembic.config import main as alembic_config
from dotenv import load_dotenv
from pydantic_settings import BaseSettings

load_dotenv(
    dotenv_path=os.path.join(os.path.dirname(__file__), "..", "..", ".env"),
    override=False,
)


def _default_db_url() -> str:
    db_path = Path.home() / ".openpaper" / "openpaper.db"
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{db_path}"


class Settings(BaseSettings):
    PROJECT_NAME: str = "Annotated Papers App"
    DATABASE_URL: str = os.getenv("DATABASE_URL", _default_db_url())
    OPENAI_API_KEY: str = os.getenv("OPENAI_API_KEY", "your_openai_api_key")
    GEMINI_API_KEY: str = os.getenv("GEMINI_API_KEY", "your_gemini_api_key")

    class Config:
        env_file = ".env"
        extra = "ignore"  # Ignore extra fields in the .env file


def run_migrations():
    import logging

    from alembic import command
    from alembic.config import Config

    # Get an Alembic configuration object
    alembic_cfg = Config("alembic.ini")

    # Instead of manipulating all loggers, just control Alembic's logging
    alembic_logger = logging.getLogger("alembic")
    old_level = alembic_logger.level
    old_propagate = alembic_logger.propagate
    old_handlers = list(alembic_logger.handlers)

    try:
        # Configure Alembic logging as needed
        alembic_logger.setLevel(logging.INFO)  # or your preferred level
        alembic_logger.propagate = False  # prevent propagation to root

        # Run the migrations
        command.upgrade(alembic_cfg, "head")
    finally:
        # Restore just the Alembic logger
        alembic_logger.setLevel(old_level)
        alembic_logger.propagate = old_propagate

        # Clear and restore handlers
        alembic_logger.handlers.clear()
        for handler in old_handlers:
            alembic_logger.addHandler(handler)
