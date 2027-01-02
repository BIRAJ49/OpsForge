from fastapi import APIRouter, BackgroundTasks, Depends, Request
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.permissions import get_current_user, rate_limit, request_meta
from app.core.response import success_response
from app.schemas.auth import (
    ForgotPasswordRequest,
    LoginRequest,
    LogoutRequest,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    VerifyEmailRequest,
)
from app.schemas.user import UserOut
from app.services import auth_service
from app.services.audit_service import record_audit

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", dependencies=[Depends(rate_limit("register", 10, 3600))])
def register(
    payload: RegisterRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user = auth_service.register(db, payload, background.add_task)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action="User registration",
        resource_type="user",
        resource_id=user.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "If verification is needed, check your email for a code.", status_code=202
    )


@router.post("/login", dependencies=[Depends(rate_limit("login", 8, 300))])
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    ip, ua = request_meta(request)
    user, tokens = auth_service.login(db, payload.email, payload.password, ip)
    record_audit(
        db,
        user_id=user.id,
        action=auth_service.LOGIN,
        resource_type="user",
        resource_id=user.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response(
        "Login successful",
        {**tokens, "user": UserOut.model_validate(user).model_dump()},
    )


@router.post("/refresh", dependencies=[Depends(rate_limit("refresh", 30, 300))])
def refresh(payload: RefreshRequest, db: Session = Depends(get_db)):
    user, tokens = auth_service.refresh(db, payload.refresh_token)
    db.commit()
    return success_response(
        "Token refreshed", {**tokens, "user": UserOut.model_validate(user).model_dump()}
    )


@router.post("/logout", dependencies=[Depends(rate_limit("logout", 30, 300))])
def logout(payload: LogoutRequest, request: Request, db: Session = Depends(get_db)):
    """The access token may have run out by now, so this does without it."""
    user_id = auth_service.logout(db, payload.refresh_token)
    if user_id:
        ip, ua = request_meta(request)
        record_audit(
            db,
            user_id=user_id,
            action="User logout",
            resource_type="user",
            resource_id=user_id,
            ip_address=ip,
            user_agent=ua,
        )
    db.commit()
    return success_response("Logout successful")


@router.post(
    "/verify-email", dependencies=[Depends(rate_limit("verify-email", 10, 900))]
)
def verify_email(
    payload: VerifyEmailRequest, request: Request, db: Session = Depends(get_db)
):
    user = auth_service.verify_email(db, payload)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action="Email verification",
        resource_type="user",
        resource_id=user.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response("Email verified successfully")


@router.post(
    "/resend-verification-code",
    dependencies=[Depends(rate_limit("resend-verification", 5, 900))],
)
def resend_verification(
    payload: ForgotPasswordRequest,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    auth_service.resend_verification(db, payload.email, background.add_task)
    db.commit()
    return success_response(
        "If the email exists and is unverified, a new code was sent"
    )


@router.post(
    "/forgot-password", dependencies=[Depends(rate_limit("forgot-password", 5, 900))]
)
def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    auth_service.forgot_password(db, payload.email, background.add_task)
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=None,
        action="Password reset request",
        resource_type="user",
        resource_id=payload.email.lower(),
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    return success_response("If the account exists, a reset link was sent")


@router.post(
    "/reset-password",
    dependencies=[Depends(rate_limit("reset-password", 10, 900))],
    responses={400: {"description": "The link does not work, or a common password"}},
)
def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
):
    user = auth_service.reset_password(
        db, payload.token, payload.new_password, background.add_task
    )
    ip, ua = request_meta(request)
    record_audit(
        db,
        user_id=user.id,
        action="Password reset success",
        resource_type="user",
        resource_id=user.id,
        ip_address=ip,
        user_agent=ua,
    )
    db.commit()
    # The link does not tell the page whose it is, and the next step is to log in.
    return success_response("Password reset successful", {"email": user.email})


@router.get("/me")
def me(current_user=Depends(get_current_user)):
    return success_response(
        "Current user loaded", UserOut.model_validate(current_user).model_dump()
    )
