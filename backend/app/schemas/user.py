from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models.user import UserRole
from app.schemas.request_input import NewPassword, RequestInput


class UserOut(BaseModel):
    id: int
    name: str
    email: EmailStr
    role: UserRole
    is_active: bool
    is_verified: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class OwnAccount(UserOut):
    """What people see of themselves. The pages hide what this server cannot do for them."""

    can_deploy: bool


class UserRoleUpdate(RequestInput):
    role: UserRole


class PasswordChange(RequestInput):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: NewPassword


class AccountDeletion(RequestInput):
    password: str = Field(min_length=1, max_length=128)
