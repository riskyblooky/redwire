"""Every path that stores an e-mail address canonicalises it the same way."""

from __future__ import annotations
import pytest
from pydantic import ValidationError


class TestEmailNormalizationParity:
    """Both admin-create and self-register must produce the same
    canonical email so uniqueness checks match under case variation."""

    def test_self_register_lowercases_email(self):
        from schemas.user import UserCreate
        u = UserCreate(username="alice", email="Foo@BAR.com", password="passw0rd")
        assert u.email == "foo@bar.com"

    def test_self_register_strips_email(self):
        from schemas.user import UserCreate
        u = UserCreate(username="alice", email="  foo@bar.com  ", password="passw0rd")
        assert u.email == "foo@bar.com"

    def test_admin_create_lowercases_email(self):
        from schemas.admin import AdminUserCreate
        u = AdminUserCreate(username="alice", email="Foo@BAR.com", password="passw0rd")
        assert u.email == "foo@bar.com"

    def test_admin_create_uses_emailstr_validation(self):
        from schemas.admin import AdminUserCreate
        with pytest.raises(ValidationError):
            AdminUserCreate(username="alice", email="not-an-email", password="passw0rd")
