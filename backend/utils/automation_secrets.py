"""Webhook secrets in automation actions: masking for API responses and
restoring on save.

A webhook action's URL is a credential (Slack / Teams / Discord put the
token in the path) and its header values may be API keys, so responses
show only ``scheme://host/••••`` and ``••••`` per header value. The editor
sends the masked values back unchanged when the user didn't retype them;
:func:`restore_webhook_secrets` swaps them for the stored ones. A masked
value with nothing stored behind it is refused, never saved.
"""

from __future__ import annotations

import copy
from typing import Any, Optional
from urllib.parse import urlsplit

from utils.secret_mask import MASK  # noqa: F401  (re-exported)


def is_masked(value: Any) -> bool:
    return isinstance(value, str) and MASK in value


def mask_url(url: Optional[str]) -> Optional[str]:
    if not url:
        return url
    parts = urlsplit(url)
    host = parts.hostname or ""
    if parts.port:
        host = f"{host}:{parts.port}"
    if not parts.scheme or not host:
        return MASK
    return f"{parts.scheme}://{host}/{MASK}"


def mask_actions(actions: Optional[list]) -> list:
    out = []
    for a in actions or []:
        if isinstance(a, dict) and a.get("type") == "webhook":
            a = copy.deepcopy(a)
            if a.get("url"):
                a["url"] = mask_url(a["url"])
            if isinstance(a.get("headers"), dict):
                a["headers"] = {k: MASK for k in a["headers"]}
        out.append(a)
    return out


def has_webhook_secrets(actions: Optional[list]) -> bool:
    return any(isinstance(a, dict) and a.get("type") == "webhook" and a.get("url")
               for a in actions or [])


class MaskedSecretError(ValueError):
    pass


def restore_webhook_secrets(actions: list[dict], stored: Optional[list]) -> list[dict]:
    """Replace masked webhook URLs / header values in ``actions`` with the
    stored ones. The action at the same position is tried first (the usual
    case: an unchanged action), then any stored webhook whose masked URL
    matches (actions reordered). Raises MaskedSecretError when a masked
    value has no stored counterpart."""
    hooks = [a for a in stored or [] if isinstance(a, dict) and a.get("type") == "webhook"]
    out = []
    for i, a in enumerate(actions):
        if a.get("type") != "webhook":
            out.append(a)
            continue
        a = dict(a)
        same = stored[i] if stored and i < len(stored) and stored[i] in hooks else None
        source = same
        if is_masked(a.get("url")):
            candidates = ([same] if same else []) + [h for h in hooks if h is not same]
            source = next((h for h in candidates if mask_url(h.get("url")) == a["url"]), None)
            if source is None:
                raise MaskedSecretError(
                    f"Action {i + 1}: the webhook URL is masked and doesn't match a saved one; "
                    "enter the full URL.")
            a["url"] = source["url"]
        headers = a.get("headers")
        if isinstance(headers, dict) and any(is_masked(v) for v in headers.values()):
            saved = (source or {}).get("headers") or {}
            restored = {}
            for k, v in headers.items():
                if is_masked(v):
                    if k not in saved:
                        raise MaskedSecretError(
                            f"Action {i + 1}: header {k!r} is masked and has no saved value; "
                            "enter the value.")
                    v = saved[k]
                restored[k] = v
            a["headers"] = restored
        out.append(a)
    return out
