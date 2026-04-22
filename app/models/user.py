from pydantic import BaseModel
from typing import Optional


class UserOut(BaseModel):
    """Shape of the current user decoded from the Neon Auth JWT."""
    id: str
    email: Optional[str]
    name: Optional[str]
