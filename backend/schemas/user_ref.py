"""The acting user on a response, one shape everywhere.

A record names a user by role (``created_by``, ``changed_by``, ``reviewer``,
...) as four flat fields: the id under the role name, then
``<role>_username``, ``<role>_full_name`` and ``<role>_profile_photo``. The
frontend shows ``full_name or username`` and the photo, whatever the role.
"""

from __future__ import annotations

from typing import Any, Optional


def user_ref(role: str, user: Any, user_id: Optional[str] = None) -> dict:
    """The four fields for ``role``. ``user`` may be None (deleted user, or
    none recorded): the id is kept and the name fields are None."""
    return {
        role: getattr(user, "id", None) or user_id,
        f"{role}_username": getattr(user, "username", None),
        f"{role}_full_name": getattr(user, "full_name", None),
        f"{role}_profile_photo": getattr(user, "profile_photo", None),
    }


_MIXINS: dict = {}


def UserRef(role: str):
    """A Pydantic mixin declaring ``role`` and its three ``role_*`` fields
    (all optional: the user may have been deleted). Cached per role, so two
    response classes using the same role share one base."""
    from pydantic import create_model
    if role not in _MIXINS:
        name = "".join(p.capitalize() for p in role.split("_")) + "Ref"
        _MIXINS[role] = create_model(name, **{
            role: (Optional[str], None),
            f"{role}_username": (Optional[str], None),
            f"{role}_full_name": (Optional[str], None),
            f"{role}_profile_photo": (Optional[str], None),
        })
    return _MIXINS[role]
