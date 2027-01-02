from datetime import UTC, datetime, timedelta
from hashlib import sha256
from secrets import compare_digest, token_urlsafe
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Cookie, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from jwt import PyJWTError
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db, release_connection
from app.core.logging import log_failure
from app.core.permissions import get_current_user, require_admin, request_meta
from app.core.response import success_response
from app.models.user import User
from app.schemas.integration import IntegrationConnect
from app.schemas.request_input import SearchText, Secret
from app.services.audit_service import record_audit
from app.services.integration_service import (
    delete_user_integration,
    get_status,
    get_user_status,
    list_integrations,
    upsert_platform_integration,
    upsert_user_integration,
    visible_status,
)

router = APIRouter(prefix="/integrations", tags=["integrations"])

# The browser that starts the connection keeps this cookie until GitHub sends it back.
OAUTH_COOKIE = "opsforge_github_oauth"
OAUTH_MINUTES = 10


def _oauth_cookie_scope() -> dict:
    return {
        "path": f"{settings.API_PREFIX}/integrations/github/oauth",
        "secure": settings.GITHUB_OAUTH_REDIRECT_URI.startswith("https://"),
        "httponly": True,
        # GitHub's redirect back is a link from another site, which "strict" would refuse.
        "samesite": "lax",
    }


def _github_oauth_state(user_id: int, browser: str) -> str:
    payload = {
        "sub": str(user_id),
        "type": "github_oauth_state",
        "browser": sha256(browser.encode()).hexdigest(),
        "exp": datetime.now(UTC) + timedelta(minutes=OAUTH_MINUTES),
    }
    return jwt.encode(
        payload, settings.JWT_SECRET_KEY, algorithm=settings.JWT_ALGORITHM
    )


def _github_oauth_user(state: str, browser: str) -> int | None:
    """The user who started the connection, only if it was in this same browser."""
    try:
        payload = jwt.decode(
            state, settings.JWT_SECRET_KEY, algorithms=[settings.JWT_ALGORITHM]
        )
    except PyJWTError:
        return None
    if payload.get("type") != "github_oauth_state":
        return None
    same_browser = compare_digest(
        str(payload.get("browser")), sha256(browser.encode()).hexdigest()
    )
    return int(payload["sub"]) if same_browser else None


async def _github_access(code: str) -> tuple[str, str | None] | None:
    """Exchange GitHub's one-time code for a token and the name of the account."""
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            token_response = await client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                data={
                    "client_id": settings.GITHUB_OAUTH_CLIENT_ID,
                    "client_secret": settings.GITHUB_OAUTH_CLIENT_SECRET,
                    "code": code,
                    "redirect_uri": settings.GITHUB_OAUTH_REDIRECT_URI,
                },
            )
            token = token_response.json().get("access_token")
            if not token:
                return None
            account = await client.get(
                "https://api.github.com/user",
                headers={
                    "Authorization": f"Bearer {token}",
                    "Accept": "application/vnd.github+json",
                },
            )
            known = account.status_code == 200
            return token, account.json().get("login") if known else None
    except (httpx.HTTPError, ValueError) as exc:
        log_failure("GitHub connection failed", exc)
        return None


def _back_to_page(result: str) -> RedirectResponse:
    response = RedirectResponse(
        f"{settings.FRONTEND_URL}/app/connect-github?github={result}"
    )
    # Each connection works once.
    response.delete_cookie(OAUTH_COOKIE, **_oauth_cookie_scope())
    return response


@router.get("")
def list_all(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    return success_response("Integrations loaded", list_integrations(db, current_user))


def _connect(
    provider: str, payload: IntegrationConnect, request: Request, db: Session, admin
):
    secret = payload.token or payload.password
    config = payload.model_dump(exclude={"token", "password"}, exclude_none=True)
    upsert_platform_integration(db, provider, secret, config)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=admin.id,
        action="Integration update",
        resource_type="integration",
        resource_id=provider,
        ip_address=ip,
        user_agent=ua,
    )
    if provider == "github":
        record_audit(
            db,
            user_id=admin.id,
            action="GitHub integration connection",
            resource_type="integration",
            resource_id=provider,
            ip_address=ip,
            user_agent=ua,
        )
    db.commit()
    return success_response(f"{provider} integration updated", get_status(db, provider))


@router.post("/github/connect")
def github_connect(
    payload: IntegrationConnect,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    return _connect("github", payload, request, db, admin)


@router.get("/github/status")
def github_status(
    db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    user_status = get_user_status(db, "github", current_user)
    if user_status["status"] == "configured":
        return success_response("GitHub status loaded", user_status)
    platform_status = get_status(db, "github")
    return success_response(
        "GitHub status loaded",
        {
            **user_status,
            "platform_status": platform_status["status"],
            "message": "Connect your GitHub account to create repositories, import private repos, and push generated files.",
        },
    )


@router.post("/github/user/connect")
def github_user_connect(
    payload: IntegrationConnect,
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    secret = payload.token or payload.password
    config = payload.model_dump(exclude={"token", "password"}, exclude_none=True)
    upsert_user_integration(db, "github", secret, config, current_user)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="User GitHub integration connection",
        resource_type="integration",
        resource_id="github",
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "GitHub account connected", get_user_status(db, "github", current_user)
    )


@router.post("/github/oauth/start")
def github_oauth_start(current_user=Depends(get_current_user)):
    if not settings.GITHUB_OAUTH_CLIENT_ID:
        raise HTTPException(
            status_code=503, detail="Integration temporarily unavailable"
        )
    browser = token_urlsafe(32)
    query = urlencode(
        {
            "client_id": settings.GITHUB_OAUTH_CLIENT_ID,
            "redirect_uri": settings.GITHUB_OAUTH_REDIRECT_URI,
            "scope": "repo workflow write:packages read:packages",
            "state": _github_oauth_state(current_user.id, browser),
            "allow_signup": "true",
        }
    )
    response = success_response(
        "GitHub OAuth URL created",
        {"auth_url": f"https://github.com/login/oauth/authorize?{query}"},
    )
    response.set_cookie(
        OAUTH_COOKIE, browser, max_age=OAUTH_MINUTES * 60, **_oauth_cookie_scope()
    )
    return response


@router.delete("/github/user")
def github_user_disconnect(
    request: Request,
    db: Session = Depends(get_db),
    current_user=Depends(get_current_user),
):
    deleted = delete_user_integration(db, "github", current_user)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=current_user.id,
        action="User GitHub integration disconnected",
        resource_type="integration",
        resource_id="github",
        ip_address=ip,
        user_agent=ua,
        status="success" if deleted else "not_connected",
    )
    db.commit()
    return success_response(
        "GitHub account disconnected"
        if deleted
        else "GitHub account was not connected",
        get_user_status(db, "github", current_user),
    )


@router.get("/github/oauth/callback")
async def github_oauth_callback(
    request: Request,
    code: SearchText = "",
    state: Secret = "",
    browser: str = Cookie(default="", alias=OAUTH_COOKIE, max_length=8_000),
    db: Session = Depends(get_db),
):
    if not settings.GITHUB_OAUTH_CLIENT_ID or not settings.GITHUB_OAUTH_CLIENT_SECRET:
        raise HTTPException(
            status_code=503, detail="Integration temporarily unavailable"
        )
    user_id = _github_oauth_user(state, browser)
    user = db.get(User, user_id) if user_id else None
    release_connection(db)
    # Without a code, access was refused on GitHub's page.
    access = await _github_access(code) if user and code else None
    if not access:
        return _back_to_page("failed")
    access_token, login = access
    upsert_user_integration(
        db, "github", access_token, {"method": "oauth", "login": login}, user
    )
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action="User GitHub OAuth connection",
        resource_type="integration",
        resource_id="github",
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return _back_to_page("connected")


@router.post("/ghcr/connect")
def ghcr_connect(
    payload: IntegrationConnect,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    return _connect("ghcr", payload, request, db, admin)


@router.get("/ghcr/status")
def ghcr_status(db: Session = Depends(get_db), current_user=Depends(get_current_user)):
    user_status = get_user_status(db, "ghcr", current_user)
    if user_status["status"] == "configured":
        return success_response("GHCR status loaded", user_status)
    return success_response(
        "GHCR status loaded", visible_status(db, "ghcr", current_user)
    )


@router.post("/argocd/connect")
def argocd_connect(
    payload: IntegrationConnect,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    return _connect("argocd", payload, request, db, admin)


@router.get("/argocd/status")
def argocd_status(
    db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    return success_response(
        "Argo CD status loaded", visible_status(db, "argocd", current_user)
    )


@router.post("/kubernetes/connect")
def kubernetes_connect(
    payload: IntegrationConnect,
    request: Request,
    db: Session = Depends(get_db),
    admin=Depends(require_admin),
):
    return _connect("kubernetes", payload, request, db, admin)


@router.get("/kubernetes/status")
def kubernetes_status(
    db: Session = Depends(get_db), current_user=Depends(get_current_user)
):
    return success_response(
        "Kubernetes status loaded", visible_status(db, "kubernetes", current_user)
    )
