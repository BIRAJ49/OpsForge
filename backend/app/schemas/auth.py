from pydantic import BaseModel, EmailStr, Field

from app.schemas.request_input import NewPassword, RequestInput, Secret
from app.schemas.user import UserOut


class RegisterRequest(RequestInput):
    name: str = Field(min_length=2, max_length=255)
    email: EmailStr
    password: NewPassword


class LoginRequest(RequestInput):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class RefreshRequest(RequestInput):
    refresh_token: Secret


class LogoutRequest(RequestInput):
    refresh_token: Secret


class VerifyEmailRequest(RequestInput):
    email: EmailStr
    code: str = Field(min_length=6, max_length=6)
    # The password and name of the person who has the code.
    password: NewPassword
    name: str | None = Field(default=None, min_length=2, max_length=255)


class ForgotPasswordRequest(RequestInput):
    email: EmailStr


class ResetPasswordRequest(RequestInput):
    # From the link in the email.
    token: str = Field(min_length=20, max_length=100)
    new_password: NewPassword


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"
    user: UserOut
