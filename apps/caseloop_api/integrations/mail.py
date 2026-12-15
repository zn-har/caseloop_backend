"""Transactional email over SMTP. The provider is configuration, not code.

Locally this is Mailpit, which never leaves the machine. Before launch, point
CASELOOP_SMTP_* at an India-region provider (see docs/AUTH.md).
"""
import logging
import smtplib
import ssl
from email.message import EmailMessage

from ..auth.settings import is_production, setting

log = logging.getLogger("caseloop.mail")


def send_mail(to: str, subject: str, text: str) -> None:
    host, sender = setting("CASELOOP_SMTP_HOST"), setting("CASELOOP_MAIL_FROM")
    if not host or not sender:
        if is_production():
            raise RuntimeError("Set CASELOOP_SMTP_HOST and CASELOOP_MAIL_FROM to send email.")
        # Development without a mail server: print so the link can still be followed.
        print(f"\n[mail not configured] To: {to}\nSubject: {subject}\n\n{text}\n", flush=True)
        return
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = sender, to, subject
    message.set_content(text)
    port = int(setting("CASELOOP_SMTP_PORT", "465"))
    context = ssl.create_default_context()
    if setting("CASELOOP_SMTP_INSECURE_TLS") == "true" and not is_production():
        # Mailpit's local certificate is self-signed.
        context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    client = (smtplib.SMTP_SSL(host, port, context=context, timeout=12) if port == 465
              else smtplib.SMTP(host, port, timeout=12))
    with client:
        if port != 465 and setting("CASELOOP_SMTP_STARTTLS", "true") != "false":
            client.starttls(context=context)
        user = setting("CASELOOP_SMTP_USER")
        if user:
            client.login(user, setting("CASELOOP_SMTP_PASSWORD", ""))
        client.send_message(message)


def send_mail_quietly(to: str, subject: str, text: str) -> None:
    """For background sends: a mail outage must not turn into a 500 after the response."""
    try:
        send_mail(to, subject, text)
    except Exception:  # noqa: BLE001 - logged, and the user can ask for the email again
        log.exception("Could not send %r", subject)
