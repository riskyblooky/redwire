"""
Email service utility — sends emails via SMTP using settings from auth_settings table.
What an email says and looks like is ``utils/email_templates.py``.
"""
import re
import asyncio
import smtplib
import ssl
import tempfile
import logging
from datetime import datetime, timezone
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from email.utils import format_datetime, make_msgid
from typing import Optional, Dict

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select
from models.auth_settings import AuthSetting
from utils import email_templates
from utils.email_templates import LOGO_CID, RenderedEmail

logger = logging.getLogger(__name__)

# GHSA-m28w-p732-3rm5 follow-up: defense-in-depth header-injection guard at
# the send_email boundary. The main GHSA already HTML-escaped user data
# rendered into the email BODY; this catches the shape where a future
# caller wires user-supplied text into the SUBJECT or RECIPIENT fields
# (e.g. an automation rule that stuffs a finding title into the subject).
# A raw ``\r\n`` in either becomes a header split — attacker smuggles
# ``\r\nBcc: attacker@evil`` and the outer stack routes a copy.
#
# Python's ``email.message`` refuses some of these at serialize time, but
# ``smtplib.SMTP.sendmail(msg.as_string())`` will happily hand off a
# pre-serialized string that already contains the injection. Fail loudly
# at the wrapper instead of trusting library-layer behavior.
_HEADER_INJECTION_RE = re.compile(r"[\r\n]")

# Loose but strict-enough: no whitespace or comma (RFC-compliant addresses
# never contain either outside of quoted-local-parts, which we're not
# handling), single ``@``, at least one dot in the domain. `email.utils
# .parseaddr` is more permissive and returns a tuple even for garbage
# input, so we do the reject upstream of it.
_ADDR_RE = re.compile(r"^[^\s,<>]+@[^\s,<>]+\.[^\s,<>]+$")


def _guard_email_headers(subject: str, recipients) -> None:
    """Reject subject values or recipient addresses that could inject
    into the SMTP header stream. Raises ValueError on bad input so the
    caller — typically an automation action — surfaces the failure in
    logs and fails the action rather than silently sending elsewhere."""
    if _HEADER_INJECTION_RE.search(subject or ""):
        raise ValueError("Email subject contains CR/LF; refusing to send.")
    if isinstance(recipients, str):
        recipients = [recipients]
    for r in recipients or ():
        if not isinstance(r, str) or _HEADER_INJECTION_RE.search(r):
            raise ValueError(f"Recipient address contains CR/LF: {r!r}")
        if not _ADDR_RE.match(r):
            raise ValueError(f"Recipient address is not RFC-compliant: {r!r}")


async def _get_smtp_settings(db: AsyncSession) -> Dict[str, str]:
    """Load SMTP settings from the auth_settings table."""
    result = await db.execute(
        select(AuthSetting).where(AuthSetting.key.like("smtp_%"))
    )
    return {s.key: s.value or "" for s in result.scalars().all()}


def _build_smtp_tls_context(settings: Dict[str, str]) -> ssl.SSLContext:
    """GHSA-6j38-7gfm-ch45: build a verifying SSL context for SMTP.

    Mirrors the LDAP TLS pattern in ``auth.ldap_auth._build_tls_config``:
    strict-by-default with two operator opt-ins for on-prem setups whose
    SMTP relay isn't backed by a public CA.

      - ``smtp_tls_ca_cert`` (PEM text): loaded into the context so a
        private-CA-issued cert is verified against the operator-supplied
        chain rather than the system bundle. Written to a temp file
        because ``load_verify_locations`` doesn't accept in-memory PEM
        on older Pythons; unlinked after loading.
      - ``smtp_tls_verify=false``: last-resort disable. Emits a WARNING
        so the operator sees the state in logs and monitoring.

    Absent both settings: ``ssl.create_default_context()`` — the
    system CA bundle, ``CERT_REQUIRED``, ``check_hostname=True``. That
    reverses the pre-fix behaviour where ``smtplib`` silently fell
    back to ``_create_stdlib_context()`` (``CERT_NONE``) whenever
    ``context=`` was omitted — the actual defect the CVE names.
    """
    ca_cert_pem = settings.get("smtp_tls_ca_cert", "").strip()
    tls_verify = settings.get("smtp_tls_verify", "true").lower() != "false"

    if ca_cert_pem:
        ctx = ssl.create_default_context()
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pem", mode="w")
        try:
            tmp.write(ca_cert_pem)
            tmp.close()
            ctx.load_verify_locations(cafile=tmp.name)
        finally:
            try:
                import os as _os
                _os.unlink(tmp.name)
            except OSError:
                pass
        return ctx

    if not tls_verify:
        logger.warning(
            "SMTP TLS certificate validation is DISABLED "
            "(smtp_tls_verify=false). Outbound mail can be intercepted."
        )
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    return ssl.create_default_context()


def smtp_port(raw) -> int:
    """The configured SMTP port; 587 when blank or not a valid port (a blank
    port field used to raise ValueError on every send and on the settings
    page)."""
    try:
        port = int(str(raw).strip())
    except (TypeError, ValueError):
        return 587
    return port if 0 < port < 65536 else 587


def build_message(*, from_email: str, from_name: str, to_email: str, subject: str, html_body: str,
                  text_body: Optional[str] = None, logo: Optional[bytes] = None) -> EmailMessage:
    """The message on the wire. ``EmailMessage`` encodes and folds the
    headers (a non-ASCII sender name or subject included); both bodies are
    quoted-printable, so no line passes SMTP's 998-character limit."""
    msg = EmailMessage(policy=SMTP_POLICY)
    # A sender name saved with a line break is flattened, not a header split.
    msg["From"] = Address(display_name=" ".join((from_name or "").split()), addr_spec=from_email)
    msg["To"] = to_email
    msg["Subject"] = subject
    msg["Date"] = format_datetime(datetime.now(timezone.utc))
    msg["Message-ID"] = make_msgid(domain=from_email.rpartition("@")[2] or None)
    # Machine-sent: no out-of-office replies, please.
    msg["Auto-Submitted"] = "auto-generated"
    msg["X-Auto-Response-Suppress"] = "All"

    msg.set_content(text_body or subject, cte="quoted-printable")
    msg.add_alternative(html_body, subtype="html", cte="quoted-printable")
    if logo and f"cid:{LOGO_CID}" in html_body:
        msg.get_payload()[1].add_related(logo, maintype="image", subtype="png", cid=f"<{LOGO_CID}>")
    return msg


def _send_smtp(
    host: str,
    port: int,
    username: str,
    password: str,
    use_tls: bool,
    from_email: str,
    from_name: str,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: Optional[str] = None,
    tls_context: Optional[ssl.SSLContext] = None,
    logo: Optional[bytes] = None,
) -> bool:
    """Low-level SMTP send.  Returns True on success."""
    msg = build_message(from_email=from_email, from_name=from_name, to_email=to_email, subject=subject,
                        html_body=html_body, text_body=text_body, logo=logo)

    # GHSA-6j38-7gfm-ch45: fall back to a verifying default context if the
    # caller didn't supply one — treat "no context passed" as "verify
    # against the system CA bundle", never as "accept any cert" which is
    # what smtplib does when context= is omitted entirely.
    if tls_context is None:
        tls_context = ssl.create_default_context()

    try:
        if port == 465:
            # Implicit TLS (SMTPS). 465 is TLS-only: with TLS unticked, plain
            # SMTP sat waiting for a greeting the server never sends in
            # cleartext until the timeout. Always TLS here.
            if not use_tls:
                logger.warning("SMTP port 465 is implicit TLS; connecting with TLS although it is turned off")
            server = smtplib.SMTP_SSL(host, port, timeout=15, context=tls_context)
        else:
            server = smtplib.SMTP(host, port, timeout=15)
            if use_tls:
                server.starttls(context=tls_context)

        if username and password:
            server.login(username, password)

        server.sendmail(from_email, [to_email], msg.as_bytes())
        server.quit()
        logger.info(f"Email sent to {to_email}")
        return True
    except Exception as e:
        logger.error(f"Failed to send email to {to_email}: {e}")
        raise


async def send_email(
    db: AsyncSession,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: Optional[str] = None,
    logo: Optional[bytes] = None,
) -> bool:
    """Send an email using SMTP settings from the database."""
    # Header/recipient guard — see _guard_email_headers docstring. Run
    # BEFORE loading settings so a bad caller fails fast without touching
    # the DB. GHSA-m28w-p732-3rm5 follow-up.
    _guard_email_headers(subject, to_email)

    cfg = await _get_smtp_settings(db)

    if cfg.get("smtp_enabled", "false").lower() != "true":
        logger.warning("Email not sent — SMTP is disabled")
        return False

    host = cfg.get("smtp_host", "")
    port = smtp_port(cfg.get("smtp_port"))
    username = cfg.get("smtp_username", "")
    password = cfg.get("smtp_password", "")
    use_tls = cfg.get("smtp_use_tls", "true").lower() == "true"
    from_email = cfg.get("smtp_from_email", "")
    from_name = cfg.get("smtp_from_name", "RedWire")

    if not host or not from_email:
        logger.error("SMTP host or from_email not configured")
        return False

    tls_context = _build_smtp_tls_context(cfg) if use_tls else None

    # smtplib blocks (connect, TLS, login, send: up to 15s per step against
    # a slow or unreachable server); run it off the event loop so one email
    # doesn't stall every request on this worker.
    return await asyncio.to_thread(
        _send_smtp,
        host=host,
        port=port,
        username=username,
        tls_context=tls_context,
        password=password,
        use_tls=use_tls,
        from_email=from_email,
        from_name=from_name,
        to_email=to_email,
        subject=subject,
        html_body=html_body,
        text_body=text_body,
        logo=logo,
    )


async def send_rendered(db: AsyncSession, to_email: str, email: RenderedEmail) -> bool:
    return await send_email(db, to_email, email.subject, email.html, email.text, logo=email.logo)


async def send_password_reset_email(db: AsyncSession, to_email: str, reset_url: str, username: str,
                                    name: Optional[str] = None) -> bool:
    config = await email_templates.load_config(db)
    return await send_rendered(db, to_email, email_templates.password_reset(
        config, reset_url, username=username, name=name))


async def send_security_notice(db: AsyncSession, to_email: str, event: str, username: str,
                               name: Optional[str] = None) -> bool:
    """Tell an account's owner its password or 2FA changed, so a change they
    didn't make is noticed. ``event``: a key of ``SECURITY_EVENTS``."""
    config = await email_templates.load_config(db)
    return await send_rendered(db, to_email, email_templates.security_notice(
        config, event, username=username, name=name))


async def send_test_email(db: AsyncSession, to_email: str) -> bool:
    """Send a test email to verify the SMTP configuration, in the layout and
    branding real emails use."""
    return await send_rendered(db, to_email, email_templates.smtp_test(
        await email_templates.load_config(db), to_email))


async def send_notification_email(db: AsyncSession, to_email: str, *, event_type: str, title: str,
                                  message: Optional[str] = None, link: Optional[str] = None,
                                  username: str = "", name: Optional[str] = None,
                                  engagement_id: Optional[str] = None) -> bool:
    """``link`` may be a path in the app. On an engagement with
    classification markings the email leaves the details out."""
    from utils.site_url import absolute_url
    config = await email_templates.load_config(db)
    minimal = await email_templates.must_be_minimal(db, engagement_id)
    return await send_rendered(db, to_email, email_templates.notification(
        config, event_type=event_type, title=title, message=message, link=absolute_url(link),
        username=username, name=name, minimal=minimal,
        settings_link=absolute_url("/profile?tab=notifications")))
