from app.core.database import Base
from app.models.emailed_code import EmailedCode


class PasswordResetToken(EmailedCode, Base):
    __tablename__ = "password_reset_tokens"
