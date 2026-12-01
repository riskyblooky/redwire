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
