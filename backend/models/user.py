from sqlalchemy import Column, String, DateTime, Boolean, Enum as SQLEnum, ForeignKey, Integer, JSON
from sqlalchemy.orm import relationship
from database import Base
from models.associations import EngagementAssignment
from models.group import user_groups

from datetime import datetime
import uuid
import enum
from typing import Optional

class UserRole(str, enum.Enum):
    ADMIN = "admin"
    READ_ONLY_ADMIN = "read_only_admin"
    TEAM_LEAD = "team_lead"
    OPERATOR = "operator"
    READ_ONLY = "read_only"

class User(Base):
    __tablename__ = "users"

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    username = Column(String(50), unique=True, nullable=False, index=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    hashed_password = Column(String(255), nullable=False)
    full_name = Column(String(255))
    profile_photo = Column(String(255), nullable=True)
    role = Column(SQLEnum(UserRole), nullable=False, default=UserRole.OPERATOR)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False)
    last_login = Column(DateTime)
    last_active = Column(DateTime, default=datetime.utcnow)
    # Highest release whose "What's New" notes this user has seen. Null until the
    # first check (then set to current, so existing users aren't shown historical
    # notes on first rollout).
    last_seen_version = Column(String(20), nullable=True)
    must_change_password = Column(Boolean, default=False, nullable=False, server_default="false")
    registration_code_id = Column(String, ForeignKey("registration_codes.id", ondelete="SET NULL"), nullable=True)

    # Two-Factor Authentication
    # Fernet ciphertext (auth/crypto.py), tagged for the key-rotation map.
    # Read and write the seed through ``totp_secret_plain``; the column itself
    # stays ciphertext, so ``user.totp_secret`` being set still means "has a
    # seed" even when it can't be decrypted (callers then fail closed).
    totp_secret = Column(String(256), nullable=True, info={"encrypted": "totp"})
    totp_enabled = Column(Boolean, default=False, nullable=False)
    totp_verified_at = Column(DateTime, nullable=True)
    # Last TOTP time-step the user has successfully consumed. The verifier
    # refuses any code whose matched step is <= this value, so a captured
    # code cannot be replayed within its valid_window. GHSA-xqfh-2j9p-vmff.
    totp_last_timestep = Column(Integer, nullable=True)

    # Authentication provider: 'local', 'ldap', or 'saml'
    auth_provider = Column(String(16), default="local", nullable=False, server_default="local")

    # IdP-stable identifier for SAML users (the NameID, optionally
    # qualified). Matched first at /auth/saml/acs so an IdP-side email
    # rotation no longer orphans the RedWire row. NULL on local/LDAP
    # users — UNIQUE allows multiple NULLs in Postgres.
    # GHSA-68hx-hggg-vrr2 follow-up.
    saml_subject = Column(String(512), nullable=True, unique=True, index=True)

    # Dashboard customization
    dashboard_layout = Column(JSON, nullable=True)  # User's widget layout

    # Per-user UI preferences that follow the user across browsers:
    # sidebar pins and the setup-checklist dismissal. Shape and limits in
    # schemas/ui_preferences.py; GET/PUT /users/me/preferences.
    ui_preferences = Column(JSON, nullable=True)

    # Accent color: one of 'purple' (default), 'crimson', 'teal', 'emerald', 'amber'
    theme_preference = Column(String(32), nullable=False, default="purple", server_default="purple")

    # Surface palette: one of 'aurora' (default), 'operator', 'half-dark', 'light'
    theme_palette = Column(String(32), nullable=False, default="aurora", server_default="aurora")

    # Optional custom accent — hex like "#a855f7". Only applied when
    # theme_preference == "custom".
    theme_accent_custom = Column(String(7), nullable=True)

    # Relationships
    recovery_codes = relationship(
        "RecoveryCode",
        back_populates="user",
        cascade="all, delete-orphan",
        lazy="raise",
        passive_deletes=True,
    )

    # recovery_codes_remaining (un-consumed 2FA recovery codes, surfaced
    # through UserResponse so the settings UI can warn at low count;
    # GHSA-vm6w-9wm5-q367 follow-up) is a column_property defined at the
    # bottom of models/recovery_code.py: a count subquery on the user row,
    # instead of loading every code on every authenticated request.
    # passive_deletes: every FK to users has ON DELETE CASCADE / SET NULL, so
    # deleting a user leaves the children to the database instead of loading
    # all of them (every finding they ever wrote...) to null or delete one by one.
    findings = relationship("Finding", back_populates="created_by_user", foreign_keys="Finding.created_by",
                            passive_deletes=True, lazy="raise")
    created_engagements = relationship("Engagement", back_populates="created_by_user",
                                       foreign_keys="Engagement.created_by", passive_deletes=True, lazy="raise")
    assignment_details = relationship("EngagementAssignment", back_populates="user", cascade="all, delete-orphan",
                                      passive_deletes=True, lazy="raise")
    assigned_engagements = relationship(
        "Engagement", 
        secondary="engagement_assignments", 
        primaryjoin="User.id == EngagementAssignment.user_id",
        secondaryjoin="EngagementAssignment.engagement_id == Engagement.id",
        back_populates="assigned_users", 
        viewonly=True,
        lazy="raise",
    )
    groups = relationship("Group", secondary=user_groups, back_populates="users", passive_deletes=True, lazy="raise")
    calendar_events = relationship("CalendarEvent", back_populates="created_by_user",
                                   foreign_keys="CalendarEvent.created_by", passive_deletes=True, lazy="raise")
    registration_code = relationship("RegistrationCode", foreign_keys=[registration_code_id])
    client_access = relationship("ClientUserAccess", foreign_keys="ClientUserAccess.user_id",
                                 cascade="all, delete-orphan", passive_deletes=True, lazy="raise")
    skills = relationship("UserSkill", back_populates="user", cascade="all, delete-orphan", passive_deletes=True, lazy="raise")

    @property
    def totp_secret_plain(self) -> Optional[str]:
        """The decrypted TOTP seed: None when unset, and also None when the
        stored value doesn't decrypt under the current key, so a caller that
        sees ``totp_secret`` set but this None must refuse, not skip, the check."""
        if not self.totp_secret:
            return None
        from auth.crypto import decrypt_totp_secret
        return decrypt_totp_secret(self.totp_secret)

    @totp_secret_plain.setter
    def totp_secret_plain(self, value: Optional[str]) -> None:
        if not value:
            self.totp_secret = None
            return
        from auth.crypto import encrypt_totp_secret
        self.totp_secret = encrypt_totp_secret(value)

