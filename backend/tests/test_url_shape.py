"""URL rules every route follows:

- static segments are lowercase kebab-case nouns (no ``/list`` verb, no
  trailing slash, no repeated segment like ``/skills/skills``);
- an engagement-owned sub-resource hangs off ``/engagements/{engagement_id}``
  (never a singular ``/engagement/``);
- a route ending ``/download`` streams the file; a JSON pointer to it is
  ``/url``;
- a path parameter names its entity (``{vault_item_id}``, never a bare
  ``{item_id}``) and a collection always uses the same name for it.
"""

from __future__ import annotations

import re

from fastapi.routing import APIRoute
from starlette.responses import JSONResponse

from main import app

_KEBAB = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")


def _routes():
    return [r for r in app.routes if isinstance(r, APIRoute)
            and not any(str(t).startswith("plugin:") for t in (r.tags or []))]


def test_segments_are_kebab_nouns():
    bad = []
    for r in _routes():
        if r.path != "/" and r.path.endswith("/"):
            bad.append(f"{r.path}: trailing slash")
        segs = [s for s in r.path.strip("/").split("/") if s]
        for i, s in enumerate(segs):
            if s.startswith("{"):
                continue
            if not _KEBAB.match(s):
                bad.append(f"{r.path}: {s!r} is not kebab-case")
            if s == "list":
                bad.append(f"{r.path}: 'list' segment (GET the collection)")
            if s == "engagement":
                bad.append(f"{r.path}: singular 'engagement' (use /engagements/{{engagement_id}})")
            if i and segs[i - 1] == s:
                bad.append(f"{r.path}: repeated segment {s!r}")
    assert not bad, bad


def test_download_streams_and_url_points():
    bad = []
    for r in _routes():
        rc = getattr(r.response_class, "value", r.response_class)
        streams = isinstance(rc, type) and not issubclass(rc, JSONResponse) or bool(
            (r.responses or {}).get(200, {}).get("content"))
        if r.path.endswith("/download") and not streams:
            bad.append(f"{r.path}: /download answers JSON (name it /url)")
    assert not bad, bad


# Parameters that aren't an entity's id.
# status_key / result_key: finding statuses and detection results are
# addressed by their immutable key (what records store), not a surrogate id.
# prompt_key: an admin AI prompt, addressed by its fixed registry key
# (utils/ai_prompts.PROMPTS), e.g. "finding.impact".
# template_key: an outgoing email type, by its key in
# utils/email_templates.TYPES, e.g. "password_reset".
# feed_token: the calendar subscribe feed's secret URL token (a credential,
# not an id), in "/calendar/feed/{feed_token}.ics".
_NOT_IDS = {"category", "entity_type", "entity", "slot", "slug", "field", "resource_type", "path", "status_key", "result_key",
            "feed_token", "prompt_key", "template_key"}
_VAGUE = {"id", "item_id", "cat_id", "artifact_id", "vault_id"}


def test_path_parameters_name_their_entity():
    import collections
    names = collections.defaultdict(set)
    bad = []
    for r in _routes():
        segs = r.path.strip("/").split("/")
        for i, s in enumerate(segs):
            if not s.startswith("{"):
                continue
            name = s[1:s.index("}")].split(":")[0]  # "{name}" or "{name}.ext"
            if name in _NOT_IDS:
                continue
            if name in _VAGUE or not name.endswith("_id"):
                bad.append(f"{r.path}: {{{name}}} doesn't name its entity")
            if i and not segs[i - 1].startswith("{"):
                names[(segs[0], segs[i - 1])].add(name)
    bad += [f"/{root}/…/{coll}: {sorted(n)}" for (root, coll), n in names.items() if len(n) > 1]
    assert not bad, bad
