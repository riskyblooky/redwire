"""A request schema must not accept a string longer than the column that
stores it: the excess used to reach the database and come back as a
generic error instead of a field-level 422.

The test walks every request schema in ``schemas/`` (not responses), pairs it
with the SQLAlchemy model it writes to, and checks each ``str`` field against
the same-named ``String(n)`` column. ``Text`` columns are unbounded and fine.

Every request schema must be classified, either matched to a model (by
``EXPLICIT_MODEL`` or by the name heuristic) or listed in ``NO_MODEL`` with a
reason. A new schema that matches nothing fails ``test_every_request_schema_is_classified``
instead of silently passing.
"""

from __future__ import annotations

import importlib
import inspect
import pkgutil
import re
import types
import typing

import pytest
import sqlalchemy as sa
from pydantic import BaseModel

import models  # noqa: F401  (registers every mapper)
import schemas
from database import Base

# Schema class name -> model class name, where the name heuristic can't find it.
EXPLICIT_MODEL = {
    # The walk-through's note lands on a verification (or a link: same limit).
    "ReviewRecord": "FindingVerification",
    "ReportJobFileSave": "EngagementReport",
    "AdminUserCreate": "User",
    # Theme v2 choices and the editor's unsaved values (derive / preview).
    "ThemeV2Fields": "ReportTheme",
    "ThemePreviewRequest": "ReportTheme",
    # An unsaved block for the block preview: a layout section's values.
    "BlockPreviewBlock": "ReportSection",
    "FindingTemplateTransfer": "FindingTemplate",
    "TestCaseTemplateTransfer": "TestCaseTemplate",
    "RunbookTransfer": "Runbook",
    "UserLogin": "User",
    "ApiTokenAdminCreate": "ApiToken",
    "AttackerCreate": "AttackerNode",
    "AttackerUpdate": "AttackerNode",
    "AttackerEdgeCreate": "AttackerNodeEdge",
    "AutomationCreate": "AutomationRule",
    "AutomationUpdate": "AutomationRule",
    "FeedTokenUpdate": "CalendarFeedToken",
    "ChainLinkNoteUpdate": "ChainLink",
    "GraphLayoutCreate": "AttackGraphLayout",
    "GraphLayoutUpdate": "AttackGraphLayout",
    "WidgetCreate": "DashboardWidget",
    "WidgetUpdate": "DashboardWidget",
    "HeartbeatBody": "ActivityPing",
    "InfraDomainBulkAdd": "InfraDomain",
    "SprayCommitRequest": "SprayCampaign",
    "SprayResultPreview": "SprayResult",
    "TemplateRejectRequest": "FindingTemplate",  # review_note is Text on all three template tables
    "UsageEvent": "UsageDaily",
    "EngagementReportMark": "EngagementReport",
    "EngagementReportIssue": "EngagementReport",
}

# Request schemas that don't write a row of their own (or write JSON / key-value
# rows), so there is no column to compare against.
NO_MODEL = {
    "FindingHistorySettingsUpdate": "AuthSetting key/value (scope enum), no column limits",
    "AdminUserBulkAction": "bulk action over user ids, not persisted",
    "TagMerge": "merge target id only, not persisted",
    "TemplateExportRequest": "template export filters, not persisted",
    "TemplateVariablesResolve": "template text to resolve for a preview / apply, not persisted",
    "TemplateTransferDocument": "template import envelope; its templates are matched below",
    "RunbookItemTransfer": "runbook step naming its test case by title; stored as an id",
    "AiSettingsUpdate": "stored as key/value rows in ai_settings",
    "AiPromptUpdate": "an AI prompt override, stored as a key/value row in ai_settings",
    "ActionSchema": "automation action, stored inside a JSON column",
    "AutomationTestRequest": "automation dry run, not persisted",
    "ConditionSchema": "automation condition, stored inside a JSON column",
    "ChatMessage": "AI chat, not persisted",
    "ChatRequest": "AI chat, not persisted",
    "DraftRequest": "AI draft, returns text only",
    "CheckPasswordRequest": "wordlist lookup, not persisted",
    "ClientAccessGrant": "user id only",
    "CommitRequest": "import commit envelope",
    "DashboardLayoutUpdate": "layout JSON",
    "PinnedItem": "sidebar pin, stored inside users.ui_preferences (JSON)",
    "UiPreferencesUpdate": "users.ui_preferences JSON",
    "PinRef": "a pin by (kind, key), inside users.ui_preferences (JSON)",
    "PinRemoveOp": "pin edit applied to users.ui_preferences (JSON)",
    "PinRelabelOp": "pin edit applied to users.ui_preferences (JSON)",
    "PinMoveOp": "pin edit applied to users.ui_preferences (JSON)",
    "EmailBrandingUpdate": "site setting JSON",
    "EmailTextUpdate": "site setting JSON",
    "EmailPreviewRequest": "preview, not persisted",
    "EvaluateRequest": "scoring evaluation, not persisted",
    "ForceChangePasswordRequest": "password, stored hashed",
    "ForgotPasswordRequest": "lookup by email",
    "InfraBulkAction": "bulk action envelope (ids, action, status)",
    "InfraLinkRequest": "link envelope",
    "InfraSettingsUpdate": "site setting",
    "InfraVaultAccessGrant": "user id only",
    "IntelLinkRequest": "link envelope",
    "IntelSettingsUpdate": "site setting",
    "IntelItemFilter": "list filter, not persisted",
    "LdapSettings": "stored as JSON in auth_settings",
    "LdapTestRequest": "connection test, not persisted",
    "LookupHashRequest": "wordlist lookup, not persisted",
    "MarkingLevel": "stored inside marking_profiles.levels JSON",
    "McpCallToolRequest": "tool call, not persisted",
    "PageReminderSettingsUpdate": "site setting JSON",
    "PageReminderUpdate": "site setting JSON",
    "PeerReviewConfigUpdate": "site setting",
    "ReportReviewConfigUpdate": "site setting",
    "PluginSettingsUpdate": "settings dict",
    "QueryFilter": "query preview, not persisted",
    "QueryPreviewRequest": "query preview, not persisted",
    "RecoveryCodesRegenerateRequest": "password + TOTP check",
    "ReportConfiguration": "report request, not persisted",
    "ReportJobRequest": "render job request (a report request plus a bundle), kept in Redis, not a table",
    "ReportJobItem": "one file of a render job bundle, kept in Redis, not a table",
    "ReportPreflightRequest": "report pre-flight request, not persisted",
    "BlockPreviewRequest": "block preview request, not persisted (the block is BlockPreviewBlock)",
    "LayoutSettings": "layout settings JSON (report_layouts.settings)",
    "ResetPasswordRequest": "token + password, stored hashed",
    "RetentionUpdate": "site setting",
    "RunbookApply": "apply envelope",
    "SamlSettings": "stored as JSON in auth_settings",
    "ScoringPolicyUpdate": "site setting",
    "SmtpSettings": "stored as JSON in auth_settings",
    "SmtpTestRequest": "connection test, not persisted",
    "SplashSettings": "stored as JSON in auth_settings",
    "StatsScopeModeUpdate": "site setting",
    "StatsPageLayoutUpdate": "layout JSON",
    "TemplateStatusDisplay": "site setting JSON",
    "TemplateWorkflowUpdate": "site setting JSON",
    "ThreadAnchor": "stored in threads.anchor_* columns (prefixed names; caps match them)",
    "TokenRefresh": "token check, not persisted",
    "TotpDisableRequest": "password + TOTP check",
    "TotpSetupRequest": "password check",
    "TotpVerifyRequest": "TOTP check",
    "TwoFactorVerifyRequest": "TOTP check",
    "UsageSettingsUpdate": "site setting",
    "UserPasswordUpdate": "password, stored hashed",
    # Server-built import previews (responses). The commit re-parses the
    # upload, so these never reach a column from the client.
    "PreviewAsset": "server-built import preview",
    "PreviewFinding": "server-built import preview",
    "PreviewPort": "server-built import preview",
    "SprayImportPreview": "server-built spray preview",
}

# (schema, field) pairs that look too long for their column but never reach it.
NOT_STORED = {
    ("RegistrationCodeCreate", "code"): "ignored; the server generates the code (GHSA-gc2q-wm5m-59xm)",
    ("ApiTokenCreate", "permission"): 'pattern="^(ro|rw)$"',
    ("ApiTokenAdminCreate", "permission"): 'pattern="^(ro|rw)$"',
}

_REQUEST_SUFFIX = re.compile(r"(Create|Update|Base)$")


def _request_schemas() -> dict[str, type[BaseModel]]:
    """Every request-shaped schema: a Create/Update/Base model, or any other
    non-response model that caps a string with ``max_length``."""
    found: dict[str, type[BaseModel]] = {}
    for info in pkgutil.iter_modules(schemas.__path__):
        mod = importlib.import_module(f"schemas.{info.name}")
        for name, cls in inspect.getmembers(mod, inspect.isclass):
            if not issubclass(cls, BaseModel) or cls.__module__ != mod.__name__:
                continue
            if name.endswith("Response"):
                continue
            if _REQUEST_SUFFIX.search(name) or any(
                _is_str(f.annotation) and _max_length(f) is not None
                for f in cls.model_fields.values()
            ):
                found[name] = cls
    return found


def _models() -> dict[str, type]:
    return {m.class_.__name__: m.class_ for m in Base.registry.mappers}


def _model_for(schema_name: str, registry: dict[str, type]) -> type | None:
    if schema_name in EXPLICIT_MODEL:
        return registry[EXPLICIT_MODEL[schema_name]]
    stem = _REQUEST_SUFFIX.sub("", schema_name)
    for candidate in (stem, f"{stem}Def"):
        if candidate in registry:
            return registry[candidate]
    return None


def _is_str(annotation) -> bool:
    origin = typing.get_origin(annotation)
    if origin is typing.Annotated:
        return _is_str(typing.get_args(annotation)[0])
    if origin in (typing.Union, types.UnionType):
        return any(_is_str(a) for a in typing.get_args(annotation) if a is not type(None))
    return annotation is str


def _max_length(field):
    for m in field.metadata:
        if getattr(m, "max_length", None) is not None:
            return m.max_length
    return None


def _string_length(model, column_name: str) -> int | None:
    """Length of a bounded ``String(n)`` column, else None (Text, Enum, JSON, absent)."""
    col = model.__table__.columns.get(column_name)
    if col is None:
        return None
    t = col.type
    if isinstance(t, sa.Enum) or not isinstance(t, sa.String):
        return None
    return t.length


REQUEST_SCHEMAS = _request_schemas()
MODELS = _models()
MATCHED = {
    name: model
    for name, cls in sorted(REQUEST_SCHEMAS.items())
    if (model := _model_for(name, MODELS)) is not None
}


def test_every_request_schema_is_classified():
    unmatched = sorted(n for n in REQUEST_SCHEMAS if n not in MATCHED and n not in NO_MODEL)
    assert not unmatched, f"map these to a model (EXPLICIT_MODEL) or list them in NO_MODEL: {unmatched}"
    both = sorted(n for n in MATCHED if n in NO_MODEL)
    assert not both, f"listed in NO_MODEL but also matched a model: {both}"
    stale = sorted(n for n in list(EXPLICIT_MODEL) + list(NO_MODEL) if n not in REQUEST_SCHEMAS)
    assert not stale, f"no longer a request schema, drop from the maps: {stale}"
    # Guard against the walk itself silently finding nothing.
    assert len(MATCHED) >= 80, sorted(MATCHED)
    print(f"\n{len(MATCHED)} request schemas matched to models:")
    for name, model in MATCHED.items():
        print(f"  {name} -> {model.__name__}")


@pytest.mark.parametrize("schema_name", sorted(MATCHED))
def test_schema_fits_column(schema_name):
    schema = REQUEST_SCHEMAS[schema_name]
    model = MATCHED[schema_name]
    too_long = []
    for field_name, field in schema.model_fields.items():
        if not _is_str(field.annotation) or (schema_name, field_name) in NOT_STORED:
            continue
        col = _string_length(model, field_name)
        if col is None:
            continue
        limit = _max_length(field)
        if limit is None or limit > col:
            too_long.append((field_name, limit, col))
    assert not too_long, f"{schema_name} -> {model.__name__}: (field, max_length, column) {too_long}"
