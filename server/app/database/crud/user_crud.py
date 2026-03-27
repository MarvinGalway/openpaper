from app.database.crud.base_crud import CRUDBase
from app.database.models import User
from app.schemas.user import CurrentUser

# Minimal schema stubs so CRUDBase generic stays happy
from pydantic import BaseModel


class _UserCreate(BaseModel):
    name: str | None = None


class _UserUpdate(BaseModel):
    name: str | None = None


class CRUDUser(CRUDBase[User, _UserCreate, _UserUpdate]):
    pass


user = CRUDUser(User)
