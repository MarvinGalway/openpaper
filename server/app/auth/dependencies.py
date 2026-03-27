import logging

from app.database.database import get_db
from app.database.models import User
from app.schemas.user import CurrentUser
from fastapi import Depends
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)


async def get_required_user(db: Session = Depends(get_db)) -> CurrentUser:
    """Always returns the single seeded local user. No auth validation."""
    user = db.query(User).first()
    logger.debug("get_required_user → %r", user)
    return CurrentUser(id=user.id, name=user.name)
