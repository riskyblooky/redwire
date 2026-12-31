"""Outgoing email: the types RedWire sends, their editable text, the site's
branding, and the one layout they all use.

**What an administrator can change** (Admin → Email → Templates): branding
(product name, tagline, footer, accent colour, logo), how much detail emails
carry, and a few plain-text fields per email type. **What they can't:** the
layout, links and security sentences. The renderer adds those itself, so no
edit can lose or redirect a password-reset link.

**Not a template engine.** Text may use ``{{ product.name }}``-style variables
from a fixed list per type, replaced in one pass by
``utils.template_variables.resolve_text``; everything is HTML-escaped after.

**A bad override never stops an email.** Saving validates; reading validates
again field by field, and a stored field that no longer passes is ignored in
favour of the shipped text. ``render`` falls back to the shipped text and
branding if anything raises.

Storage: ``auth_settings`` rows ``email_branding`` (JSON),
``email_template.<key>`` (JSON of overridden fields) and ``email_logo``
(base64 PNG, already re-encoded). A missing row is the default.
"""

from __future__ import annotations

import base64
import html as _html
import io
import json
import logging
import re
from dataclasses import dataclass, field, replace
from functools import lru_cache
from pathlib import Path
from typing import Optional

from sqlalchemy import select

from models.auth_settings import AuthSetting
from utils.template_variables import _TOKEN, resolve_text

logger = logging.getLogger(__name__)

BRANDING_KEY = "email_branding"
LOGO_KEY = "email_logo"
TEMPLATE_PREFIX = "email_template."
LOGO_CID = "redwire-logo"
_LOGO_PATH = Path(__file__).resolve().parent.parent / "assets" / "redwire-email.png"

DEFAULT_ACCENT = "#dc2626"
SUBJECT_MAX = 150
CONTENT_LEVELS = ("full", "minimal")
LOGO_MODES = ("default", "custom", "none")
LOGO_UPLOAD_MAX = 512 * 1024
LOGO_STORED_MAX = 64 * 1024
_LOGO_BOX = (480, 160)
RESET_EXPIRES_MINUTES = 30


# ── the registry ────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Field:
    name: str
    label: str
    default: str
    max_length: int
    help: str = ""
    multiline: bool = False
    required: bool = True


@dataclass(frozen=True)
class EmailType:
    key: str
    label: str
    description: str
    fields: tuple[Field, ...]
    variables: tuple[str, ...]
    # Account emails: links and addresses of sites are refused in their text.
    security: bool = False
    # What the renderer always adds, shown in the editor.
    locked: tuple[str, ...] = ()


#: name → (description, example used by the preview)
VARIABLES: dict[str, tuple[str, str]] = {
    "product.name": ("The product name from Branding", "RedWire"),
    "recipient.name": ("The recipient's full name, else their username", "Alex Smith"),
    "recipient.username": ("The recipient's username", "asmith"),
    "event.title": ("What happened", "Your password was changed"),
    "notification.title": ("The notification's title", "New finding: SQL injection in login form"),
    "notification.message": ("The notification's message", "Priya Raman created a CRITICAL finding"),
    "notification.event": ("The kind of event", "New finding"),
    "rule.name": ("The automation rule's name", "Critical finding escalation"),
}

_SUBJECT_HELP = "The inbox line."

TYPES: dict[str, EmailType] = {t.key: t for t in (
    EmailType(
        "password_reset", "Password reset", "Sent when someone asks for a reset link on the sign-in page.",
        (
            Field("subject", "Subject", "{{ product.name }}: Reset your password", SUBJECT_MAX, _SUBJECT_HELP),
            Field("intro", "Opening text",
                  "Hi {{ recipient.name }},\n\nA password reset was requested for your account. "
                  "Use the button below to choose a new password.", 1000, multiline=True),
            Field("button_label", "Button", "Reset password", 28),
            Field("closing", "Closing note", "", 500, "Optional. Printed after the security notes.",
                  multiline=True, required=False),
        ),
        ("product.name", "recipient.name", "recipient.username"),
        security=True,
        locked=("The reset button, and the same link as text",
                "That the link works once and when it expires",
                "That a reset also turns off two-factor authentication",
                "What to do if you didn't ask for it"),
    ),
    EmailType(
        "account_security", "Account security notice",
        "Sent when an account's password or two-factor authentication changes, whatever the user's notification "
        "settings are.",
        (
            Field("subject", "Subject", "{{ product.name }}: {{ event.title }}", SUBJECT_MAX, _SUBJECT_HELP),
            Field("intro", "Opening text", "Hi {{ recipient.name }},", 1000, multiline=True),
            Field("contact", "If it wasn't them",
                  "Contact your administrator right away.", 300,
                  "Follows “If this wasn't you, your account may be compromised.”", multiline=True),
        ),
        ("product.name", "recipient.name", "recipient.username", "event.title"),
        security=True,
        locked=("What changed", "The warning if it wasn't you"),
    ),
    EmailType(
        "notification", "Notification",
        "Every notification a user chose to get by email: new findings, reviews, mentions, expiring domains and "
        "the rest.",
        (
            Field("subject", "Subject", "{{ product.name }}: {{ notification.title }}", SUBJECT_MAX, _SUBJECT_HELP),
            Field("button_label", "Button", "Open in {{ product.name }}", 28),
            Field("reason", "Why they got it",
                  "You're receiving this because you turned on email for this event.", 300, multiline=True),
        ),
        ("product.name", "recipient.name", "recipient.username",
         "notification.title", "notification.message", "notification.event"),
        locked=("The notification's title, message and link", "A link to their notification settings"),
    ),
    EmailType(
        "automation", "Automation email",
        "Sent by an automation rule's email action. The rule sets the subject and message.",
        (
            Field("button_label", "Button", "Open in {{ product.name }}", 28),
            Field("reason", "Why they got it", "Sent by the automation rule “{{ rule.name }}”.", 300, multiline=True),
        ),
        ("product.name", "rule.name"),
        locked=("The rule's subject and message", "The link to the record"),
    ),
)}

#: Short heading per notification event (EVENT_TYPES holds the longer
#: preference labels). Also the whole subject at the minimal content level.
EVENT_HEADINGS = {
    "engagement_assigned": "Added to an engagement",
    "engagement_removed": "Removed from an engagement",
    "finding_created": "New finding",
    "finding_status_changed": "Finding status changed",
    "engagement_status_changed": "Engagement status changed",
    "password_reset": "Password reset",
    "mention": "You were mentioned",
    "automation": "Automation",
    "finding_review_requested": "Finding review requested",
    "report_review_requested": "Report review requested",
    "report_reviewed": "Report reviewed",
    "template_submitted": "Template review requested",
    "template_reviewed": "Template reviewed",
    "domain_expiring": "Domain expiry",
    "server_expiring": "Server expiry",
}

#: Account security events: what the notice says happened.
SECURITY_EVENTS = {
    "password_changed": ("Your password was changed",
                         "Your password was changed, and you were signed out everywhere."),
    "password_reset_link": ("Your password was reset",
                            "Your password was reset with an emailed link. You were signed out everywhere. If "
                            "two-factor authentication was on, it is now off and its recovery codes no longer work: "
                            "set it up again in your profile."),
    "password_reset_admin": ("Your password was reset by an administrator",
                             "An administrator reset your password and you were signed out everywhere. You'll choose "
                             "a new one when you next sign in with the temporary password they give you."),
    "mfa_enabled": ("Two-factor authentication was turned on",
                    "Two-factor authentication was turned on for your account."),
    "mfa_disabled": ("Two-factor authentication was turned off",
                     "Two-factor authentication was turned off for your account. Signing in now needs only your "
                     "password."),
    "mfa_recovery_regenerated": ("Your recovery codes were replaced",
                                 "New two-factor recovery codes were created for your account. The old ones no longer "
                                 "work."),
}


# ── branding ────────────────────────────────────────────────────────────────

BRANDING_FIELDS = {"product_name": 60, "tagline": 100, "footer": 300}
BRANDING_DEFAULTS = {
    "product_name": "RedWire", "tagline": "Red Team Operations Platform", "footer": "",
    "accent": DEFAULT_ACCENT, "logo": "default", "content_level": "full",
}


@dataclass(frozen=True)
class Brand:
    product_name: str = "RedWire"
    tagline: str = "Red Team Operations Platform"
    footer: str = ""
    accent: str = DEFAULT_ACCENT
    logo: Optional[bytes] = None        # PNG, or None for the product name as text
    content_level: str = "full"


@dataclass(frozen=True)
class EmailConfig:
    """Branding and valid overrides as stored."""
    brand: Brand
    overrides: dict[str, dict[str, str]] = field(default_factory=dict)


@dataclass(frozen=True)
class RenderedEmail:
    subject: str
    html: str
    text: str
    logo: Optional[bytes] = None


@lru_cache(maxsize=1)
def default_logo() -> Optional[bytes]:
    try:
        return _LOGO_PATH.read_bytes()
    except OSError:
        logger.warning("email logo %s is missing", _LOGO_PATH)
        return None


# ── validation ──────────────────────────────────────────────────────────────

_HEX = re.compile(r"#[0-9a-fA-F]{6}")
_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_EMAIL_ADDRESS = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
# A scheme, "www.", or a bare "name.tld": mail clients turn all three into links.
_LINKLIKE = re.compile(r"[a-z][a-z0-9+.-]*://|\bwww\.|\b[\w-]+\.[^\W\d_]{2,24}\b", re.I)


def has_link(text: str) -> bool:
    """Text a mail client would turn into a web link (an email address is
    fine: "contact it@example.com")."""
    return bool(_LINKLIKE.search(_EMAIL_ADDRESS.sub(" ", _TOKEN.sub(" ", text))))


def _contrast_with_white(hex_colour: str) -> float:
    def channel(i):
        c = int(hex_colour[i:i + 2], 16) / 255
        return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
    lum = 0.2126 * channel(1) + 0.7152 * channel(3) + 0.0722 * channel(5)
    return 1.05 / (lum + 0.05)


def branding_error(name: str, value) -> Optional[str]:
    """Why a branding value can't be used, or None."""
    if not isinstance(value, str):
        return "must be text"
    if name in BRANDING_FIELDS:
        if len(value) > BRANDING_FIELDS[name]:
            return f"is too long (at most {BRANDING_FIELDS[name]} characters)"
        if name == "product_name" and not value.strip():
            return "can't be empty"
        if _CONTROL.search(value) or (name != "footer" and re.search(r"[\r\n]", value)):
            return "can't hold line breaks or control characters"
        # Branding prints in the password-reset email too.
        if has_link(value):
            return "can't hold a web address (an email address is fine)"
        return None
    if name == "accent":
        if not _HEX.fullmatch(value):
            return "must be a colour like #dc2626"
        if _contrast_with_white(value) < 4.5:
            return "is too light for the white button text; pick a darker colour"
        return None
    if name == "logo":
        return None if value in LOGO_MODES else "is not a logo choice"
    if name == "content_level":
        return None if value in CONTENT_LEVELS else "must be full or minimal"
    return "is not a branding setting"


def field_error(email_type: EmailType, name: str, value) -> Optional[str]:
    """Why a text override can't be used, or None."""
    f = next((x for x in email_type.fields if x.name == name), None)
    if f is None:
        return "is not a field of this email"
    if not isinstance(value, str):
        return "must be text"
    if len(value) > f.max_length:
        return f"is too long (at most {f.max_length} characters)"
    if f.required and not value.strip():
        return "can't be empty"
    if _CONTROL.search(value) or (not f.multiline and re.search(r"[\r\n]", value)):
        return "can't hold line breaks or control characters"
    unknown = resolve_text(value, {v: "" for v in email_type.variables}, rich=False,
                           names=frozenset(email_type.variables)).unknown
    if unknown:
        return (f"uses {', '.join('{{ ' + u + ' }}' for u in unknown)}, which this email doesn't have. "
                f"It can use {', '.join('{{ ' + v + ' }}' for v in email_type.variables)}")
    if email_type.security and has_link(value):
        return "can't hold a web address: the only link in an account email is the one added for you"
    return None


# ── load ────────────────────────────────────────────────────────────────────

def json_object(raw) -> dict:
    try:
        v = json.loads(raw) if raw else {}
    except (TypeError, ValueError):
        return {}
    return v if isinstance(v, dict) else {}


async def stored_rows(db) -> dict[str, AuthSetting]:
    """The email settings rows, by key."""
    rows = (await db.execute(select(AuthSetting).where(
        AuthSetting.key.in_([BRANDING_KEY, LOGO_KEY, *(TEMPLATE_PREFIX + k for k in TYPES)]))
        # set_auth_setting writes past the session: don't answer from its cache.
        .execution_options(populate_existing=True))).scalars().all()
    return {r.key: r for r in rows}


def branding_values(raw) -> dict[str, str]:
    """Defaults overlaid with the valid stored values."""
    out = dict(BRANDING_DEFAULTS)
    for name, value in json_object(raw).items():
        if name in out and branding_error(name, value) is None:
            out[name] = value
    return out


def make_brand(values: dict[str, str], custom_logo_b64: Optional[str]) -> Brand:
    logo = None
    if values["logo"] == "custom" and custom_logo_b64:
        try:
            logo = base64.b64decode(custom_logo_b64, validate=True)
        except ValueError:
            logo = None
        if not (logo or b"").startswith(b"\x89PNG"):
            logger.warning("the custom email logo is unreadable; sending without a logo")
            logo = None
    elif values["logo"] == "default":
        logo = default_logo()
    return Brand(product_name=values["product_name"].strip(), tagline=values["tagline"].strip(),
                 footer=values["footer"].strip(), accent=values["accent"], logo=logo,
                 content_level=values["content_level"])


def valid_overrides(key: str, stored: dict) -> tuple[dict[str, str], list[str]]:
    """(usable overrides, names of stored fields that no longer pass)."""
    ok, bad = {}, []
    for name, value in stored.items():
        if field_error(TYPES[key], name, value) is None:
            ok[name] = value
        else:
            bad.append(name)
    return ok, bad


async def load_config(db) -> EmailConfig:
    """The stored branding and text; the shipped ones if they can't be read."""
    try:
        rows = await stored_rows(db)
        overrides = {}
        for key in TYPES:
            row = rows.get(TEMPLATE_PREFIX + key)
            if row is None:
                continue
            ok, bad = valid_overrides(key, json_object(row.value))
            if bad:
                logger.warning("email template %s: ignoring saved %s (no longer valid)", key, ", ".join(bad))
            overrides[key] = ok
        branding, logo = rows.get(BRANDING_KEY), rows.get(LOGO_KEY)
        return EmailConfig(make_brand(branding_values(branding.value if branding else None),
                                      logo.value if logo else None), overrides)
    except Exception:
        logger.exception("email settings unreadable; using the shipped templates, without details")
        shipped = default_config()
        return replace(shipped, brand=replace(shipped.brand, content_level="minimal"))


def default_config() -> EmailConfig:
    return EmailConfig(Brand(logo=default_logo()))


# ── the layout ──────────────────────────────────────────────────────────────

_BG, _CARD, _LINE = "#060608", "#0c0c12", "#1e1e2a"
_TEXT, _BODY, _MUTED = "#e2e8f0", "#cbd5e1", "#94a3b8"
_FONT = "-apple-system,BlinkMacSystemFont,'Segoe UI',Roboto,Helvetica,Arial,sans-serif"
_WRAP = "word-break:break-word;overflow-wrap:anywhere;"


def _esc(s) -> str:
    return _html.escape(str(s)) if s is not None else ""


def _safe_link(link: Optional[str]) -> Optional[str]:
    return link if link and re.match(r"https?://", link, re.I) else None


def _paragraphs(text: str, style: str) -> str:
    parts = [p.strip() for p in re.split(r"\n\s*\n", text.replace("\r\n", "\n")) if p.strip()]
    return "\n".join(f'<p style="{style}">{_esc(p).replace(chr(10), "<br>" + chr(10))}</p>' for p in parts)


@dataclass(frozen=True)
class Content:
    """One email, before layout. Every string is plain text."""
    heading: str
    title: str
    body: str = ""
    link: Optional[str] = None
    link_label: str = ""
    show_link: bool = False             # print the link as text as well
    notes: tuple[str, ...] = ()         # after the button
    warning: str = ""                   # boxed
    meta: tuple[tuple[str, object], ...] = ()
    reason: str = ""                    # why the reader got it
    settings_link: Optional[str] = None


def layout(brand: Brand, c: Content) -> tuple[str, str]:
    """(HTML, plain text). A fluid card, at most 560 px, on tables with
    ``bgcolor`` so it survives clients that drop CSS; Outlook gets a
    fixed-width wrapper and a VML button."""
    link = _safe_link(c.link)
    p = f"margin:14px 0 0;font-size:14px;line-height:1.65;color:{_BODY};{_WRAP}"
    small = f"margin:12px 0 0;font-size:12px;line-height:1.6;color:{_MUTED};{_WRAP}"

    if brand.logo:
        mark = (f'<img src="cid:{LOGO_CID}" height="32" alt="{_esc(brand.product_name)}" '
                f'style="display:block;height:32px;width:auto;border:0;color:{_TEXT};font-size:18px;font-weight:700;">')
    else:
        mark = f'<span style="font-size:18px;font-weight:700;color:{_TEXT};{_WRAP}">{_esc(brand.product_name)}</span>'

    body = _paragraphs(c.body, p) if c.body else ""
    warning = ""
    if c.warning:
        warning = (f'<table role="presentation" cellpadding="0" cellspacing="0" border="0" width="100%" '
                   f'style="margin:18px 0 0;"><tr>\n<td bgcolor="#1f1013" style="background-color:#1f1013;'
                   f'border-left:3px solid #dc2626;padding:12px 16px;font-size:13px;line-height:1.6;'
                   f'color:#fca5a5;{_WRAP}">{_esc(c.warning)}</td>\n</tr></table>')
    meta = [(k, v) for k, v in c.meta if v not in (None, "")]
    meta_html = ""
    if meta:
        rows = "\n".join(
            f'<tr><td style="padding:5px 14px 5px 0;font-size:12px;color:{_MUTED};white-space:nowrap;'
            f'vertical-align:top;">{_esc(k)}</td>\n<td style="padding:5px 0;font-size:12px;line-height:1.5;'
            f'color:{_BODY};{_WRAP}">{_esc(v)}</td></tr>' for k, v in meta)
        meta_html = (f'<table role="presentation" bgcolor="{_BG}" cellpadding="0" cellspacing="0" border="0" '
                     f'width="100%" style="margin:18px 0 0;background-color:{_BG};border:1px solid {_LINE};">\n'
                     f'<tr><td style="padding:8px 14px;"><table role="presentation" cellpadding="0" cellspacing="0" '
                     f'border="0">\n{rows}\n</table></td></tr></table>')
    button = ""
    if link:
        href, label = _esc(link), _esc(c.link_label)
        button = f"""<table role="presentation" cellpadding="0" cellspacing="0" border="0" style="margin:24px 0 4px;">
<tr><td>
<!--[if mso]>
<v:roundrect xmlns:v="urn:schemas-microsoft-com:vml" xmlns:w="urn:schemas-microsoft-com:office:word"
 href="{href}"
 style="height:42px;v-text-anchor:middle;width:260px;" arcsize="19%" stroke="f" fillcolor="{brand.accent}">
<w:anchorlock/>
<center style="color:#ffffff;font-family:Segoe UI,Arial,sans-serif;font-size:14px;font-weight:600;">{label}</center>
</v:roundrect>
<![endif]-->
<!--[if !mso]><!-- -->
<table role="presentation" cellpadding="0" cellspacing="0" border="0"><tr>
<td bgcolor="{brand.accent}" style="background-color:{brand.accent};border-radius:8px;">
<a href="{href}"
 target="_blank" rel="noopener" style="display:inline-block;padding:12px 28px;font-family:{_FONT};font-size:14px;
font-weight:600;color:#ffffff;text-decoration:none;">{label}</a></td>
</tr></table>
<!--<![endif]-->
</td></tr></table>"""
        if c.show_link:
            button += (f'\n<p style="{small}">If the button doesn\'t work, paste this link into your browser:<br>\n'
                       f'<a href="{href}"\n style="color:{_BODY};word-break:break-all;">{href}</a></p>')
    notes = "\n".join(_paragraphs(n, small) for n in c.notes if n.strip())

    foot = []
    if c.reason:
        foot.append(_paragraphs(c.reason, f"margin:0 0 8px;font-size:12px;line-height:1.6;color:{_MUTED};{_WRAP}"))
    settings_link = _safe_link(c.settings_link)
    if settings_link:
        foot.append(f'<p style="margin:0 0 8px;font-size:12px;line-height:1.6;color:{_MUTED};">'
                    f'<a href="{_esc(settings_link)}" style="color:{_MUTED};">Notification settings</a></p>')
    if brand.footer:
        foot.append(_paragraphs(brand.footer, f"margin:0 0 8px;font-size:12px;line-height:1.6;color:{_MUTED};{_WRAP}"))
    signature = " · ".join(x for x in (brand.product_name, brand.tagline) if x)
    foot.append(f'<p style="margin:0;font-size:12px;color:{_MUTED};{_WRAP}">{_esc(signature)}</p>')
    footer = "\n".join(foot)
    # The inbox preview: what the subject doesn't already say.
    preheader = _esc(" ".join((c.body or c.title).split())[:140])

    html = f"""<!DOCTYPE html>
<html lang="en" xmlns:v="urn:schemas-microsoft-com:vml" xmlns:o="urn:schemas-microsoft-com:office:office">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<!-- Already dark: ask dark-mode clients not to invert it. -->
<meta name="color-scheme" content="dark">
<meta name="supported-color-schemes" content="dark">
<title>{_esc(c.title)}</title>
<style>
:root {{ color-scheme: dark; supported-color-schemes: dark; }}
[data-ogsb] .rw-bg {{ background-color: {_BG} !important; }}
[data-ogsb] .rw-card {{ background-color: {_CARD} !important; }}
@media (max-width: 480px) {{
.rw-pad {{ padding-left: 20px !important; padding-right: 20px !important; }}
.rw-outer {{ padding: 12px 8px !important; }}
}}
</style>
</head>
<body class="rw-bg" bgcolor="{_BG}" style="margin:0;padding:0;background-color:{_BG};color-scheme:dark;">
<div style="display:none;max-height:0;overflow:hidden;opacity:0;color:{_BG};font-size:1px;line-height:1px;">
{preheader}</div>
<table role="presentation" class="rw-bg" bgcolor="{_BG}" cellpadding="0" cellspacing="0" border="0" width="100%"
 style="background-color:{_BG};">
<tr><td class="rw-outer" align="center" style="padding:32px 16px;">
<!--[if mso]><table role="presentation" width="560" cellpadding="0" cellspacing="0" border="0"><tr><td><![endif]-->
<table role="presentation" class="rw-card" bgcolor="{_CARD}" cellpadding="0" cellspacing="0" border="0" width="100%"
 style="width:100%;max-width:560px;table-layout:fixed;background-color:{_CARD};border:1px solid {_LINE};
border-radius:16px;font-family:{_FONT};text-align:left;">
<tr><td class="rw-pad" style="padding:22px 32px 18px;">{mark}</td></tr>
<tr><td bgcolor="{brand.accent}" style="height:3px;background-color:{brand.accent};line-height:3px;font-size:0;">
&nbsp;</td></tr>
<tr><td class="rw-pad" style="padding:26px 32px 28px;">
<p style="margin:0 0 6px;font-size:12px;font-weight:600;color:{_MUTED};{_WRAP}">{_esc(c.heading)}</p>
<h1 style="margin:0;font-size:19px;font-weight:700;line-height:1.4;color:{_TEXT};{_WRAP}">{_esc(c.title)}</h1>
{body}
{warning}
{meta_html}
{button}
{notes}
</td></tr>
<tr><td class="rw-pad" style="padding:18px 32px 24px;border-top:1px solid {_LINE};">
{footer}
</td></tr>
</table>
<!--[if mso]></td></tr></table><![endif]-->
</td></tr>
</table>
</body>
</html>
"""
    parts = [c.title]
    if c.body:
        parts.append(c.body)
    if c.warning:
        parts.append(c.warning)
    if meta:
        parts.append("\n".join(f"{k}: {v}" for k, v in meta))
    if link:
        parts.append(f"{c.link_label}:\n{link}")
    parts += [n for n in c.notes if n.strip()]
    tail = [x for x in (c.reason, f"Notification settings: {settings_link}" if settings_link else "",
                        brand.footer, signature) if x]
    return html, "\n\n".join(parts) + "\n\n-- \n" + "\n".join(tail) + "\n"


# ── the emails ──────────────────────────────────────────────────────────────

def _one_line(s: str, cap: int = SUBJECT_MAX) -> str:
    s = " ".join(str(s).split())
    return s if len(s) <= cap else s[:cap - 1].rstrip() + "…"


def _texts(config: EmailConfig, key: str, values: dict[str, str]) -> dict[str, str]:
    """Every field of a type with its override or default, variables filled in."""
    t = TYPES[key]
    values = {"product.name": config.brand.product_name, **values}
    chosen = config.overrides.get(key, {})
    return {f.name: resolve_text(chosen.get(f.name, f.default), values, rich=False,
                                 names=frozenset(t.variables), blank_unresolved=True).text or ""
            for f in t.fields}


def _render(config: EmailConfig, key: str, values: dict, build) -> RenderedEmail:
    """Render with the site's text and branding; with the shipped ones if
    that raises. ``build(texts, brand) -> (subject, Content)``."""
    def once(cfg: EmailConfig) -> RenderedEmail:
        subject, content = build(_texts(cfg, key, values), cfg.brand)
        html, text = layout(cfg.brand, content)
        link = _safe_link(content.link)
        if link and (_esc(link) not in html or link not in text):
            raise ValueError("the link is missing from the rendered email")
        return RenderedEmail(_one_line(subject), html, text, cfg.brand.logo)
    try:
        return once(config)
    except Exception:
        logger.exception("email %s: the customised template failed; sending the shipped one", key)
        # The detail setting is a privacy choice, not styling: keep it.
        shipped = default_config()
        level = getattr(config.brand, "content_level", "minimal")
        return once(replace(shipped, brand=replace(shipped.brand, content_level=level)))


def _recipient(name: Optional[str], username: Optional[str]) -> dict[str, str]:
    # Anyone can register with "Act now: evil.example" as a name and someone
    # else's address; a name like that is not printed in our emails.
    if name and (len(name) > 80 or has_link(name)):
        name = None
    return {"recipient.name": (name or username or "there"), "recipient.username": username or ""}


def password_reset(config: EmailConfig, reset_url: str, *, username: str, name: Optional[str] = None) -> RenderedEmail:
    def build(t, brand):
        return t["subject"], Content(
            heading="Account", title="Reset your password", body=t["intro"], link=reset_url,
            link_label=t["button_label"], show_link=True,
            notes=(f"This link works once and expires in {RESET_EXPIRES_MINUTES} minutes. Resetting signs you out "
                   "everywhere and turns off two-factor authentication if you use it; set it up again afterwards.",
                   "If you didn't ask for this, ignore this email. Your password won't change.", t["closing"]))
    return _render(config, "password_reset", _recipient(name, username), build)


def security_notice(config: EmailConfig, event: str, *, username: str, name: Optional[str] = None) -> RenderedEmail:
    title, what = SECURITY_EVENTS[event]

    def build(t, brand):
        return t["subject"], Content(
            heading="Account security", title=title, body=f"{t['intro']}\n\n{what}",
            warning=f"If this wasn't you, your account may be compromised. {t['contact']}",
            notes=("If it was you, there's nothing to do.",))
    return _render(config, "account_security", {**_recipient(name, username), "event.title": title}, build)


def notification(config: EmailConfig, *, event_type: str, title: str, message: Optional[str], link: Optional[str],
                 username: str = "", name: Optional[str] = None, minimal: bool = False,
                 settings_link: Optional[str] = None) -> RenderedEmail:
    """``minimal``: say what kind of thing happened and nothing about which
    record, engagement or client."""
    heading = EVENT_HEADINGS.get(event_type, "Notification")
    title = _one_line(title.lstrip("⚡ "), 500)
    if minimal or config.brand.content_level == "minimal":
        title, message = heading, f"Sign in to {config.brand.product_name} to see the details."
    values = {**_recipient(name, username), "notification.title": title, "notification.message": message or "",
              "notification.event": heading}

    def build(t, brand):
        return t["subject"], Content(heading="Notification" if title == heading else heading, title=title,
                                     body=message or "", link=link, link_label=t["button_label"],
                                     reason=t["reason"], settings_link=settings_link)
    return _render(config, "notification", values, build)


def automation(config: EmailConfig, *, rule_name: str, subject: str, message: str, link: Optional[str],
               meta: tuple = ()) -> RenderedEmail:
    def build(t, brand):
        return subject, Content(heading="Automation", title=rule_name, body=message, link=link,
                                link_label=t["button_label"], meta=meta, reason=t["reason"])
    return _render(config, "automation", {"rule.name": rule_name}, build)


def smtp_test(config: EmailConfig, to_email: str) -> RenderedEmail:
    title = "Your email configuration is working"
    brand = config.brand
    html, text = layout(brand, Content(
        heading="Email test", title=title,
        body=f"This is a test message from {brand.product_name}. Notifications, automation emails and password "
             "resets will be delivered with these settings.",
        meta=(("Delivered to", to_email),), reason="Sent from Admin → Email by an administrator."))
    return RenderedEmail(_one_line(f"{brand.product_name}: Email test"), html, text, brand.logo)


def sample(config: EmailConfig, key: str, site_url: str) -> RenderedEmail:
    """A type with example values, for the preview and the test send. The
    reset link is a dummy that can't reset anything."""
    ex = {k: v[1] for k, v in VARIABLES.items()}
    who = {"username": ex["recipient.username"], "name": ex["recipient.name"]}
    if key == "password_reset":
        return password_reset(config, f"{site_url}/reset-password?token=example", **who)
    if key == "account_security":
        return security_notice(config, "password_changed", **who)
    if key == "notification":
        return notification(config, event_type="finding_created", title=ex["notification.title"],
                            message=ex["notification.message"], link=f"{site_url}/findings",
                            settings_link=f"{site_url}/profile?tab=notifications", **who)
    minimal = config.brand.content_level == "minimal"
    return automation(config, rule_name=ex["rule.name"], subject=f"Automation: {ex['rule.name']}",
                      message="Sign in to see the details." if minimal
                      else "Severity changed from HIGH to CRITICAL.",
                      link=f"{site_url}/findings",
                      meta=() if minimal else (("Trigger", "finding updated"), ("Record", "SQL injection in login form")))


# ── detail level ────────────────────────────────────────────────────────────

async def must_be_minimal(db, engagement_id: Optional[str]) -> bool:
    """An engagement that uses classification markings never has its content
    emailed, whatever the site setting. True as well when that can't be told
    (the engagement is gone, or the lookup failed)."""
    if not engagement_id:
        return False
    from models.engagement import Engagement
    try:
        row = (await db.execute(select(
            Engagement.marking_profile_id, Engagement.default_classification_level,
            Engagement.ceiling_classification_level).where(Engagement.id == engagement_id))).first()
    except Exception:
        logger.warning("email: couldn't check markings for %s; leaving the details out", engagement_id, exc_info=True)
        return True
    return row is None or any(row)


# ── the logo ────────────────────────────────────────────────────────────────

def clean_logo(data: bytes) -> str:
    """An uploaded logo as the base64 PNG that is stored: decoded, bounded
    and re-encoded, so nothing but pixels survives. ValueError says why not."""
    from PIL import Image, UnidentifiedImageError
    if not data.startswith((b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff")):
        raise ValueError("The logo must be a PNG or JPEG image.")
    try:
        with Image.open(io.BytesIO(data), formats=("PNG", "JPEG")) as im:
            if getattr(im, "n_frames", 1) > 1:
                raise ValueError("Animated images can't be used.")
            if max(im.size) > 2000:
                raise ValueError("The logo is too large: at most 2000 pixels on a side.")
            im.load()
            im = im.convert("RGBA")
    except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError) as exc:
        raise ValueError("That image couldn't be read.") from exc
    im.thumbnail(_LOGO_BOX)
    for attempt in (im, im.quantize(colors=256, method=Image.Quantize.FASTOCTREE)):
        out = io.BytesIO()
        attempt.save(out, "PNG", optimize=True)
        if out.tell() <= LOGO_STORED_MAX:
            return base64.b64encode(out.getvalue()).decode()
    raise ValueError("The logo has too much detail for an email; use a simpler or smaller one.")
