from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from ipaddress import IPv6Address, ip_address, ip_network
from threading import Lock
from typing import Callable

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db, release_connection
from app.core.security import decode_token, made_with_current_password
from app.models.project import Project
from app.models.user import User, UserRole
from app.services.namespace_service import is_isolated_project

bearer_scheme = HTTPBearer(auto_error=False)
_rate_store: dict[str, deque[datetime]] = defaultdict(deque)
_rate_lock = Lock()
# No limit looks further back than this.
LONGEST_WINDOW = timedelta(hours=1)
MANY_VISITORS = 10_000


def client_address(request: Request) -> str | None:
    """The visitor's address, which a trusted proxy in front of the server tells."""
    if settings.CLIENT_IP_HEADER:
        told = request.headers.get(settings.CLIENT_IP_HEADER, "").partition("%")[0]
        try:
            return str(ip_address(told.strip()))
        except ValueError:
            pass
    return request.client.host if request.client else None


def _visitor(request: Request) -> str:
    """One connection has a whole range of IPv6 addresses, so the range counts as one."""
    address = client_address(request) or "unknown"
    try:
        if isinstance(ip_address(address), IPv6Address):
            return str(ip_network((address, 64), strict=False))
    except ValueError:
        pass
    return address


def _forget_old_visitors(now: datetime) -> None:
    oldest = now - LONGEST_WINDOW
    gone = [
        key for key, times in _rate_store.items() if not times or times[-1] < oldest
    ]
    for key in gone:
        del _rate_store[key]


def _count_request(key: str, limit: int, window_seconds: int) -> None:
    now = datetime.now(UTC)
    with _rate_lock:
        if len(_rate_store) > MANY_VISITORS:
            _forget_old_visitors(now)
        bucket = _rate_store[key]
        while bucket and bucket[0] < now - timedelta(seconds=window_seconds):
            bucket.popleft()
        if len(bucket) >= limit:
            raise HTTPException(status_code=429, detail="Rate limit exceeded")
        bucket.append(now)


def rate_limit(name: str, limit: int, window_seconds: int) -> Callable:
    def dependency(request: Request) -> None:
        _count_request(f"{name}:{_visitor(request)}", limit, window_seconds)

    return dependency


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    if not credentials:
        raise HTTPException(status_code=401, detail="Missing bearer token")
    payload = decode_token(credentials.credentials)
    if not payload or payload.get("type") != "access":
        raise HTTPException(status_code=401, detail="Invalid token")
    user = db.get(User, int(payload["sub"]))
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Inactive or missing user")
    if not made_with_current_password(payload, user):
        raise HTTPException(status_code=401, detail="The password was changed")
    if not user.is_verified:
        raise HTTPException(status_code=403, detail="Email verification required")
    return user


def user_rate_limit(name: str, limit: int, window_seconds: int) -> Callable:
    """Limit each signed-in user, however many people share an address."""

    def dependency(current_user: User = Depends(get_current_user)) -> None:
        _count_request(f"{name}:user:{current_user.id}", limit, window_seconds)

    return dependency


def require_admin(current_user: User = Depends(get_current_user)) -> User:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status_code=403, detail="Admin role required")
    return current_user


def admin_who_waits(
    admin: User = Depends(require_admin), db: Session = Depends(get_db)
) -> User:
    """An administrator whose request now waits for another service."""
    release_connection(db)
    return admin


def project_for_user(project_id: int, db: Session, user: User) -> Project:
    project = db.get(Project, project_id)
    if not project or (user.role != UserRole.ADMIN and project.owner_id != user.id):
        raise HTTPException(status_code=404, detail="Project not found")
    return project


def namespaces_for_user(db: Session, user: User) -> set[str] | None:
    if user.role == UserRole.ADMIN:
        return None
    return {
        project.namespace
        for project in db.query(Project).filter(Project.owner_id == user.id).all()
        if is_isolated_project(project)
    }


def visible_namespaces(
    db: Session = Depends(get_db), current_user: User = Depends(get_current_user)
) -> set[str] | None:
    """What the user may see of the cluster, which the request now waits for."""
    namespaces = namespaces_for_user(db, current_user)
    release_connection(db)
    return namespaces


def request_meta(request: Request) -> tuple[str | None, str | None]:
    return client_address(request), request.headers.get("user-agent")
