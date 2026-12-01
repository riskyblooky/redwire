"""URL rules every route follows:

- static segments are lowercase kebab-case nouns (no ``/list`` verb, no
  trailing slash, no repeated segment like ``/skills/skills``);
- an engagement-owned sub-resource hangs off ``/engagements/{engagement_id}``
  (never a singular ``/engagement/``);
- a route ending ``/download`` streams the file; a JSON pointer to it is
  ``/url``.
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
