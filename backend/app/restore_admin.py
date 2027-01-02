"""Give the administrator from ADMIN_EMAIL all rights again: python -m app.restore_admin

For the case that nobody can manage the site any more. The password stays as it is.
"""

from app.core.database import SessionLocal
from app.models import *  # noqa: F403
from app.services.auth_service import restore_admin


def main() -> None:
    with SessionLocal() as db:
        restore_admin(db)
        db.commit()
    print("The administrator has all rights again and has to log in.")


if __name__ == "__main__":
    main()
