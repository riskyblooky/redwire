"""The one list of AI tools: the MCP server's catalog and the in-app chat's.

Both used to keep their own hand-written list. They drifted from each other
and from the API (MCP write tools that always 422'd, stats tools calling
routes that don't exist, an in-app ``list_notes`` that was advertised but
never dispatched, a status enum that matched nothing).

Each ``ToolSpec`` says what the model sees (name, description, JSON schema)
and how the call reaches the API:

- ``method`` + ``path``: the REST route. ``{arg}`` placeholders in the path
  are filled from the arguments.
- ``query``: arguments sent as query parameters (``"*"`` = all of them),
  ``query_rename`` maps an argument name to its parameter name.
- Every other argument goes in the JSON body for POST/PUT;
  ``body_keeps`` are query arguments that also stay in the body. GET and
  DELETE ignore arguments not in the path or query.
- ``scope_args``: arguments the model passes as scope confirmation (the
  engagement a row belongs to) that the API doesn't take; never sent.
- ``compose``: a tool answered by several GETs, one result key each:
  ``(key, method, path, query_args)``.
- ``fields`` / ``truncate``: keep only these keys of each returned row (of
  ``items`` for a page), and cut the named text fields to N characters, so a
  list stays small in the model's context.
- ``handler``: a named special case in the MCP server (``ai_chat``);
  ``calls`` lists the routes it uses so the test can check them.
- ``redact_vault_secrets``: strip username/password/note before the model
  sees the result (GHSA-q4x9-5gmc-fxh5 b1).
- ``taxonomy``: fields whose legal values come from the configurable-types
  taxonomy at call time instead of a fixed enum.
- ``mcp`` / ``in_app``: which catalogs carry the tool.

Both catalogs call the REST API the same way: the MCP server over HTTP with
the session's token, the in-app chat in-process with the caller's
(``utils.ai_tool_runner``), each through ``plan_request`` /
``shape_result`` below (the MCP server keeps a copy of the two; they must
stay identical). So a tool sees exactly what the REST route shows that user.

The MCP server reads this list from ``GET /ai/tool-registry``.
``tests/test_ai_tool_registry.py`` checks every entry against the real
routes and request schemas.
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Optional, Union

from models.discussion import ResourceType
from models.engagement import EngagementStatus

WRITE_PREFIXES = ("create_", "update_", "delete_")


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_schema: dict
    method: Optional[str] = None
    path: Optional[str] = None
    query: Union[tuple, str] = ()
    query_rename: dict = field(default_factory=dict)
    body_keeps: tuple = ()
    scope_args: tuple = ()
    handler: Optional[str] = None
    calls: tuple = ()
    compose: tuple = ()
    fields: tuple = ()
    truncate: dict = field(default_factory=dict)
    redact_vault_secrets: bool = False
    taxonomy: dict = field(default_factory=dict)
    mcp: bool = True
    in_app: bool = False

    @property
    def is_write(self) -> bool:
        return self.name.startswith(WRITE_PREFIXES)


# Paging and search for the list tools. ``limit`` has a default so a model
# that leaves it out still gets a useful page (plan_request fills schema
# defaults), and the result's ``total`` tells it whether there is more.
_PAGE_PROPS = {
    'q': {'type': 'string', 'description': 'Optional text search.'},
    'skip': {'type': 'integer', 'minimum': 0, 'description': 'Rows to skip, for the next page (default 0).'},
    'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500, 'default': 50,
              'description': 'Page size (default 50, max 500). The result has items and total.'},
}
_PAGE_ARGS = ('q', 'skip', 'limit')
_OPTIONAL_ENGAGEMENT = {'type': 'string',
                        'description': 'The engagement UUID. Omit to list across every engagement you can see.'}

# ── template revision history, "where used", "changed since" ──────────────
_REVISION_FIELDS = ('revision', 'event', 'changed_fields', 'created_at', 'created_by_username', 'created_by_full_name')
_USAGE_FIELDS = ('id', 'title', 'engagement_id', 'engagement_name', 'client_name', 'severity', 'status',
                 'created_at', 'created_by_username', 'source_template_revision')
_REVISION_PAGE = {'sort_order': {'type': 'string', 'enum': ['asc', 'desc'],
                                 'description': 'desc = newest revision first (default), asc = oldest first'},
                  'skip': _PAGE_PROPS['skip'], 'limit': _PAGE_PROPS['limit']}
_DIFF_PROPS = {'from_revision': {'type': 'integer', 'minimum': 1,
                                 'description': 'Older revision number (default: the one before to_revision)'},
               'to_revision': {'type': 'integer', 'minimum': 1,
                               'description': 'Newer revision number (default: the latest)'}}
_DRIFT_FIELDS = ('template_id', 'template_title', 'template_status', 'visible', 'created_from_revision',
                 'current_revision', 'changed', 'changed_fields')


def _template_history_tools(kind: str, noun: str, root: str, id_arg: str) -> list:
    """Revisions, revision diff and "where used" for one template library."""
    the_id = {id_arg: {'type': 'string', 'description': f'The {noun} UUID'}}
    made = ('findings' if kind == 'finding' else 'test cases')
    tool = {'finding': 'finding_template', 'testcase': 'testcase_template', 'runbook': 'runbook'}[kind]
    return [
        ToolSpec(
            name=f'list_{tool}_revisions',
            description=(f"List a {noun}'s published revisions (a new one each time a published {noun} is "
                         f"published or edited with different content): revision number, event (published / "
                         f"edited / baseline), the fields it changed, who and when. Newest first. Only {noun}s "
                         f"you can see."),
            input_schema={'type': 'object', 'properties': {**the_id, **_REVISION_PAGE}, 'required': [id_arg]},
            method='GET',
            path=f'/{root}/{{{id_arg}}}/revisions',
            query=('sort_order', 'skip', 'limit'),
            fields=_REVISION_FIELDS,
        ),
        ToolSpec(
            name=f'get_{tool}_revision_diff',
            description=(f"Field-level changes between two revisions of a {noun} (each change: field, before, "
                         f"after). With no revision numbers it compares the latest revision with the one before; "
                         f"list_{tool}_revisions gives the numbers."),
            input_schema={'type': 'object', 'properties': {**the_id, **_DIFF_PROPS}, 'required': [id_arg]},
            method='GET',
            path=f'/{root}/{{{id_arg}}}/revisions/diff',
            query=('from_revision', 'to_revision'),
            fields=('template_id', 'changes'),
        ),
        ToolSpec(
            name=f'list_{tool}_usage',
            description=(f"Where used: the {made} made from this {noun}"
                         + (" (by applying it to an engagement), grouped by engagement" if kind == 'runbook' else "")
                         + f", only in engagements where you may view {made}. source_template_revision is the "
                         f"{noun} revision current when each was made (older than the latest = made from an "
                         f"older version). Search titles with q."),
            input_schema={'type': 'object', 'properties': {**the_id, **_PAGE_PROPS}, 'required': [id_arg]},
            method='GET',
            path=f'/{root}/{{{id_arg}}}/usage',
            query=_PAGE_ARGS,
            fields=_USAGE_FIELDS,
        ),
    ]


TOOLS: list[ToolSpec] = [
    ToolSpec(
        name='get_field_examples',
        description="Fetch a few real examples of ONE field's text from other records of the same type — e.g. how the 'description' field reads across other findings — to match the house style, tone, depth and format when writing that field. Call this when the user asks to write a field 'like our other findings' (or other records). Returns ONLY that single field from each example, never a whole record.",
        input_schema={'type': 'object',
                      'properties': {'resource_type': {'type': 'string',
                                                       'enum': ['finding', 'testcase', 'engagement', 'asset'],
                                                       'description': 'The record type to pull examples from (the type '
                                                                      'you are editing).'},
                                     'field_name': {'type': 'string',
                                                    'description': "The field to pull examples of, e.g. 'description', "
                                                                   "'impact', 'mitigations', 'steps_to_reproduce'."},
                                     'limit': {'type': 'integer',
                                               'description': 'How many examples to return (1-5, default 3).'}},
                      'required': ['resource_type', 'field_name']},
        method='GET',
        path='/ai/field-examples',
        query='*',
        mcp=False,
        in_app=True,
    ),
    ToolSpec(
        name='list_engagements',
        description='List all penetration test engagements. Optionally filter by status. Valid statuses: PROPOSED, SCOPING, PLANNING, IN_PROGRESS, REPORTING, COMPLETED, ON_HOLD.',
        input_schema={'type': 'object',
                      'properties': {'status': {'type': 'string',
                                                'description': 'Filter by engagement status. Must be one of: PROPOSED, '
                                                               'SCOPING, PLANNING, IN_PROGRESS, REPORTING, COMPLETED, '
                                                               'ON_HOLD.',
                                                'enum': ['PROPOSED',
                                                         'SCOPING',
                                                         'PLANNING',
                                                         'IN_PROGRESS',
                                                         'REPORTING',
                                                         'COMPLETED',
                                                         'ON_HOLD']},
                                     **_PAGE_PROPS}},
        method='GET',
        path='/engagements',
        query=('status', *_PAGE_ARGS),
        fields=('id', 'name', 'status', 'client_name', 'start_date', 'end_date'),
        in_app=True,
    ),
    ToolSpec(
        name='get_engagement',
        description='Get detailed information about a specific engagement by its ID.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}},
                      'required': ['engagement_id']},
        method='GET',
        path='/engagements/{engagement_id}',
        in_app=True,
    ),
    ToolSpec(
        name='list_findings',
        description='List vulnerability findings, for one engagement or across every engagement you can see. Returns title, severity, status, and category.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': _OPTIONAL_ENGAGEMENT, **_PAGE_PROPS}},
        method='GET',
        path='/findings',
        query=('engagement_id', *_PAGE_ARGS),
        fields=('id', 'title', 'severity', 'status', 'category'),
        in_app=True,
    ),
    ToolSpec(
        name='get_finding',
        description='Get full details of a specific finding including description, impact, steps to reproduce, mitigations, and affected assets.',
        input_schema={'type': 'object',
                      'properties': {'finding_id': {'type': 'string', 'description': 'The finding UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}},
                      'required': ['finding_id', 'engagement_id']},
        method='GET',
        path='/findings/{finding_id}',
        in_app=True,
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='create_finding',
        description='Create a new vulnerability finding in an engagement. Requires a title, severity and description. To rate it with a scoring model (CVSS 3.1, USAF RAC, ...), also pass score_model + score_inputs; the server then computes the severity.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'Finding title'},
                                     'severity': {'type': 'string',
                                                  'description': 'Severity level',
                                                  'enum': ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']},
                                     'description': {'type': 'string',
                                                     'description': 'Detailed description (markdown, required)'},
                                     'impact': {'type': 'string', 'description': 'Business/technical impact (markdown)'},
                                     'mitigations': {'type': 'string',
                                                     'description': 'Recommended remediation (markdown)'},
                                     'fix_verification': {'type': 'string',
                                                          'description': 'How the client confirms the fix worked '
                                                                         '(markdown)'},
                                     'category': {'type': 'string', 'description': 'Finding category'},
                                     'template_id': {'type': 'string',
                                                     'description': 'Optional: the finding template UUID the '
                                                                    'finding was written from, so recurring '
                                                                    'findings group across engagements'},
                                     'score_model': {'type': 'string',
                                                     'description': "Optional scoring model id (e.g. 'cvss31', "
                                                                    "'usaf-rac'). Call list_scoring_models for the "
                                                                    'models this engagement permits and '
                                                                    'get_scoring_model for its metric ids and allowed '
                                                                    'values. Use together with score_inputs.'},
                                     'score_inputs': {'type': 'object',
                                                      'description': 'Metric values for score_model, keyed by metric id '
                                                                     '(e.g. {"AV": "N", "AC": "L", ...} for cvss31). '
                                                                     'When given, the server computes severity, score '
                                                                     'and vector from these and they override '
                                                                     '`severity`.'}},
                      'required': ['engagement_id', 'title', 'severity', 'description']},
        method='POST',
        path='/findings',
    ),
    ToolSpec(
        name='update_finding',
        description='Update fields on an existing finding. Only specified fields are changed.',
        input_schema={'type': 'object',
                      'properties': {'finding_id': {'type': 'string', 'description': 'The finding UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'New title'},
                                     'severity': {'type': 'string',
                                                  'enum': ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']},
                                     # enum filled from the configured statuses (with_finding_statuses)
                                     'status': {'type': 'string',
                                                'description': 'New finding status (a status key)'},
                                     'description': {'type': 'string', 'description': 'Updated description (markdown)'},
                                     'impact': {'type': 'string', 'description': 'Updated impact (markdown)'},
                                     'mitigations': {'type': 'string', 'description': 'Updated mitigations (markdown)'},
                                     'fix_verification': {'type': 'string',
                                                          'description': 'Updated how to confirm the fix (markdown)'},
                                     'score_model': {'type': 'string',
                                                     'description': "Optional scoring model id (e.g. 'cvss31', "
                                                                    "'usaf-rac'). Call list_scoring_models for the "
                                                                    'models this engagement permits and '
                                                                    'get_scoring_model for its metric ids and allowed '
                                                                    'values. Use together with score_inputs.'},
                                     'score_inputs': {'type': 'object',
                                                      'description': 'Metric values for score_model, keyed by metric id '
                                                                     '(e.g. {"AV": "N", "AC": "L", ...} for cvss31). '
                                                                     'When given, the server computes severity, score '
                                                                     'and vector from these and they override '
                                                                     '`severity`.'}},
                      'required': ['finding_id', 'engagement_id']},
        method='PUT',
        path='/findings/{finding_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='list_scoring_models',
        description="List the finding scoring models permitted for an engagement (site policy combined with the engagement's own policy), the default model, and whether the model is locked. Omit engagement_id for the site-wide policy.",
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string',
                                                       'description': 'The engagement UUID (optional)'}}},
        method='GET',
        path='/scoring/effective-policy',
        query=('engagement_id',),
    ),
    ToolSpec(
        name='get_scoring_model',
        description="Get a scoring model's definition: its metrics (ids, labels, allowed option values or numeric ranges) — the keys and values to send as score_inputs on create_finding / update_finding.",
        input_schema={'type': 'object',
                      'properties': {'model_id': {'type': 'string',
                                                  'description': 'Scoring model id from list_scoring_models (e.g. '
                                                                 "'cvss31')",
                                                  'pattern': '^[A-Za-z0-9_-]{1,64}$'}},
                      'required': ['model_id']},
        method='GET',
        path='/scoring/models/{model_id}',
    ),
    ToolSpec(
        name='list_assets',
        description='List target assets, for one engagement or across every engagement you can see. Returns hostname/IP, type, and status.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': _OPTIONAL_ENGAGEMENT, **_PAGE_PROPS}},
        method='GET',
        path='/assets',
        query=('engagement_id', *_PAGE_ARGS),
        fields=('id', 'name', 'asset_type', 'identifier', 'in_scope', 'is_pwned'),
        in_app=True,
    ),
    ToolSpec(
        name='get_asset',
        description='Get full details of a specific asset including ports, linked findings, and metadata.',
        input_schema={'type': 'object',
                      'properties': {'asset_id': {'type': 'string', 'description': 'The asset UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}},
                      'required': ['asset_id', 'engagement_id']},
        method='GET',
        path='/assets/{asset_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='create_asset',
        description='Create a new target asset in an engagement. Requires a name, asset_type and identifier.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'name': {'type': 'string', 'description': 'Asset name (hostname, IP, URL, etc.)'},
                                     'asset_type': {'type': 'string',
                                                    'description': 'Type of asset',
                                                    'enum': ['IP_ADDRESS',
                                                             'DOMAIN',
                                                             'URL',
                                                             'APPLICATION',
                                                             'SERVER',
                                                             'NETWORK',
                                                             'OTHER']},
                                     'identifier': {'type': 'string',
                                                    'description': "The asset's address: IP, hostname, URL or CIDR "
                                                                   '(required by the API)'},
                                     'description': {'type': 'string', 'description': 'Optional description'},
                                     'in_scope': {'type': 'boolean',
                                                  'description': 'Whether asset is in scope (default true)'}},
                      'required': ['engagement_id', 'name', 'asset_type', 'identifier']},
        method='POST',
        path='/assets',
        taxonomy={'asset_type': 'asset'},
    ),
    ToolSpec(
        name='update_asset',
        description='Update fields on an existing asset. Only specified fields are changed.',
        input_schema={'type': 'object',
                      'properties': {'asset_id': {'type': 'string', 'description': 'The asset UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'name': {'type': 'string', 'description': 'Updated name'},
                                     'asset_type': {'type': 'string',
                                                    'enum': ['IP_ADDRESS',
                                                             'DOMAIN',
                                                             'URL',
                                                             'APPLICATION',
                                                             'SERVER',
                                                             'NETWORK',
                                                             'OTHER']},
                                     'description': {'type': 'string', 'description': 'Updated description'},
                                     'in_scope': {'type': 'boolean', 'description': 'Updated scope status'}},
                      'required': ['asset_id', 'engagement_id']},
        method='PUT',
        path='/assets/{asset_id}',
        taxonomy={'asset_type': 'asset'},
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='list_testcases',
        description='List test cases, for one engagement or across every engagement you can see. Returns title, category, status, and result.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': _OPTIONAL_ENGAGEMENT, **_PAGE_PROPS}},
        method='GET',
        path='/testcases',
        query=('engagement_id', *_PAGE_ARGS),
        fields=('id', 'title', 'category', 'is_executed', 'is_successful', 'detection_result', 'actual_result'),
        in_app=True,
    ),
    ToolSpec(
        name='get_testcase',
        description='Get full details of a specific test case including steps, expected result, and linked findings.',
        input_schema={'type': 'object',
                      'properties': {'testcase_id': {'type': 'string', 'description': 'The test case UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}},
                      'required': ['testcase_id', 'engagement_id']},
        method='GET',
        path='/testcases/{testcase_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='create_testcase',
        description='Create a new test case in an engagement. Requires a title, category and description.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'Test case title'},
                                     'category': {'type': 'string',
                                                  'description': 'Category (e.g. Reconnaissance, Exploitation)'},
                                     'description': {'type': 'string', 'description': 'Detailed description (markdown)'},
                                     'steps': {'type': 'string', 'description': 'Test steps (markdown)'},
                                     'expected_result': {'type': 'string', 'description': 'Expected outcome (markdown)'},
                                     'parent_id': {'type': 'string',
                                                   'description': 'Parent test case UUID for nesting'}},
                      'required': ['engagement_id', 'title', 'category', 'description']},
        method='POST',
        path='/testcases',
    ),
    ToolSpec(
        name='update_testcase',
        description='Update fields on an existing test case. Only specified fields are changed.',
        input_schema={'type': 'object',
                      'properties': {'testcase_id': {'type': 'string', 'description': 'The test case UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'Updated title'},
                                     'category': {'type': 'string', 'description': 'Updated category'},
                                     'description': {'type': 'string', 'description': 'Updated description (markdown)'},
                                     'steps': {'type': 'string', 'description': 'Updated steps (markdown)'},
                                     'expected_result': {'type': 'string',
                                                         'description': 'Updated expected result (markdown)'},
                                     'actual_result': {'type': 'string',
                                                       'description': 'What actually happened (markdown)'},
                                     'is_executed': {'type': 'boolean', 'description': 'Whether the test has been run'},
                                     'is_successful': {'type': 'boolean',
                                                       'description': 'Whether the test succeeded (the attack worked)'},
                                     # enum filled from the configured results (_with_statuses)
                                     'detection_result': {'type': 'string',
                                                          'description': 'Whether the blue team detected it (a detection result key)'}},
                      'required': ['testcase_id', 'engagement_id']},
        method='PUT',
        path='/testcases/{testcase_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='list_notes',
        description='List notes for a specific engagement.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}, **_PAGE_PROPS},
                      'required': ['engagement_id']},
        method='GET',
        path='/engagements/{engagement_id}/notes',
        query=_PAGE_ARGS,
        fields=('id', 'title', 'parent_id', 'content', 'updated_at'),
        truncate={'content': 500},
        in_app=True,
    ),
    ToolSpec(
        name='get_note',
        description='Get full details of a specific note including content and linked resources.',
        input_schema={'type': 'object',
                      'properties': {'note_id': {'type': 'string', 'description': 'The note UUID'}},
                      'required': ['note_id']},
        method='GET',
        path='/notes/{note_id}',
    ),
    ToolSpec(
        name='create_note',
        description='Create a new note in an engagement.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'Note title'},
                                     'content': {'type': 'string', 'description': 'Note content (markdown)'}},
                      'required': ['engagement_id', 'title']},
        method='POST',
        path='/engagements/{engagement_id}/notes',
    ),
    ToolSpec(
        name='update_note',
        description="Update a note's title or content.",
        input_schema={'type': 'object',
                      'properties': {'note_id': {'type': 'string', 'description': 'The note UUID'},
                                     'title': {'type': 'string', 'description': 'Updated title'},
                                     'content': {'type': 'string', 'description': 'Updated content (markdown)'}},
                      'required': ['note_id']},
        method='PUT',
        path='/notes/{note_id}',
    ),
    ToolSpec(
        name='list_vault_items',
        description='List vault items (credentials, keys, secrets) for a specific engagement.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}, **_PAGE_PROPS},
                      'required': ['engagement_id']},
        method='GET',
        path='/vault',
        query=('engagement_id', *_PAGE_ARGS),
        redact_vault_secrets=True,
    ),
    ToolSpec(
        name='create_vault_item',
        description='Create a new vault item (credential, key, or note) in an engagement.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'name': {'type': 'string', 'description': 'Item name / label'},
                                     'item_type': {'type': 'string',
                                                   'description': 'Type of vault item',
                                                   'enum': ['Credential', 'Key', 'File', 'Note']},
                                     'username': {'type': 'string', 'description': 'Username (for credentials)'},
                                     'password': {'type': 'string', 'description': 'Password (for credentials)'},
                                     'note': {'type': 'string', 'description': 'Additional notes'}},
                      'required': ['engagement_id', 'name', 'item_type']},
        method='POST',
        path='/vault',
        redact_vault_secrets=True,
        taxonomy={'item_type': 'vault'},
    ),
    ToolSpec(
        name='update_vault_item',
        description='Update fields on an existing vault item. Only specified fields are changed.',
        input_schema={'type': 'object',
                      'properties': {'vault_item_id': {'type': 'string', 'description': 'The vault item UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'name': {'type': 'string', 'description': 'Updated name'},
                                     'username': {'type': 'string', 'description': 'Updated username'},
                                     'password': {'type': 'string', 'description': 'Updated password'},
                                     'note': {'type': 'string', 'description': 'Updated notes'}},
                      'required': ['vault_item_id', 'engagement_id']},
        method='PUT',
        path='/vault/{vault_item_id}',
        redact_vault_secrets=True,
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='list_cleanup_artifacts',
        description='List cleanup artifacts (files, accounts, backdoors to remove) for an engagement.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}, **_PAGE_PROPS},
                      'required': ['engagement_id']},
        method='GET',
        path='/cleanup-artifacts',
        query=('engagement_id', *_PAGE_ARGS),
    ),
    ToolSpec(
        name='get_cleanup_artifact',
        description='Get full details of a specific cleanup artifact.',
        input_schema={'type': 'object',
                      'properties': {'cleanup_artifact_id': {'type': 'string', 'description': 'The cleanup artifact UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}},
                      'required': ['cleanup_artifact_id', 'engagement_id']},
        method='GET',
        path='/cleanup-artifacts/{cleanup_artifact_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='create_cleanup_artifact',
        description='Create a new cleanup artifact in an engagement.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'Artifact title'},
                                     'artifact_type': {'type': 'string',
                                                       'description': 'Type of cleanup item',
                                                       'enum': ['SSH Key',
                                                                'File',
                                                                'Account',
                                                                'Permission',
                                                                'Backdoor',
                                                                'Implant',
                                                                'Other']},
                                     'location': {'type': 'string', 'description': 'Where the artifact is located'},
                                     'description': {'type': 'string', 'description': 'Details about the artifact'}},
                      'required': ['engagement_id', 'title', 'artifact_type']},
        method='POST',
        path='/cleanup-artifacts',
        taxonomy={'artifact_type': 'cleanup'},
    ),
    ToolSpec(
        name='update_cleanup_artifact',
        description='Update fields on an existing cleanup artifact. Only specified fields are changed.',
        input_schema={'type': 'object',
                      'properties': {'cleanup_artifact_id': {'type': 'string', 'description': 'The cleanup artifact UUID'},
                                     'engagement_id': {'type': 'string', 'description': 'The engagement UUID'},
                                     'title': {'type': 'string', 'description': 'Updated title'},
                                     'location': {'type': 'string', 'description': 'Updated location'},
                                     'description': {'type': 'string', 'description': 'Updated description'},
                                     'status': {'type': 'string',
                                                'description': 'Updated cleanup status',
                                                'enum': ['PENDING', 'CLEANED', 'PARTIALLY_CLEANED', 'NOT_APPLICABLE']}},
                      'required': ['cleanup_artifact_id', 'engagement_id']},
        method='PUT',
        path='/cleanup-artifacts/{cleanup_artifact_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='list_finding_templates',
        description='List finding templates (100 per page; search with q). These are reusable vulnerability definitions that can be applied to engagements.',
        input_schema={'type': 'object',
                      'properties': {'q': {'type': 'string',
                                           'description': 'Search title, category and description; whole-title matches rank first'},
                                     'category': {'type': 'string', 'description': 'Only finding templates in this category'},
                                     'sort_by': {'type': 'string',
                                                 'enum': ['title', 'status', 'category', 'updated_at', 'usage_count'],
                                                 'description': 'Sort column (default title)'},
                                     'sort_order': {'type': 'string', 'enum': ['asc', 'desc']},
                                     'skip': {'type': 'integer', 'minimum': 0, 'description': 'Rows to skip (default 0)'},
                                     'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500,
                                               'description': 'Page size (default 100). Raise skip to read past it.'}}},
        method='GET',
        path='/finding-templates',
        query='*',
    ),
    ToolSpec(
        name='get_finding_template',
        description='Get full details of a specific finding template.',
        input_schema={'type': 'object',
                      'properties': {'template_id': {'type': 'string', 'description': 'The template UUID'}},
                      'required': ['template_id']},
        method='GET',
        path='/finding-templates/{template_id}',
    ),
    ToolSpec(
        name='create_finding_template',
        description='Create a new finding template for reuse across engagements.',
        input_schema={'type': 'object',
                      'properties': {'title': {'type': 'string', 'description': 'Template title'},
                                     'description': {'type': 'string', 'description': 'Description (markdown)'},
                                     'impact': {'type': 'string', 'description': 'Impact statement (markdown)'},
                                     'mitigations': {'type': 'string', 'description': 'Remediation steps (markdown)'},
                                     'fix_verification': {'type': 'string',
                                                          'description': 'How to confirm the fix (markdown)'},
                                     'category': {'type': 'string', 'description': 'Finding category'}},
                      'required': ['title', 'description']},
        method='POST',
        path='/finding-templates',
    ),
    ToolSpec(
        name='update_finding_template',
        description='Update fields on an existing finding template.',
        input_schema={'type': 'object',
                      'properties': {'template_id': {'type': 'string', 'description': 'The template UUID'},
                                     'title': {'type': 'string', 'description': 'Updated title'},
                                     'description': {'type': 'string', 'description': 'Updated description (markdown)'},
                                     'impact': {'type': 'string', 'description': 'Updated impact (markdown)'},
                                     'mitigations': {'type': 'string', 'description': 'Updated mitigations (markdown)'},
                                     'fix_verification': {'type': 'string',
                                                          'description': 'Updated how to confirm the fix (markdown)'},
                                     'category': {'type': 'string', 'description': 'Updated category'}},
                      'required': ['template_id']},
        method='PUT',
        path='/finding-templates/{template_id}',
    ),
    ToolSpec(
        name='list_testcase_templates',
        description='List test case templates (100 per page; search with q). These are reusable test procedures for engagements.',
        input_schema={'type': 'object',
                      'properties': {'q': {'type': 'string',
                                           'description': 'Search title, category and description; whole-title matches rank first'},
                                     'category': {'type': 'string', 'description': 'Only test case templates in this category'},
                                     'sort_by': {'type': 'string',
                                                 'enum': ['title', 'status', 'category', 'updated_at', 'usage_count'],
                                                 'description': 'Sort column (default title)'},
                                     'sort_order': {'type': 'string', 'enum': ['asc', 'desc']},
                                     'skip': {'type': 'integer', 'minimum': 0, 'description': 'Rows to skip (default 0)'},
                                     'limit': {'type': 'integer', 'minimum': 1, 'maximum': 500,
                                               'description': 'Page size (default 100). Raise skip to read past it.'}}},
        method='GET',
        path='/testcase-templates',
        query='*',
    ),
    ToolSpec(
        name='get_testcase_template',
        description='Get full details of a specific test case template.',
        input_schema={'type': 'object',
                      'properties': {'template_id': {'type': 'string', 'description': 'The template UUID'}},
                      'required': ['template_id']},
        method='GET',
        path='/testcase-templates/{template_id}',
    ),
    ToolSpec(
        name='create_testcase_template',
        description='Create a new test case template for reuse across engagements.',
        input_schema={'type': 'object',
                      'properties': {'title': {'type': 'string', 'description': 'Template title'},
                                     'category': {'type': 'string',
                                                  'description': 'Category (e.g. Reconnaissance, Exploitation)'},
                                     'description': {'type': 'string', 'description': 'Description (markdown)'},
                                     'steps': {'type': 'string', 'description': 'Test steps (markdown)'},
                                     'expected_result': {'type': 'string',
                                                         'description': 'Expected outcome (markdown)'}},
                      'required': ['title', 'category', 'description']},
        method='POST',
        path='/testcase-templates',
    ),
    ToolSpec(
        name='update_testcase_template',
        description='Update fields on an existing test case template.',
        input_schema={'type': 'object',
                      'properties': {'template_id': {'type': 'string', 'description': 'The template UUID'},
                                     'title': {'type': 'string', 'description': 'Updated title'},
                                     'category': {'type': 'string', 'description': 'Updated category'},
                                     'description': {'type': 'string', 'description': 'Updated description (markdown)'},
                                     'steps': {'type': 'string', 'description': 'Updated steps (markdown)'},
                                     'expected_result': {'type': 'string',
                                                         'description': 'Updated expected result (markdown)'}},
                      'required': ['template_id']},
        method='PUT',
        path='/testcase-templates/{template_id}',
    ),
    ToolSpec(
        name='search',
        description='Global search across all resources (engagements, findings, assets, test cases, notes). Returns matching items with type, title, and context.',
        input_schema={'type': 'object',
                      'properties': {'q': {'type': 'string', 'description': 'Search terms'}},
                      'required': ['q']},
        method='GET',
        path='/search',
        query=('q',),
        in_app=True,
    ),
    ToolSpec(
        name='get_engagement_stats',
        description='Get statistics for a specific engagement: finding counts by severity, test case progress, asset count, and remediation status.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}},
                      'required': ['engagement_id']},
        # No /stats/engagement/{id} route: the per-engagement endpoints.
        compose=(('counts', 'GET', '/engagements/{engagement_id}/counts', ()),
                 ('overview', 'GET', '/stats/overview', ('engagement_id',)),
                 ('severity_distribution', 'GET', '/stats/severity-distribution', ('engagement_id',)),
                 ('findings_by_status', 'GET', '/stats/findings-by-status', ('engagement_id',))),
        in_app=True,
    ),
    ToolSpec(
        name='get_global_stats',
        description='Get platform-wide statistics: total engagements, findings, assets, and severity breakdowns.',
        input_schema={'type': 'object', 'properties': {}},
        # No /stats/global either: the overview without an engagement is it.
        compose=(('overview', 'GET', '/stats/overview', ()),
                 ('severity_distribution', 'GET', '/stats/severity-distribution', ())),
        in_app=True,
    ),
    ToolSpec(
        name='delete_finding',
        description='Permanently delete a finding from an engagement. Irreversible.',
        input_schema={'type': 'object',
                      'properties': {'finding_id': {'type': 'string', 'description': 'The finding UUID'},
                                     'engagement_id': {'type': 'string',
                                                       'description': 'The engagement UUID (scope confirmation)'}},
                      'required': ['finding_id', 'engagement_id']},
        method='DELETE',
        path='/findings/{finding_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='delete_asset',
        description='Permanently delete an asset from an engagement. Irreversible.',
        input_schema={'type': 'object',
                      'properties': {'asset_id': {'type': 'string', 'description': 'The asset UUID'},
                                     'engagement_id': {'type': 'string',
                                                       'description': 'The engagement UUID (scope confirmation)'}},
                      'required': ['asset_id', 'engagement_id']},
        method='DELETE',
        path='/assets/{asset_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='delete_testcase',
        description='Permanently delete a test case from an engagement. Optionally cascade to child test cases.',
        input_schema={'type': 'object',
                      'properties': {'testcase_id': {'type': 'string', 'description': 'The test case UUID'},
                                     'engagement_id': {'type': 'string',
                                                       'description': 'The engagement UUID (scope confirmation)'},
                                     'cascade': {'type': 'boolean',
                                                 'description': 'If true, also delete all child test cases recursively '
                                                                '(default false)'}},
                      'required': ['testcase_id', 'engagement_id']},
        method='DELETE',
        path='/testcases/{testcase_id}',
        query=('cascade',),
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='delete_note',
        description='Permanently delete a note. Irreversible.',
        input_schema={'type': 'object',
                      'properties': {'note_id': {'type': 'string', 'description': 'The note UUID'}},
                      'required': ['note_id']},
        method='DELETE',
        path='/notes/{note_id}',
    ),
    ToolSpec(
        name='get_vault_item',
        description='Get a single vault item by ID. Returns metadata only (no plaintext credentials); call the reveal endpoint via the UI to fetch decrypted secrets with audit logging.',
        input_schema={'type': 'object',
                      'properties': {'vault_item_id': {'type': 'string', 'description': 'The vault item UUID'}},
                      'required': ['vault_item_id']},
        method='GET',
        path='/vault/{vault_item_id}',
        redact_vault_secrets=True,
    ),
    ToolSpec(
        name='delete_vault_item',
        description='Permanently delete a vault item from an engagement. Irreversible — credential cannot be recovered.',
        input_schema={'type': 'object',
                      'properties': {'vault_item_id': {'type': 'string', 'description': 'The vault item UUID'},
                                     'engagement_id': {'type': 'string',
                                                       'description': 'The engagement UUID (scope confirmation)'}},
                      'required': ['vault_item_id', 'engagement_id']},
        method='DELETE',
        path='/vault/{vault_item_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='delete_cleanup_artifact',
        description='Permanently delete a cleanup artifact from an engagement. Irreversible.',
        input_schema={'type': 'object',
                      'properties': {'cleanup_artifact_id': {'type': 'string', 'description': 'The cleanup artifact UUID'},
                                     'engagement_id': {'type': 'string',
                                                       'description': 'The engagement UUID (scope confirmation)'}},
                      'required': ['cleanup_artifact_id', 'engagement_id']},
        method='DELETE',
        path='/cleanup-artifacts/{cleanup_artifact_id}',
        scope_args=('engagement_id',),
    ),
    ToolSpec(
        name='list_intel_items',
        description='List threat intelligence items (CVEs, advisories, blog posts, news). Supports search across title/CVE/content, type and severity filters, sorting, and pagination.',
        input_schema={'type': 'object',
                      'properties': {'q': {'type': 'string',
                                           'description': 'Search across title, CVE ID, and content'},
                                     'item_type': {'type': 'string',
                                                   'description': 'Filter by intel item type',
                                                   'enum': ['CVE', 'ADVISORY', 'ARTICLE', 'ZINE', 'EXPLOIT', 'OTHER']},
                                     'severity': {'type': 'string',
                                                  'description': 'Filter by severity',
                                                  'enum': ['CRITICAL', 'HIGH', 'MEDIUM', 'LOW', 'INFO']},
                                     'sort_by': {'type': 'string',
                                                 'enum': ['title',
                                                          'created_at',
                                                          'published_at',
                                                          'item_type',
                                                          'severity',
                                                          'source'],
                                                 'description': 'Sort column (default created_at)'},
                                     'sort_order': {'type': 'string',
                                                    'enum': ['asc', 'desc'],
                                                    'description': 'Sort direction (default desc)'},
                                     'limit': {'type': 'integer',
                                               'minimum': 1,
                                               'maximum': 500,
                                               'description': 'Page size (default 50, max 500)'},
                                     'skip': {'type': 'integer',
                                              'minimum': 0,
                                              'description': 'Rows to skip (default 0)'}}},
        method='GET',
        path='/intel/items',
        query='*',
    ),
    ToolSpec(
        name='get_intel_item',
        description='Get full details of a single threat-intel item, including attachments and linked findings/assets/test cases.',
        input_schema={'type': 'object',
                      'properties': {'intel_item_id': {'type': 'string', 'description': 'The intel item UUID'}},
                      'required': ['intel_item_id']},
        method='GET',
        path='/intel/items/{intel_item_id}',
    ),
    ToolSpec(
        name='list_intel_for_entity',
        description="List all threat-intel items that have been linked to a specific finding, test case, or note in RedWire. For free-form lookups like 'is there intel about CVE-2023-12345?' use list_intel_items with a search query instead.",
        input_schema={'type': 'object',
                      'properties': {'entity_type': {'type': 'string',
                                                     'enum': ['finding', 'testcase', 'note'],
                                                     'description': 'Which kind of RedWire resource the intel is linked '
                                                                    'to'},
                                     'entity_id': {'type': 'string',
                                                   'description': 'The UUID of the finding / test case / note'}},
                      'required': ['entity_type', 'entity_id']},
        method='GET',
        path='/intel/by-entity',
        query=('entity_type', 'entity_id'),
    ),
    ToolSpec(
        name='list_intel_feeds',
        description='List configured threat-intel feed sources (RSS, CVE feeds, etc.) with their refresh status.',
        input_schema={'type': 'object', 'properties': {}},
        method='GET',
        path='/intel/feeds',
    ),
    # ── MCP-only read tools (in_app stays False: the in-app chat's tool set
    # is decided separately and these are not part of it) ────────────────
    ToolSpec(
        name='list_infra_items',
        description='List red team infrastructure items (C2 servers, redirectors, phishing hosts, ...): name, type, status, hostname, IP and provider. Needs the infra_view permission. Never includes infrastructure vault secrets.',
        input_schema={'type': 'object',
                      'properties': {'infra_type': {'type': 'string', 'description': 'Only items of this type'},
                                     'status': {'type': 'string', 'description': 'Only items with this status (e.g. ACTIVE)'},
                                     **_PAGE_PROPS,
                                     'limit': {**_PAGE_PROPS['limit'], 'maximum': 200,
                                               'description': 'Page size (default 50, max 200). The result has items and total.'}}},
        method='GET',
        path='/infra/items',
        query=('infra_type', 'status', *_PAGE_ARGS),
        fields=('id', 'name', 'infra_type', 'status', 'hostname', 'ip_address', 'provider', 'region'),
    ),
    ToolSpec(
        name='get_infra_item',
        description='Get one infrastructure item with its notes and the findings, test cases and notes linked to it that you can see. Never includes infrastructure vault secrets.',
        input_schema={'type': 'object',
                      'properties': {'infra_item_id': {'type': 'string', 'description': 'The infra item UUID'}},
                      'required': ['infra_item_id']},
        method='GET',
        path='/infra/items/{infra_item_id}',
    ),
    ToolSpec(
        name='list_infra_domains',
        description='List red team infrastructure domains: name, status (AVAILABLE, IN_USE, BURNED, EXPIRED, RETIRED), registrar, expiry date and auto-renew. Needs the infra_view permission.',
        input_schema={'type': 'object',
                      'properties': {'status': {'type': 'string', 'description': 'Only domains with this status (e.g. BURNED)'},
                                     'expiring_within': {'type': 'integer', 'minimum': 0, 'maximum': 3650,
                                                         'description': 'Only domains expiring within this many days'},
                                     **_PAGE_PROPS,
                                     'limit': {**_PAGE_PROPS['limit'], 'maximum': 200,
                                               'description': 'Page size (default 50, max 200). The result has items and total.'}}},
        method='GET',
        path='/infra/domains',
        query=('status', 'expiring_within', *_PAGE_ARGS),
        fields=('id', 'name', 'status', 'registrar', 'expires_on', 'auto_renew', 'burned_on', 'dns_provider'),
    ),
    ToolSpec(
        name='list_runbooks',
        description='List runbooks (ordered sets of test case templates) you can see: published ones, plus your own drafts and submissions. Search with q.',
        input_schema={'type': 'object',
                      'properties': {'runbook_type': {'type': 'string', 'description': 'Only runbooks of this type'},
                                     **_PAGE_PROPS}},
        method='GET',
        path='/runbooks',
        query=('runbook_type', *_PAGE_ARGS),
        fields=('id', 'name', 'runbook_type', 'status', 'description', 'usage_count', 'updated_at'),
        truncate={'description': 300},
    ),
    ToolSpec(
        name='get_runbook',
        description='Get one runbook with its items (the test case templates it applies, in order).',
        input_schema={'type': 'object',
                      'properties': {'runbook_id': {'type': 'string', 'description': 'The runbook UUID'}},
                      'required': ['runbook_id']},
        method='GET',
        path='/runbooks/{runbook_id}',
    ),
    *_template_history_tools('finding', 'finding template', 'finding-templates', 'template_id'),
    *_template_history_tools('testcase', 'test case template', 'testcase-templates', 'template_id'),
    *_template_history_tools('runbook', 'runbook', 'runbooks', 'runbook_id'),
    ToolSpec(
        name='get_finding_template_drift',
        description=("Whether the finding template a finding was made from has changed since: the template, "
                     "the revision the finding was made from, the template's current revision, and the fields "
                     "changed in between. visible=false (and the rest empty) when the finding wasn't made from "
                     "a template you can see. Needs finding view on the finding's engagement."),
        input_schema={'type': 'object',
                      'properties': {'finding_id': {'type': 'string', 'description': 'The finding UUID'}},
                      'required': ['finding_id']},
        method='GET',
        path='/findings/{finding_id}/template-drift',
        fields=_DRIFT_FIELDS,
        in_app=True,
    ),
    ToolSpec(
        name='get_testcase_template_drift',
        description=("Whether the test case template a test case was made from has changed since: the "
                     "template, the revision the test case was made from, the template's current revision, and "
                     "the fields changed in between. visible=false when it wasn't made from a template you can "
                     "see. Needs test case view on the test case's engagement."),
        input_schema={'type': 'object',
                      'properties': {'testcase_id': {'type': 'string', 'description': 'The test case UUID'}},
                      'required': ['testcase_id']},
        method='GET',
        path='/testcases/{testcase_id}/template-drift',
        fields=_DRIFT_FIELDS,
    ),
    ToolSpec(
        name='list_evidence',
        description="List an engagement's evidence files (attached to it or to its findings / test cases): file name, description, type, size and what it's attached to. Search file name and description with q. Metadata only, not file contents.",
        input_schema={'type': 'object',
                      'properties': {'engagement_id': {'type': 'string', 'description': 'The engagement UUID'}, **_PAGE_PROPS},
                      'required': ['engagement_id']},
        method='GET',
        path='/engagements/{engagement_id}/evidence',
        query=_PAGE_ARGS,
        fields=('id', 'original_filename', 'description', 'mime_type', 'file_size', 'finding_id', 'finding_title',
                'testcase_id', 'testcase_title', 'include_in_report', 'created_at'),
        truncate={'description': 300},
    ),
    ToolSpec(
        name='get_evidence',
        description="Get one evidence file's metadata (name, description, type, size, linked finding / test case). Not the file contents.",
        input_schema={'type': 'object',
                      'properties': {'evidence_id': {'type': 'string', 'description': 'The evidence UUID'}},
                      'required': ['evidence_id']},
        method='GET',
        path='/evidence/{evidence_id}',
    ),
    ToolSpec(
        name='list_clients',
        description='List the clients you can see (name, description, contact, engagement count). Search with q.',
        input_schema={'type': 'object', 'properties': {**_PAGE_PROPS}},
        method='GET',
        path='/clients',
        query=_PAGE_ARGS,
        fields=('id', 'name', 'description', 'parent_id', 'contact_name', 'contact_email', 'engagement_count'),
        truncate={'description': 300},
    ),
    ToolSpec(
        name='get_client',
        description='Get full details of one client.',
        input_schema={'type': 'object',
                      'properties': {'client_id': {'type': 'string', 'description': 'The client UUID'}},
                      'required': ['client_id']},
        method='GET',
        path='/clients/{client_id}',
    ),
    ToolSpec(
        name='list_discussion_threads',
        description='List discussion threads: for an engagement, or for one record in it (resource_type + resource_id, e.g. a finding). Returns title, what it is attached to, resolved state and comment count. Read the comments with list_thread_comments.',
        input_schema={'type': 'object',
                      'properties': {'engagement_id': _OPTIONAL_ENGAGEMENT,
                                     # enum filled from models.discussion.ResourceType below
                                     'resource_type': {'type': 'string',
                                                       'description': 'The kind of record the threads are on'},
                                     'resource_id': {'type': 'string',
                                                     'description': 'The UUID of that record'},
                                     'is_resolved': {'type': 'boolean',
                                                     'description': 'Only resolved (true) or open (false) threads'},
                                     **_PAGE_PROPS}},
        method='GET',
        path='/discussions/threads',
        query=('engagement_id', 'resource_type', 'resource_id', 'is_resolved', *_PAGE_ARGS),
        fields=('id', 'engagement_id', 'resource_type', 'resource_id', 'title', 'is_resolved', 'comment_count',
                'created_by_username', 'created_at'),
    ),
    ToolSpec(
        name='get_discussion_thread',
        description='Get one discussion thread (title, what it is attached to, resolved state, comment count).',
        input_schema={'type': 'object',
                      'properties': {'thread_id': {'type': 'string', 'description': 'The thread UUID'}},
                      'required': ['thread_id']},
        method='GET',
        path='/discussions/threads/{thread_id}',
    ),
    ToolSpec(
        name='list_thread_comments',
        description="List a discussion thread's comments, oldest first. Search the content with q.",
        input_schema={'type': 'object',
                      'properties': {'thread_id': {'type': 'string', 'description': 'The thread UUID'},
                                     **_PAGE_PROPS},
                      'required': ['thread_id']},
        method='GET',
        path='/discussions/comments',
        query=('thread_id', *_PAGE_ARGS),
        fields=('id', 'thread_id', 'content', 'created_by_username', 'created_at', 'is_resolved'),
        truncate={'content': 1000},
    ),
    ToolSpec(
        name='list_calendar_events',
        description='List manual calendar events (meetings, out-of-office, ...) overlapping a date range, by start time. Needs the calendar_view permission. Pass both start_date and end_date (ISO dates, wall-clock) to bound the range. Search the title and description with q.',
        input_schema={'type': 'object',
                      'properties': {'start_date': {'type': 'string', 'description': 'Range start, ISO 8601 (e.g. 2026-01-01)'},
                                     'end_date': {'type': 'string', 'description': 'Range end, ISO 8601'},
                                     **_PAGE_PROPS}},
        method='GET',
        path='/calendar/events',
        query=('start_date', 'end_date', *_PAGE_ARGS),
        fields=('id', 'title', 'description', 'start_time', 'end_time', 'location', 'is_all_day', 'event_type',
                'created_by_username'),
        truncate={'description': 300},
    ),
    ToolSpec(
        name='ai_chat',
        description="Send a message to the built-in AI assistant for cybersecurity advice. Provide context about what you're working on.",
        input_schema={'type': 'object',
                      'properties': {'message': {'type': 'string', 'description': 'The message/question to send'},
                                     'editor_content': {'type': 'string',
                                                        'description': 'Optional: current editor content for context'},
                                     'field_context': {'type': 'object',
                                                       'description': 'Optional: field context (resourceType, '
                                                                      'fieldName)',
                                                       'properties': {'resourceType': {'type': 'string'},
                                                                      'fieldName': {'type': 'string'}}}},
                      'required': ['message']},
        handler='ai_chat',
        calls=(('POST', '/ai/chat'),),
    ),
]

# Enums that mirror a model enum are taken from it, so they can't go stale.
for _spec in TOOLS:
    if _spec.name == "list_engagements":
        _spec.input_schema["properties"]["status"]["enum"] = [s.value for s in EngagementStatus]
    if _spec.name == "list_discussion_threads":
        _spec.input_schema["properties"]["resource_type"]["enum"] = [r.value for r in ResourceType]

BY_NAME: dict[str, ToolSpec] = {t.name: t for t in TOOLS}


def _finding_status_schema(schema: dict, statuses) -> dict:
    """``schema`` with update_finding's status enum set from the configured
    finding statuses (admin-editable, so it can't be a literal here)."""
    prop = schema.get("properties", {}).get("status")
    if prop is None or statuses is None:
        return schema
    labels = ", ".join(f"{k} ({statuses.label(k)})" for k in statuses.keys)
    return {**schema, "properties": {**schema["properties"], "status": {
        **prop, "enum": list(statuses.keys), "description": f"New finding status. One of: {labels}"}}}


def _detection_schema(schema: dict, results) -> dict:
    prop = schema.get("properties", {}).get("detection_result")
    if prop is None or results is None:
        return schema
    labels = ", ".join(f"{k} ({results.label(k)})" for k in results.keys)
    return {**schema, "properties": {**schema["properties"], "detection_result": {
        **prop, "enum": list(results.keys),
        "description": f"Whether the blue team detected it. One of: {labels}"}}}


def _with_statuses(t: "ToolSpec", d: dict, statuses, detection=None) -> dict:
    key = "input_schema" if "input_schema" in d else "parameters"
    if t.name == "update_finding":
        d[key] = _finding_status_schema(d[key], statuses)
    if t.name == "update_testcase":
        d[key] = _detection_schema(d[key], detection)
    return d


def mcp_catalog(finding_statuses=None, detection_results=None) -> list[dict]:
    """What ``GET /ai/tool-registry`` returns to the MCP server."""
    return [_with_statuses(t, asdict(t), finding_statuses, detection_results) for t in TOOLS if t.mcp]


def in_app_tools() -> list[ToolSpec]:
    return [t for t in TOOLS if t.in_app]


def openai_tools(finding_statuses=None, detection_results=None) -> list[dict]:
    """The in-app chat's tool-use array (OpenAI function format)."""
    return [{"type": "function", "function": _with_statuses(t, {
        "name": t.name, "description": t.description, "parameters": t.input_schema,
    }, finding_statuses, detection_results)} for t in in_app_tools()]


# ── Calling a tool's route ───────────────────────────────────────────────
# The MCP server keeps a copy of check_args / plan_request / shape_result
# (it is a separate service and reads only the registry JSON): change both.

_VAULT_SECRET_FIELDS = ("username", "password", "note")


def check_args(input_schema: Optional[dict], args: dict) -> None:
    """GHSA-q4x9-5gmc-fxh5: model-supplied ids are put into URL paths, so a
    value like ``../admin/users`` would reach another route. Every ``*_id``
    argument must be a UUID, unless its schema gives a ``pattern``, which is
    checked instead."""
    import uuid as _uuid
    props = (input_schema or {}).get("properties") or {}
    for k, v in args.items():
        pattern = (props.get(k) or {}).get("pattern")
        if pattern:
            if v is not None and not (isinstance(v, str) and re.fullmatch(pattern, v)):
                raise ValueError(f"argument {k!r}={v!r} doesn't match {pattern}")
            continue
        if not k.endswith("_id") or v is None or v == "":
            continue
        if not isinstance(v, str):
            raise ValueError(f"argument {k!r} must be a UUID string")
        try:
            _uuid.UUID(v)
        except (ValueError, AttributeError):
            raise ValueError(f"argument {k!r}={v!r} is not a valid UUID")


def plan_request(spec: dict, args: dict) -> tuple[str, str, dict, Optional[dict]]:
    """``(method, path, query, body)`` for one call of a route tool: path
    placeholders and query arguments filled from ``args``; for POST/PUT the
    rest of the arguments are the JSON body."""
    check_args(spec.get("input_schema"), args)
    method, path = spec["method"], spec["path"]
    path_args = set(re.findall(r"{(\w+)}", path))
    for name in path_args:
        if not args.get(name):
            raise ValueError(f"argument {name!r} is required")
        value = str(args[name])
        if "/" in value or ".." in value or "?" in value or "#" in value:
            raise ValueError(f"argument {name!r}={value!r} can't be part of a path")
        path = path.replace("{" + name + "}", value)
    props = (spec.get("input_schema") or {}).get("properties") or {}
    query_args = set(props) if spec.get("query") == "*" else set(spec.get("query") or ())
    rename = spec.get("query_rename") or {}
    params = {rename.get(a, a): args[a] for a in query_args if args.get(a) is not None}
    for a in query_args:  # a schema default stands in for an argument left out
        if args.get(a) is None and "default" in (props.get(a) or {}):
            params[rename.get(a, a)] = props[a]["default"]
    if method in ("GET", "DELETE"):
        return method, path, params, None
    skip = (path_args | query_args | set(spec.get("scope_args") or ())) - set(spec.get("body_keeps") or ())
    return method, path, params, {k: v for k, v in args.items() if k not in skip}


def shape_result(spec: dict, result):
    """Keep ``fields`` of each row (of ``items`` for a page), cut the
    ``truncate`` fields, and for ``redact_vault_secrets`` drop the secret
    fields (GHSA-q4x9-5gmc-fxh5 b1: never hand plaintext credentials to the
    model); everything else passes through."""
    keep, cut = spec.get("fields") or (), spec.get("truncate") or {}
    redact = spec.get("redact_vault_secrets")
    if not keep and not cut and not redact:
        return result

    def row(r):
        if not isinstance(r, dict):
            return r
        out = {k: r.get(k) for k in keep} if keep else dict(r)
        if redact:
            out = {k: v for k, v in out.items() if k not in _VAULT_SECRET_FIELDS}
            out["_redacted"] = "secret fields hidden from AI assistant; view in UI"
        for k, n in cut.items():
            if isinstance(out.get(k), str) and len(out[k]) > n:
                out[k] = out[k][:n] + "…"
        return out

    if isinstance(result, dict) and isinstance(result.get("items"), list):
        return {**result, "items": [row(r) for r in result["items"]]}
    if isinstance(result, list):
        return [row(r) for r in result]
    return row(result)
