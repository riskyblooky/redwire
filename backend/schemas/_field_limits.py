"""Centralised `max_length` caps for Pydantic string fields (and id lists).

Why this exists: bounded request bodies are the cheap, broad defence against
the latent DoS surface a few advisories surfaced (GHSA-82jh-8f6p-vgx9 capped
comment bodies; GHSA-8r3m-6x57-pg97 capped pre-auth bodies). This module
extends that discipline to every text field the API accepts so the cap stays
consistent and a single import sites the value in the diff.

Pick the smallest cap that fits the field's real-world use. The goal is a
ceiling that never bites a real user but kills any "send 100 MB at this
endpoint" footgun.
"""

from typing import Annotated

from pydantic import Field


# Identifier / short label shapes -------------------------------------------------
NAME = 255              # display names of resources (engagements, assets, ...)
SHORT_LABEL = 255       # category, type, tag-name, status text
SLUG = 128              # internal slugs, codes, role keys
TITLE = 500             # human titles (findings, runbooks, testcases, ...)
IDENTIFIER = 64         # field / column / table names, custom-field and feature keys
# Columns narrower than the general shapes above; the schema must not accept
# more than the column holds (tests/test_schema_column_limits.py).
SHORT_NAME = 100        # group, engagement-role, skill(-category), configurable-type and api-token names
NARROW_LABEL = 100      # String(100) labels and free-text types: asset / artifact / engagement /
                        # vault-item / runbook types, testcase categories, infra provider / region / os,
                        # status and detection-result labels, registration-code labels, attacker presence
SHORT_DESCRIPTION = 500 # group, engagement-role and evidence descriptions
THREAD_TITLE = 255      # discussion thread titles
ANCHOR_CONTEXT = 128    # threads.anchor_prefix / anchor_suffix (text around a highlighted quote)
SHORT_TITLE = 255       # note titles, the splash-screen title
CLASSIFICATION_LEVEL = 20    # *.classification_level / engagement default + ceiling levels
CLASSIFICATION_SUFFIX = 120  # *.classification_suffix
SHORT_ENUM_STR = 20     # String(20) enum-ish columns: chain-link / activity-ping resource types, infra
                        # type + status, calendar event type, intel feed type, spray protocol,
                        # custom-field type, detection outcome, status report group, heading marks
STATUS_KEY = 50         # finding-status and detection-result keys (and the FK columns that hold them)
USERNAME = 50           # users.username
TAG_NAME = 50           # tags.name
TAG_COLOR = 20          # tags.color (hex or a tailwind class)
ICON = 50               # lucide icon names (dashboard widgets, stats pages)
SCORE_MODEL = 64        # scoring model ids
EVENT_TYPE = 64         # notification event types, automation trigger types
FIELD_LABEL = 120       # custom-field labels, stats-page names
PLACEHOLDER = 200       # custom-field placeholders
PROFILE_PHOTO = 255     # users.profile_photo
THEME_KEY = 32          # users.theme_preference / theme_palette
WIDGET_NAME = 200       # dashboard_widgets.name
WIDGET_KEY = 50         # dashboard_widgets.widget_type / category
WIDGET_DATA_SOURCE = 100  # dashboard_widgets.data_source
GRAPH_NODE_ID = 255     # attacker_node_edges.target_node_id ("<type>-<uuid>")
GRAPH_NODE_TYPE = 50    # attacker_node_edges.target_node_type
REVIEW_STATUS = 24      # finding_reviews.status
FEED_URL = 1000         # intel_feeds.url
CVE_ID = 50             # intel_items.cve_id
PLUGIN_SETTING_KEY = 100  # plugin_settings.key
REGISTRATION_CODE = 50  # registration_codes.code
PAGE_SIZE_NAME = 10     # report_themes.page_size ("letter", "a4")
REPORT_REFERENCE = 120  # engagement_reports.reference, engagements.report_reference (+ the theme's deprecated one)
REPORT_VERSION = 40     # engagement_reports.version (+ report_themes.report_version, deprecated)
REPORT_LABEL = 100      # engagement_reports.label ("Draft v2", "Final delivered")

# Network / web shapes -----------------------------------------------------------
URL = 2048              # standard URL ceiling
EMAIL = 254             # RFC 5321 SMTP path limit
HOSTNAME = 255          # RFC 1035
PATH = 4096             # file paths
IP_ADDR = 45            # IPv6 max
HEX_COLOR = 7           # "#rrggbb"

# Crypto / token shapes ----------------------------------------------------------
TOKEN = 4096            # JWT / refresh / api-token
SHORT_TOKEN = 128       # signed code, registration code, reset code
HASH = 128              # hex digest
PASSWORD = 256          # plaintext password input (bcrypt-checked / hashed before storage)
SECRET = 4096           # vault credential secrets (encrypted at rest)
TOTP_CODE = 6           # 6-digit TOTP code
UUID_FIELD = 64         # UUID PKs and FKs (36 chars + headroom)

# Free-form text shapes ----------------------------------------------------------
SHORT_TEXT = 2000       # ~2 KB — help text, link notes, short descriptions, review notes
MESSAGE = 8192          # ~8 KB — notification / splash message bodies
NOTE = 16384            # ~16 KB — short notes / single-paragraph fields
DESCRIPTION = 32768     # ~32 KB — finding / testcase descriptions, comments
LONG_TEXT = 65536       # ~64 KB — large prose blocks (mitigations, full reports)

# Structured / generated shapes --------------------------------------------------
CVSS_VECTOR = 100       # CVSS v3 / v4 vector strings cap out around ~80
ENUM_STR = 32           # string-typed enum values
JSON_BLOB = 1_048_576   # 1 MiB — settings JSON dumped to text

# Collection / list shapes --------------------------------------------------------
# GHSA-7x2f-ff7r-h388 #9, #10, #13 (CWE-770): global caps for list endpoints and
# unbounded object payloads. Sized generously so no legitimate UI query bites
# the cap while still killing "SELECT 100_000 findings" and "attach a dict with
# a million node positions" DoS shapes at the schema boundary. Pick the
# smallest cap that fits real use — the goal is a ceiling that never bites a
# real workflow but neutralises the resource-consumption footgun.
MAX_LIST_LIMIT = 500    # `limit=` on list endpoints
MAX_RUNBOOK_ITEMS = 500 # items[] on a runbook create/update
MAX_GRAPH_NODES = 5000  # nodes in an attack-graph positions dict
ID_LIST = 1000          # id lists on a create/update (asset_ids, tag_ids, ...)
CHOICE_LIST = 500       # select / multiselect options on a custom field
RECIPIENT_LIST = 100    # email recipients on one automation action
SCORE_MODEL_LIST = 100  # allowed / enabled scoring-model ids

# One id in such a list: `list[IdStr] = Field([], max_length=ID_LIST)`.
IdStr = Annotated[str, Field(max_length=UUID_FIELD)]

__all__ = [
    "NAME", "SHORT_LABEL", "SLUG", "TITLE", "IDENTIFIER",
    "SHORT_NAME", "NARROW_LABEL", "SHORT_DESCRIPTION", "THREAD_TITLE", "ANCHOR_CONTEXT", "SHORT_TITLE",
    "CLASSIFICATION_LEVEL", "CLASSIFICATION_SUFFIX", "SHORT_ENUM_STR", "STATUS_KEY",
    "USERNAME", "TAG_NAME", "TAG_COLOR", "ICON", "SCORE_MODEL", "EVENT_TYPE",
    "FIELD_LABEL", "PLACEHOLDER", "PROFILE_PHOTO", "THEME_KEY",
    "WIDGET_NAME", "WIDGET_KEY", "WIDGET_DATA_SOURCE", "GRAPH_NODE_ID", "GRAPH_NODE_TYPE",
    "REVIEW_STATUS", "FEED_URL", "CVE_ID", "PLUGIN_SETTING_KEY", "REGISTRATION_CODE",
    "PAGE_SIZE_NAME", "REPORT_REFERENCE", "REPORT_VERSION",
    "URL", "EMAIL", "HOSTNAME", "PATH", "IP_ADDR", "HEX_COLOR",
    "TOKEN", "SHORT_TOKEN", "HASH", "PASSWORD", "SECRET", "TOTP_CODE", "UUID_FIELD",
    "SHORT_TEXT", "MESSAGE", "NOTE", "DESCRIPTION", "LONG_TEXT",
    "CVSS_VECTOR", "ENUM_STR", "JSON_BLOB",
    "MAX_LIST_LIMIT", "MAX_RUNBOOK_ITEMS", "MAX_GRAPH_NODES", "ID_LIST", "IdStr",
    "CHOICE_LIST", "RECIPIENT_LIST", "SCORE_MODEL_LIST",
]
