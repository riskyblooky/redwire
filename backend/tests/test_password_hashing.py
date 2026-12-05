"""Password hashing contract tests for ``auth/password.py``.

The module is a thin bcrypt wrapper (``get_password_hash`` /
``verify_password``). These tests pin the properties callers depend on:

  * a hash verifies against its own plaintext and nothing else,
  * every hash is uniquely salted (same password → different digests),
  * the digest is a real bcrypt ``$2b$`` string, and
  * the *actual* bcrypt truncation behaviour the wrapper inherits (bcrypt
    only considers the first 72 bytes) — documented so a future switch to a
    pre-hash or a length guard shows up as a failing test rather than a
    silent behaviour change.
"""

from __future__ import annotations
import pytest
from auth.password import get_password_hash, verify_password
from pydantic import ValidationError
from schemas.user import UserCreate, UserPasswordUpdate, _validate_password_bcrypt_safe

# TOTP + vault crypto want their env vars set at import; provide throwaway
# ones so schema/router imports don't blow up in the test process.


def test_hash_verifies_against_correct_password():
    h = get_password_hash("Sup3rSecret!pw")
    assert verify_password("Sup3rSecret!pw", h) is True


def test_hash_rejects_wrong_password():
    h = get_password_hash("correct horse battery staple")
    assert verify_password("wrong password", h) is False


def test_hash_is_not_plaintext():
    h = get_password_hash("plaintext-check")
    assert h != "plaintext-check"
    assert "plaintext-check" not in h


def test_two_hashes_of_same_password_differ():
    """Random per-hash salt: identical inputs must not produce identical
    digests (otherwise a hash collision would leak password equality)."""
    a = get_password_hash("same-password")
    b = get_password_hash("same-password")
    assert a != b
    # ...but both still verify.
    assert verify_password("same-password", a)
    assert verify_password("same-password", b)


def test_hash_has_bcrypt_structure():
    h = get_password_hash("structural")
    # bcrypt digests are $2b$<cost>$<22-char-salt><31-char-hash>.
    assert h.startswith("$2b$")
    assert len(h) == 60


def test_empty_password_round_trips():
    h = get_password_hash("")
    assert verify_password("", h) is True
    assert verify_password("x", h) is False


def test_unicode_password_round_trips():
    pw = "pÄsswörd–🔐"
    h = get_password_hash(pw)
    assert verify_password(pw, h) is True
    assert verify_password("password", h) is False


def test_bcrypt_truncates_at_72_bytes():
    """Documented inherited behaviour: bcrypt only mixes in the first 72
    bytes, so two passwords sharing a 72-byte prefix verify against the same
    hash. This is NOT a wrapper feature — it's the truncation the module does
    not guard against. If a future change adds a pre-hash, this flips.
    """
    base = "A" * 72
    h = get_password_hash(base)
    # Same first 72 bytes, different 73rd byte → still verifies.
    assert verify_password(base + "DIFFERENT-TAIL", h) is True
    assert verify_password(base, h) is True
    # A difference within the first 72 bytes is honoured.
    assert verify_password("B" + "A" * 71, h) is False


class TestPasswordByteLength:
    """Pin the byte-cap so a future refactor can't accidentally revert
    to the character-count check (which under-caps multi-byte
    passwords) or drop the validator entirely."""

    def test_short_password_accepted(self):
        assert _validate_password_bcrypt_safe("password123") == "password123"

    def test_exactly_72_bytes_accepted(self):
        pw = "a" * 72
        assert _validate_password_bcrypt_safe(pw) == pw

    def test_73_bytes_rejected(self):
        # One byte over the bcrypt limit — must reject with the
        # explanatory message so the user knows to shorten rather
        # than assume the password is being accepted-and-truncated
        # (the pre-fix behaviour).
        with pytest.raises(ValueError, match="72-byte limit"):
            _validate_password_bcrypt_safe("a" * 73)

    def test_multibyte_over_72_rejected(self):
        # 20 emoji × 4 bytes each = 80 bytes; well under 72 chars but
        # over the byte cap. The pre-fix state would bcrypt-truncate
        # this to whatever the first 72 bytes are — creating collision
        # opportunities across different plaintexts that share a
        # 72-byte prefix.
        pw = "🔑" * 20
        assert len(pw) == 20  # sanity
        assert len(pw.encode("utf-8")) > 72
        with pytest.raises(ValueError, match="72-byte limit"):
            _validate_password_bcrypt_safe(pw)

    def test_message_shows_actual_byte_count(self):
        pw = "🔑" * 20
        with pytest.raises(ValueError) as exc:
            _validate_password_bcrypt_safe(pw)
        # 20 emoji = 80 bytes. The error message must include the
        # actual count so the user can size their password
        # accordingly.
        assert "80" in str(exc.value)


class TestUserCreatePasswordBinding:
    """UserCreate.password gets the bcrypt-safe validator. Regression
    pin against a future edit dropping the binding."""

    def test_create_rejects_long_password(self):
        with pytest.raises(ValidationError):
            UserCreate(username="alice", email="a@example.com", password="a" * 100)

    def test_create_accepts_normal_password(self):
        u = UserCreate(username="alice", email="a@example.com", password="password123")
        assert u.password == "password123"

    def test_create_accepts_72_byte_password(self):
        pw = "a" * 72
        u = UserCreate(username="alice", email="a@example.com", password=pw)
        assert u.password == pw


class TestPasswordUpdateBindings:
    """new_password gets the validator; old_password does NOT (legacy
    users with long passwords must still be able to change them)."""

    def test_new_password_over_72_rejected(self):
        with pytest.raises(ValidationError):
            UserPasswordUpdate(old_password="anything", new_password="a" * 100)

    def test_old_password_over_72_accepted(self):
        # Regression pin — an operator whose pre-fix password is 100
        # bytes must still be able to submit it to VERIFY-then-change.
        # bcrypt truncation on verify is symmetric, so the flow works.
        upd = UserPasswordUpdate(old_password="a" * 100, new_password="new_password_123")
        assert upd.old_password == "a" * 100

    def test_new_password_normal_accepted(self):
        upd = UserPasswordUpdate(
            old_password="old_password", new_password="new_password_123",
        )
        assert upd.new_password == "new_password_123"
