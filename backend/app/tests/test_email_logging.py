from app.core import email


def test_delivery_failure_keeps_codes_private(monkeypatch, caplog, capsys):
    monkeypatch.setattr(email.settings, "EMAIL_PROVIDER", "resend")
    monkeypatch.setattr(email, "_send_resend_email", lambda *args: False)
    email.emit_email_code("person@example.com", "password-reset", "352819")
    assert "352819" not in caplog.text + capsys.readouterr().out
