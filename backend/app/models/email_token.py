from app.core.database import Base
from app.models.emailed_code import EmailedCode


class EmailToken(EmailedCode, Base):
    __tablename__ = "email_tokens"
