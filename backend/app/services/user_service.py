from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.models.refresh_token import RefreshToken
from app.models.user import User, UserRole


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at.desc())))


def change_role(user: User, role: UserRole) -> User:
    user.role = role
    return user


def disable_user(user: User) -> User:
    user.is_active = False
    return user


def enable_user(db: Session, user: User) -> User:
    """Allow new logins. Logins from before the account was disabled stay ended."""
    if not user.is_active:
        db.execute(
            update(RefreshToken)
            .where(RefreshToken.user_id == user.id, RefreshToken.revoked.is_(False))
            .values(revoked=True)
        )
        user.is_active = True
    return user
