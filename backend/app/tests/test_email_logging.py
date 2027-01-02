from app.core import email

CONTENT = email.EmailContent("Subject", "Text", "<p>Text</p>")


def test_delivery_failure_keeps_codes_private(monkeypatch, caplog, capsys):
    monkeypatch.setattr(email.settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(email, "_send_resend_email", lambda *args: False)
    email.emit_email_code("person@example.com", "352819")
    email.emit_reset_link("person@example.com", "352820")
    said = caplog.text + capsys.readouterr().out
    assert "35281" not in said
    assert "352820" not in said


def test_the_emails_about_a_password_lead_to_the_site(monkeypatch):
    sent = []
    monkeypatch.setattr(email, "send_email", lambda *args: sent.append(args))
    monkeypatch.setattr(email.settings, "FRONTEND_URL", "https://forge.example.com/")
    email.emit_reset_link("person@example.com", "abc")
    email.emit_password_changed("person@example.com")
    links = ("/reset-password#abc", "/forgot-password")
    for (address, _, content), link in zip(sent, links, strict=True):
        assert address == "person@example.com"
        assert f"https://forge.example.com{link}\n" in content.text
        assert f'href="https://forge.example.com{link}"' in content.html


def test_smtp_requires_verified_tls(monkeypatch, caplog):
    from unittest.mock import MagicMock
    import ssl

    smtp = MagicMock()
    client = smtp.return_value.__enter__.return_value
    monkeypatch.setattr(email.smtplib, "SMTP", smtp)
    monkeypatch.setattr(email.settings, "EMAIL_PROVIDER", "smtp")
    monkeypatch.setattr(email.settings, "SMTP_HOST", "mail.example.com")
    monkeypatch.setattr(email.settings, "APP_ENV", "production")
    monkeypatch.setattr(email.settings, "SMTP_USERNAME", "mailer")
    email.emit_email_code("person@example.com", "123456")
    context = client.starttls.call_args.kwargs["context"]
    assert context.verify_mode == ssl.CERT_REQUIRED
    assert context.check_hostname
    client.send_message.assert_called_once()
    client.starttls.side_effect = OSError("private diagnostic")
    client.send_message.reset_mock()
    email.emit_email_code("person@example.com", "123456")
    client.send_message.assert_not_called()
    assert "private diagnostic" not in caplog.text


def test_resend_provider_error_and_success(monkeypatch, caplog):
    from unittest.mock import MagicMock
    import httpx

    post = MagicMock()
    monkeypatch.setattr(email.httpx, "post", post)
    monkeypatch.setattr(email.settings, "RESEND_API_KEY", "test")
    assert email._send_resend_email("person@example.com", "verification", CONTENT)
    assert post.call_args.kwargs["json"]["subject"] == "Subject"
    assert post.call_args.kwargs["json"]["html"] == "<p>Text</p>"
    post.side_effect = httpx.ConnectError("private diagnostic")
    assert not email._send_resend_email("person@example.com", "password-reset", CONTENT)
    assert "private diagnostic" not in caplog.text


def test_a_server_without_a_mail_account_sends_nothing(monkeypatch):
    assert not email.email_available()
    assert not email.send_email("person@example.com", "app-alert", CONTENT)
    monkeypatch.setattr(email.settings, "EMAIL_PROVIDER", "resend")
    assert not email.email_available()
    assert not email.send_email("person@example.com", "app-alert", CONTENT)
    monkeypatch.setattr(email.settings, "EMAIL_PROVIDER", "smtp")
    assert not email.email_available()
    monkeypatch.setattr(email.settings, "SMTP_HOST", "mail.example.com")
    assert email.email_available()
