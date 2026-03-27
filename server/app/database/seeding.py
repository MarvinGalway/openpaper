import logging

from app.database.models import User
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


def seed_local_user(db: Session) -> None:
    """Insert User(name='Local User') if no users exist. Called once at startup."""
    if not db.query(User).first():
        db.add(User(name="Local User"))
        db.commit()
        logger.info("Seeded local user")
