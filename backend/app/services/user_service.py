from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.user import User, UserRole
from app.services.auth_service import end_logins


def list_users(db: Session) -> list[User]:
    return list(db.scalars(select(User).order_by(User.created_at.desc())))


def change_role(user: User, role: UserRole) -> User:
    user.role = role
    return user


def disable_user(db: Session, user: User) -> User:
    user.is_active = False
    end_logins(db, user)
    return user


def enable_user(db: Session, user: User) -> User:
    """Allow new logins. Logins from before the account was disabled stay ended."""
    if not user.is_active:
        end_logins(db, user)
        user.is_active = True
    return user
