from typing import Optional
from uuid import UUID

from pydantic import BaseModel


class CurrentUser(BaseModel):
    id: UUID
    name: Optional[str] = None

    class ConfigDict:
        from_attributes = True
