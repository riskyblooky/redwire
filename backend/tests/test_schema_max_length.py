"""Regression: every inbound Pydantic string field declares ``max_length``.

The bound prevents the latent multi-MB-DoS surface the v1.2.0 disclosure
batch surfaced (GHSA-82jh-8f6p-vgx9, GHSA-8r3m-6x57-pg97). The cap stops a
client from posting an unbounded body before the route ever runs.

This test walks every Pydantic model in ``schemas/`` and the inline models
in routers, and asserts each ``str`` / ``Optional[str]`` field on a request
body shape has ``max_length`` declared. Response-only shapes are exempt
because they are deserialised from the database, not from a request body.

If a new request body adds a string field without a cap, the test fails
with a list of offending ``Model.field`` paths so the regression is fixed
at the schema layer, not by adding case-by-case bounds in handlers.
"""

from __future__ import annotations
import importlib
import pkgutil
import pytest
from typing import Iterable, get_args, get_origin, Union
from pydantic import BaseModel
from tests.factories import _make_engagement


# Models whose names match one of these substrings are treated as response-
# only and skipped. Response shapes deserialise DB rows that pre-date the
# cap discipline, so requiring a max_length here would risk breaking reads
# of existing data without any DoS-reduction benefit.
_RESPONSE_NAME_FRAGMENTS = (
    "Response",
    "Summary",
    "Detail",
    "Preview",
    "TreeNode",
    "ImportResult",
    "AccessGrant",
    "PermissionInfo",
    "PermissionCategoryResponse",
    "EngagementPhaseResponse",
    "EngagementCompareResponse",
    "ClientStatsResponse",
    "FocusFitSkill",
    "FocusFitMatch",
    "EngagementFocusFit",
    "UserFocusSummary",
    "UserSkillResponse",
    "EngagementSkillResponse",
    "SectionType",
    "ReportFormat",
    "AssetPort",  # response-only port shapes; create/update aliases below.
    "AuthProvidersResponse",
    "AuthSettingsResponse",
    "Token",  # JWT response payloads
    "TotpSetupResponse",
    "TotpSetupRequest",
    "TotpVerifyRequest",
    "TotpDisableRequest",
    "WidgetStatusItem",
    "WordlistStatusItem",
    "WordlistStatusResponse",
    "CheckPasswordResponse",
    "LookupHashResponse",
    "NotificationResponse",
    "NotificationPreferenceResponse",
    "PluginToggle",
    "EngagementAssignmentResponse",
    "EngagementAssignmentCreate",  # UUID + UUID only
    "LayoutItem",
    "LayoutUpdate",
    "ReorderItem",
    "ClientReorderRequest",
    "SuggestRequest",  # list of UUIDs only
    "GroupPermissionsUpdate",  # list of permission keys only
    "EngagementRolePermissionsUpdate",
    "PluginSettingsUpdate",  # wrapper around list
    "TemplateApproveRequest",  # only a datetime
    "EngagementSkillSet",  # ints + UUID
    "UserSkillSet",  # ints + UUID
    "MarkingProfileResponse",
    # Nested response refs used only inside larger response shapes.
    "LinkedResourceRef",
    "LinkedVaultRef",
    "LinkedCleanupRef",
    "LinkedEntitySummary",
    # Attack-chain / anchored-thread / scoring-policy response shapes.
    "ChainLinkResponse",
    "ChainNeighbor",
    "ChainNodeRef",
    "ThreadAnchorResponse",
    "ScoringPolicyModelInfo",
)

# Specific fields that are intentionally bounded by validator instead of
# max_length (e.g. NFKC-normalised username), or which validate via
# Pydantic types like EmailStr that already enforce length. Keyed by
# ``ModelName.field_name``.
_FIELD_EXEMPT = {
    # UserBase.username goes through normalize_username() which enforces
    # the 2-50 char ASCII allowlist via regex; max_length is also set.
    # No exempt entries currently — every field that should be capped is.
}


def _is_response_only(name: str) -> bool:
    return any(frag in name for frag in _RESPONSE_NAME_FRAGMENTS)


def _str_field_paths(model: type[BaseModel]) -> Iterable[str]:
    """Yield ``Model.field`` paths for every string field on the model
    that is *not* explicitly bounded by ``max_length`` (and is not in the
    exempt list)."""
    for field_name, field in model.model_fields.items():
        annotation = field.annotation
        if _annotation_is_str(annotation):
            if f"{model.__name__}.{field_name}" in _FIELD_EXEMPT:
                continue
            if not _has_max_length(field):
                yield f"{model.__name__}.{field_name}"


def _annotation_is_str(annotation) -> bool:
    """True if the annotation is ``str`` or ``Optional[str]`` (but not
    enum-typed-as-str)."""
    if annotation is str:
        return True
    origin = get_origin(annotation)
    if origin is Union:
        args = [a for a in get_args(annotation) if a is not type(None)]
        if len(args) == 1 and args[0] is str:
            return True
    return False


def _has_max_length(field) -> bool:
    """True if the field's metadata declares a positive ``max_length``."""
    if field.metadata:
        for meta in field.metadata:
            if getattr(meta, "max_length", None):
                return True
    return False


def _iter_request_models():
    """Walk schemas/; yield ``(module_name, model_class)`` for each model."""
    import schemas  # noqa: F401  -- importing to populate the package
    for mod in pkgutil.iter_modules(schemas.__path__, prefix="schemas."):
        if mod.name.endswith("._field_limits"):
            continue
        module = importlib.import_module(mod.name)
        yield from _models_in_module(module)


def test_routers_define_no_models():
    """Request and response models live in ``schemas/``; a router imports
    them (the max_length scan above covers ``schemas/`` only)."""
    import routers
    bad = []
    for mod in pkgutil.iter_modules(routers.__path__):
        module = importlib.import_module(f"routers.{mod.name}")
        bad += [f"{name}.{model.__name__}" for name, model in _models_in_module(module)]
    assert not bad, bad


def _models_in_module(module):
    for attr_name in dir(module):
        obj = getattr(module, attr_name)
        if (
            isinstance(obj, type)
            and issubclass(obj, BaseModel)
            and obj is not BaseModel
            and obj.__module__ == module.__name__
        ):
            yield module.__name__, obj


def test_every_request_str_field_has_max_length():
    """Every str / Optional[str] field on a request body shape declares
    ``max_length``. Response-only shapes are excluded by name (see
    ``_RESPONSE_NAME_FRAGMENTS``)."""
    from schemas.base import ResponseModel
    offenders: list[str] = []
    for module_name, model in _iter_request_models():
        if _is_response_only(model.__name__) or issubclass(model, ResponseModel):
            continue
        offenders.extend(
            f"{module_name}::{path}" for path in _str_field_paths(model)
        )

    if offenders:
        pretty = "\n  ".join(sorted(offenders))
        pytest.fail(
            "Pydantic string fields missing max_length "
            "(GHSA-82jh / GHSA-8r3m hardening discipline):\n  " + pretty
        )


async def test_note_title_cap_matches_the_column(client, db_session, make_user, authenticate_as):
    eng = await _make_engagement(db_session)
    authenticate_as(await make_user(role="admin"))
    r = await client.post(f"/engagements/{eng.id}/notes", json={"title": "x" * 256})
    assert r.status_code == 422, r.text
    r = await client.post(f"/engagements/{eng.id}/notes", json={"title": "x" * 255})
    assert r.status_code == 201, r.text
    assert (await client.put(f"/notes/{r.json()['id']}", json={"title": "y" * 256})).status_code == 422
