"""Response models for /automations."""

from __future__ import annotations

from typing import Annotated, Any, Optional

from schemas.base import ResponseModel, Timestamp
from models.user import UserRole
from pydantic import BaseModel
from pydantic import Field
from pydantic import field_validator, model_validator
from schemas._field_limits import (
    DESCRIPTION,
    EMAIL,
    ENUM_STR,
    EVENT_TYPE,
    ID_LIST,
    IDENTIFIER,
    IdStr,
    LONG_TEXT,
    MESSAGE,
    NAME,
    RECIPIENT_LIST,
    TITLE,
    URL,
    UUID_FIELD,
)
from typing import List
from utils.automation_secrets import MASK
from utils.ssrf import OutboundURLError
from utils.ssrf import validate_outbound_url_sync
import re


class AutomationRuleResponse(ResponseModel):
    """``conditions`` / ``actions`` are the stored JSON (shaped like the
    request's ConditionSchema / ActionSchema; older rows may carry retired
    keys). ``is_personal``: owned by ``owner_user_id``, notifies only them."""
    id: str
    name: str
    description: Optional[str] = None
    trigger_type: str
    conditions: list[dict[str, Any]]
    actions: list[dict[str, Any]]
    is_enabled: bool
    created_by: Optional[str] = None
    engagement_id: Optional[str] = None
    owner_user_id: Optional[str] = None
    is_personal: bool
    # Trigger parameters, e.g. {"days": 7} for engagement_ending; None otherwise.
    trigger_config: Optional[dict[str, Any]] = None
    # The newest run log entry (automation_runs): SUCCESS / PARTIAL / FAILED /
    # SKIPPED. Filled in by the list and single-rule routes.
    last_run_status: Optional[str] = None
    last_run_at: Optional[Timestamp] = None
    created_at: Optional[Timestamp] = None
    updated_at: Optional[Timestamp] = None
    last_triggered_at: Optional[Timestamp] = None
    trigger_count: int
    # Who, by name (filled in by utils.user_refs for any route returning this).
    created_by_username: Optional[str] = None
    created_by_full_name: Optional[str] = None
    created_by_profile_photo: Optional[str] = None


class TriggerType(ResponseModel):
    value: str
    label: str
    icon: str
    fields: list[str]  # the event fields a condition may test
    params: list[str] = []  # rule-level trigger parameters (trigger_config keys), e.g. ["days"]
    scheduled: bool = False  # time-based: fired by the scheduler, not by an activity event


class TriggerTypes(ResponseModel):
    trigger_types: list[TriggerType]



_UUID_RE = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")


_EMAIL_RE = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]+$")


_VALID_ROLES = {r.value for r in UserRole}


def _email_domain_allowlist() -> Optional[set[str]]:
    """Read AUTOMATION_EMAIL_DOMAIN_ALLOWLIST. Empty/unset = no restriction
    (preserves current behaviour). When set, only addresses whose
    lower-cased domain matches an entry are allowed."""
    import config
    return config.email_domain_allowlist()


class ConditionSchema(BaseModel):
    field: str = Field(..., max_length=IDENTIFIER)
    operator: str = Field(..., max_length=ENUM_STR)  # equals, not_equals, contains, in
    value: str = Field(..., max_length=2048)

    @model_validator(mode="after")
    def _canonical_resource_type(self):
        # Deprecated alias: rules saved by old clients may still say
        # resource_type "vault"; activity rows carry "vault_item" now.
        if self.field == "resource_type":
            from models.discussion import canonical_resource_type_csv
            self.value = canonical_resource_type_csv(self.value)
        return self

    @field_validator("field")
    @classmethod
    def _validate_field_name(cls, v: str) -> str:
        """GHSA-cjgm-6cr5-j3x2: ``field`` flows into a regex compiled and
        executed against every matching activity event's ``details``
        change-summary. Constrain it to a dotted-identifier charset so a
        rule author can't smuggle regex metacharacters (ReDoS) or anchors
        (match-bypass) into that pattern. Sink-side ``re.escape`` is the
        runtime defense for any pre-existing rule that landed before this
        validator went live.
        """
        import re as _re
        if not _re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,63}", v):
            raise ValueError(
                "condition.field must be a dotted identifier "
                "(letters/digits/underscore/dot, 1-64 chars, no regex metacharacters)"
            )
        return v


class ActionSchema(BaseModel):
    type: str = Field(..., max_length=ENUM_STR)  # notify_users, notify_role, webhook, email, add_tags
    user_ids: Optional[List[IdStr]] = Field(None, max_length=ID_LIST)
    message: Optional[str] = Field(None, max_length=MESSAGE)
    role: Optional[str] = Field(None, max_length=ENUM_STR)
    url: Optional[str] = Field(None, max_length=URL)
    method: Optional[str] = Field("POST", max_length=8)
    headers: Optional[dict] = None
    body_template: Optional[str] = Field(None, max_length=LONG_TEXT)
    recipients: Optional[List[Annotated[str, Field(max_length=EMAIL)]]] = Field(None, max_length=RECIPIENT_LIST)
    subject: Optional[str] = Field(None, max_length=TITLE)
    # (No `body`: it was accepted and stored but never read — the email
    # action renders body_template. A client still sending it is ignored.)
    tag_ids: Optional[List[IdStr]] = Field(None, max_length=ID_LIST)

    @field_validator("url")
    @classmethod
    def _validate_url(cls, v: Optional[str]) -> Optional[str]:
        # SSRF guard (GHSA-7f74-569m-w73h): refuse to store a webhook URL that
        # points at a non-public address. Re-checked at fire time too.
        # A masked URL (utils/automation_secrets) is the editor echoing the
        # saved one back; the router swaps it for the stored value or refuses.
        if v and MASK not in v:
            try:
                validate_outbound_url_sync(v)
            except OutboundURLError as e:
                raise ValueError(str(e))
        return v

    @field_validator("user_ids", "tag_ids")
    @classmethod
    def _validate_id_shape(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        """Typo guard (GHSA-3ccf-qpj4-vpx8 follow-up): reject anything that
        isn't a UUID-shaped string. Existence-in-DB is checked separately at
        the route handler (Pydantic validators are sync, so a DB lookup
        belongs upstream of this). Recipient lists are intentionally not
        engagement-scoped — that's the documented feature, not a security
        boundary."""
        if v is None:
            return v
        for entry in v:
            if not isinstance(entry, str) or not _UUID_RE.match(entry):
                raise ValueError(f"not a UUID: {entry!r}")
        return v

    @field_validator("role")
    @classmethod
    def _validate_role(cls, v: Optional[str]) -> Optional[str]:
        """Reject role names that don't exist (catches `team-lead` /
        `TeamLead` / `lead` typos). GHSA-3ccf-qpj4-vpx8 follow-up."""
        if v is None:
            return v
        if v not in _VALID_ROLES:
            raise ValueError(
                f"unknown role {v!r}; must be one of {sorted(_VALID_ROLES)}"
            )
        return v

    @field_validator("recipients")
    @classmethod
    def _validate_recipients(cls, v: Optional[List[str]]) -> Optional[List[str]]:
        """Reject malformed email addresses up front, and reject any address
        whose domain isn't on AUTOMATION_EMAIL_DOMAIN_ALLOWLIST when that
        env var is set. The fire-time check in `_execute_email` still applies
        because the allowlist can tighten after a rule is saved."""
        if v is None:
            return v
        allowlist = _email_domain_allowlist()
        for addr in v:
            if not isinstance(addr, str) or not _EMAIL_RE.match(addr):
                raise ValueError(f"not a valid email address: {addr!r}")
            if allowlist is not None:
                domain = addr.rsplit("@", 1)[1].lower()
                if domain not in allowlist:
                    raise ValueError(
                        f"email domain {domain!r} not on "
                        f"AUTOMATION_EMAIL_DOMAIN_ALLOWLIST"
                    )
        return v


class TriggerConfig(BaseModel):
    """Parameters of a time-based trigger. ``days``: engagement_ending fires
    when the end date is this many days away or fewer (default 7)."""
    days: Optional[int] = Field(None, ge=0, le=365)


class AutomationCreate(BaseModel):
    name: str = Field(..., max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    trigger_type: str = Field(..., max_length=EVENT_TYPE)
    conditions: List[ConditionSchema] = []
    actions: List[ActionSchema] = []
    is_enabled: bool = True
    trigger_config: Optional[TriggerConfig] = None
    # GHSA-jvcx-44v2-gc9m: None = global rule (requires VIEW_ALL_ENGAGEMENTS);
    # a UUID scopes the rule to a single engagement (requires engagement_view
    # on that engagement). Enforced in the create handler.
    engagement_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    # Personal rule flag. When True, the rule is scoped to the requesting
    # user: owner_user_id is set to their id, actions are forced to
    # notify-self, and the engine only dispatches when the triggering event
    # was caused by the owner. AUTOMATION_CREATE is not required.
    is_personal: bool = False


class AutomationUpdate(BaseModel):
    name: Optional[str] = Field(None, max_length=NAME)
    description: Optional[str] = Field(None, max_length=DESCRIPTION)
    trigger_type: Optional[str] = Field(None, max_length=EVENT_TYPE)
    conditions: Optional[List[ConditionSchema]] = None
    actions: Optional[List[ActionSchema]] = None
    is_enabled: Optional[bool] = None
    trigger_config: Optional[TriggerConfig] = None


# ── run log / dry run ─────────────────────────────────────────────────

class AutomationActionResult(ResponseModel):
    index: int
    type: str
    status: str  # SUCCESS / FAILED / SKIPPED
    detail: str = ""  # HTTP status, error, recipient count; never a URL path, header or body


class AutomationRunResponse(ResponseModel):
    id: str
    rule_id: str
    trigger_type: str
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    resource_name: Optional[str] = None
    engagement_id: Optional[str] = None
    started_at: Timestamp
    finished_at: Optional[Timestamp] = None
    status: str  # SUCCESS / PARTIAL / FAILED / SKIPPED
    action_results: list[AutomationActionResult]


class AutomationRunLogEntry(AutomationRunResponse):
    """A run in the all-rules history: the run plus which rule fired."""
    rule_name: str
    rule_is_personal: bool = False


class AutomationTestRequest(BaseModel):
    """Dry run: ``event_id`` is one of GET /automations/{id}/test-events
    (an activity-log id, or "sched:<engagement>:<occurrence>" for a
    time-based trigger). None = the newest candidate event, or no event."""
    event_id: Optional[str] = Field(None, max_length=128)


class AutomationTestEvent(ResponseModel):
    id: str
    source: str  # activity / schedule
    action: str
    resource_type: Optional[str] = None
    resource_id: Optional[str] = None
    resource_name: Optional[str] = None
    engagement_id: Optional[str] = None
    details: Optional[str] = None
    created_at: Optional[Timestamp] = None


class AutomationTestEvents(ResponseModel):
    items: list[AutomationTestEvent]


class AutomationConditionResult(ResponseModel):
    field: Optional[str] = None
    operator: Optional[str] = None
    value: Optional[Any] = None
    actual: Optional[Any] = None
    matched: bool


class AutomationDryRunAction(ResponseModel):
    index: int
    type: str
    status: str  # WOULD_RUN / WOULD_SKIP / WOULD_FAIL / ERROR
    detail: str = ""
    # Resolved parameters: recipients, rendered message / subject / body,
    # masked webhook URL and header names (never values), tags to add.
    params: dict[str, Any]


class AutomationDryRunResponse(ResponseModel):
    rule_id: str
    dry_run: bool = True
    recorded: bool = False  # dry runs never write the run log
    event: Optional[AutomationTestEvent] = None
    context: dict[str, Any]
    conditions: list[AutomationConditionResult]
    would_fire: bool
    actions: list[AutomationDryRunAction]
