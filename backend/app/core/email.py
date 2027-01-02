import logging
import smtplib
import ssl
from dataclasses import dataclass
from email.message import EmailMessage

import httpx

from app.core.config import settings

logger = logging.getLogger(__name__)
NOT_YOU = "If you did not ask for it, you can ignore this email."


@dataclass(frozen=True)
class EmailContent:
    subject: str
    text: str
    html: str


def email_available() -> bool:
    """Whether this server can send email at all."""
    if settings.EMAIL_PROVIDER == "resend":
        return bool(settings.RESEND_API_KEY)
    return settings.EMAIL_PROVIDER == "smtp" and bool(settings.SMTP_HOST)


def _page(title: str, *paragraphs: str) -> str:
    """Nothing here comes from a visitor, so nothing has to be escaped."""
    rows = "\n".join(f"      {paragraph}" for paragraph in paragraphs)
    return f"""
    <div style="font-family:Arial,sans-serif;max-width:560px;margin:0 auto;padding:24px;color:#0f172a">
      <h2 style="margin:0 0 12px">{title}</h2>
{rows}
    </div>
    """


def _paragraph(text: str) -> str:
    return f'<p style="font-size:15px;line-height:1.6">{text}</p>'


def _small(text: str) -> str:
    return f'<p style="font-size:13px;color:#64748b">{text}</p>'


def _site() -> str:
    return settings.FRONTEND_URL.rstrip("/")


def _send_resend_email(email: str, purpose: str, content: EmailContent) -> bool:
    if not settings.RESEND_API_KEY:
        logger.warning("EMAIL_PROVIDER=resend but RESEND_API_KEY is not configured")
        return False
    payload = {
        "from": f"OpsForge <{settings.SMTP_FROM_EMAIL}>",
        "to": [email],
        "subject": content.subject,
        "html": content.html,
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


def _send_smtp_email(email: str, purpose: str, content: EmailContent) -> bool:
    message = EmailMessage()
    message["From"] = settings.SMTP_FROM_EMAIL
    message["To"] = email
    message["Subject"] = content.subject
    message.set_content(content.text)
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
        return True
    except (OSError, smtplib.SMTPException) as exc:
        logger.warning(
            "SMTP delivery failed purpose=%s error=%s", purpose, type(exc).__name__
        )
        return False


def send_email(email: str, purpose: str, content: EmailContent) -> bool:
    """Send one email. The answer says whether the mail server took it."""
    if settings.EMAIL_PROVIDER == "resend":
        return _send_resend_email(email, purpose, content)
    if settings.EMAIL_PROVIDER == "smtp" and settings.SMTP_HOST:
        return _send_smtp_email(email, purpose, content)
    logger.info("Email delivery unavailable purpose=%s", purpose)
    return False


def emit_email_code(email: str, code: str) -> None:
    content = EmailContent(
        subject="Verify your OpsForge email",
        text=f"Your OpsForge code is {code}. It expires in 15 minutes.",
        html=_page(
            "OpsForge security code",
            _paragraph("Use this 6-digit code to verify your email."),
            f'<div style="font-size:32px;letter-spacing:8px;font-weight:700;margin:24px 0;padding:16px;background:#f1f5f9;border-radius:8px;text-align:center">{code}</div>',
            _small(f"This code expires in 15 minutes. {NOT_YOU}"),
        ),
    )
    send_email(email, "verification", content)


def emit_reset_link(email: str, token: str) -> None:
    # What follows the # stays in the browser, so it is in no log of a server.
    link = f"{_site()}/reset-password#{token}"
    once = "The link works for one hour and only once."
    content = EmailContent(
        subject="Reset your OpsForge password",
        text=f"Choose a new password for OpsForge:\n\n{link}\n\n{once} {NOT_YOU}\n",
        html=_page(
            "Reset your OpsForge password",
            _paragraph("Open this link to choose a new password."),
            f'<p style="font-size:15px;margin:24px 0"><a href="{link}">Choose a new password</a></p>',
            _small(f"{once} {NOT_YOU}"),
        ),
    )
    send_email(email, "password-reset", content)


def emit_password_changed(email: str) -> None:
    link = f"{_site()}/forgot-password"
    done = "The password of your OpsForge account was changed. All other logins ended."
    yours = "If this was you, there is nothing to do."
    content = EmailContent(
        subject="Your OpsForge password was changed",
        text=f"{done}\n\n{yours} If not, reset it now: {link}\n",
        html=_page(
            "Your OpsForge password was changed",
            _paragraph(done),
            _paragraph(f'{yours} If not, <a href="{link}">reset it now</a>.'),
        ),
    )
    send_email(email, "password-changed", content)
