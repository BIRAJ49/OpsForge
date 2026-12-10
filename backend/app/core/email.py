import logging
import smtplib
import ssl
from email.message import EmailMessage

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)


def _subject_for(purpose: str) -> str:
    if purpose == "verification":
        return "Verify your OpsForge email"
    if purpose == "password-reset":
        return "Reset your OpsForge password"
    return "Your OpsForge code"


def _html_for(purpose: str, code: str) -> str:
    action = "verify your email" if purpose == "verification" else "reset your password"
    return f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;color:#0f172a">
      <h2 style="margin:0 0 12px">OpsForge security code</h2>
      <p style="font-size:15px;line-height:1.6">Use this 6-digit code to {action}.</p>
      <div style="font-size:32px;letter-spacing:8px;font-weight:700;margin:24px 0;padding:16px;background:#f1f5f9;border-radius:8px;text-align:center">{code}</div>
      <p style="font-size:13px;color:#64748b">This code expires in 15 minutes. If you did not request it, you can ignore this email.</p>
    </div>
    """


def _send_resend_email(email: str, purpose: str, code: str) -> bool:
    if not settings.RESEND_API_KEY:
        logger.warning("EMAIL_PROVIDER=resend but RESEND_API_KEY is not configured")
        return False
    payload = {
        "from": f"OpsForge <{settings.SMTP_FROM_EMAIL}>",
        "to": [email],
        "subject": _subject_for(purpose),
        "html": _html_for(purpose, code),
    }
    try:
        response = httpx.post(
            "https://api.resend.com/emails",
            headers={
                "Authorization": f"Bearer {settings.RESEND_API_KEY}",
                "Content-Type": "application/json",
            },
            json=payload,
            timeout=10,
        )
        response.raise_for_status()
        logger.info("Delivered %s email", purpose)
        return True
    except httpx.HTTPError as exc:
        logger.warning(
            "Email delivery failed purpose=%s error=%s", purpose, type(exc).__name__
        )
        return False


def emit_email_code(email: str, purpose: str, code: str) -> None:
    if settings.EMAIL_PROVIDER == "resend":
        _send_resend_email(email, purpose, code)
        return
    if settings.EMAIL_PROVIDER == "smtp" and settings.SMTP_HOST:
        message = EmailMessage()
        message["From"] = settings.SMTP_FROM_EMAIL
        message["To"] = email
        message["Subject"] = _subject_for(purpose)
        message.set_content(f"Your OpsForge code is {code}. It expires in 15 minutes.")
        try:
            with smtplib.SMTP(
                settings.SMTP_HOST, settings.SMTP_PORT or 587, timeout=10
            ) as client:
                # A local mail catcher may accept unauthenticated development mail.
                if (
                    settings.APP_ENV.lower() not in {"development", "local", "test"}
                    or settings.SMTP_USERNAME
                ):
                    tls_context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
                    tls_context.load_default_certs()
                    tls_context.verify_mode = ssl.CERT_REQUIRED
                    tls_context.check_hostname = True
                    client.starttls(context=tls_context)
                if settings.SMTP_USERNAME:
                    client.login(settings.SMTP_USERNAME, settings.SMTP_PASSWORD or "")
                client.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            logger.warning(
                "SMTP delivery failed purpose=%s error=%s", purpose, type(exc).__name__
            )
        return
    logger.info("Email delivery unavailable purpose=%s", purpose)
