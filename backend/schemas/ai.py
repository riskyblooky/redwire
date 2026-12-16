"""Response models for /ai."""

from __future__ import annotations

from typing import Any, Literal, Optional, Union

from pydantic import ConfigDict

from schemas.base import ResponseModel
from pydantic import BaseModel
from pydantic import Field
from schemas._field_limits import ENUM_STR, IDENTIFIER, LONG_TEXT, NAME, SHORT_TEXT, SLUG, TITLE, URL, UUID_FIELD


class ToolCatalogEntry(ResponseModel):
    """One AI tool and how it calls the REST API (utils/ai_tool_registry.ToolSpec)."""
    name: str
    description: str
    input_schema: dict[str, Any]
    method: Optional[str] = None
    path: Optional[str] = None
    query: Union[list[str], str] = []
    query_rename: dict[str, str] = {}
    body_keeps: list[str] = []
    scope_args: list[str] = []
    handler: Optional[str] = None
    calls: list[Any] = []
    compose: list[Any] = []  # (key, method, path, query_args) per part
    fields: list[str] = []
    truncate: dict[str, int] = {}
    redact_vault_secrets: bool = False
    taxonomy: dict[str, Any] = {}
    mcp: bool = True
    in_app: bool = False


class ToolCatalog(ResponseModel):
    tools: list[ToolCatalogEntry]


class AiStatus(ResponseModel):
    enabled: bool
    model: str
    chatbot_enabled: bool
    mcp_enabled: bool
    write_tools_enabled: bool
    mcp_url: str


class AiSettings(ResponseModel):
    """Stored as strings ("true"/"false", numbers as text, "" when unset);
    ``ai_api_key`` is masked."""
    ai_enabled: Optional[str] = None
    ai_api_key: str
    ai_api_url: Optional[str] = None
    ai_default_model: Optional[str] = None
    ai_tls_verify: Optional[str] = None
    ai_custom_headers: Optional[str] = None
    ai_request_timeout_seconds: Optional[str] = None
    ai_extra_query: Optional[str] = None
    ai_streaming_enabled: Optional[str] = None
    chatbot_enabled: Optional[str] = None
    mcp_enabled: Optional[str] = None
    ai_write_tools_enabled: Optional[str] = None
    ai_max_context_tokens: Optional[str] = None
    ai_compact_keep_recent_turns: Optional[str] = None
    ai_compact_threshold_pct: Optional[str] = None
    mcp_url: str


class ModelList(ResponseModel):
    models: list[str]


class ToolApproval(ResponseModel):
    call_id: str
    decision: Literal["approve", "deny"]


class McpHealth(ResponseModel):
    """The MCP server's own /health body, passed through (or offline)."""
    model_config = ConfigDict(extra="allow")
    status: str
    service: Optional[str] = None


class McpTool(ResponseModel):
    name: str
    description: str


class McpToolList(ResponseModel):
    tools: list[McpTool]


class McpToolResult(ResponseModel):
    result: Any


class FieldExamples(ResponseModel):
    """Each example is ``{"title": ..., <field>: <text>}``."""
    resource_type: str
    field: str
    examples: list[dict[str, Optional[str]]]



class ChatMessage(BaseModel):
    # GHSA-q4x9-5gmc-fxh5: constrain to user/assistant so a client can't
    # inject role="system" or role="tool" via the request body.
    role: Literal["user", "assistant"]
    content: str = Field(..., max_length=LONG_TEXT)


class ChatRequest(BaseModel):
    messages: list[ChatMessage]
    # "generate" (default) writes/edits field content; "review" runs the
    # bundled readability/AI-slop skill over editor_content and returns a
    # critique (never a rewrite). Editor path only; ignored for the chatbot.
    mode: str = Field("generate", max_length=ENUM_STR)
    editor_content: str = Field("", max_length=LONG_TEXT)
    # Optional excerpt the user highlighted in the editor. When present the
    # editor prompt tells the model to act on this text only and return just
    # its replacement (see the /chat handler). Same 64KB transport cap as
    # editor_content; truncated to 8000 chars before it reaches the prompt.
    editor_selection: str = Field("", max_length=LONG_TEXT)
    field_context: Optional[dict] = None  # { resourceType, fieldName }
    # Optional structured, read-only facts about the record being edited
    # (title / severity / CVSS / status / …), rendered into a context block in
    # the editor system prompt. Client-supplied; the editor path has no tools
    # so it can only shape the user's own output. Key count and value length
    # are bounded in _render_editor_entity_context.
    entity_context: Optional[dict] = None


DraftResourceType = Literal[
    "finding", "testcase", "finding_template", "testcase_template",
    "report_section", "report_layout_template_section", "runbook_template", "engagement",
]


class DraftRequest(BaseModel):
    """POST /ai/draft: draft one field of a record (utils/ai_draft.py).

    ``resource_id`` names the saved record, loaded server-side under its own
    GET's view check: the record for most types, the section for
    ``report_section``, the layout template for
    ``report_layout_template_section`` (its sections are re-created on save,
    so they have no stable id). Without it (a new record, an unsaved
    section) the draft works from ``record_context``, the author's unsaved
    form values, plus ``engagement_id`` for an unsaved report section."""
    resource_type: DraftResourceType
    resource_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    field: str = Field(..., min_length=1, max_length=IDENTIFIER)
    instruction: Optional[str] = Field(None, max_length=SHORT_TEXT)
    current_text: Optional[str] = Field(None, max_length=LONG_TEXT)
    engagement_id: Optional[str] = Field(None, max_length=UUID_FIELD)
    section_title: Optional[str] = Field(None, max_length=TITLE)
    # Label → value; key count and value length are capped when rendered
    # (utils/ai_draft.render_client_context), as entity_context is for chat.
    record_context: Optional[dict] = None


class AiSettingsUpdate(BaseModel):
    ai_enabled: Optional[str] = Field(None, max_length=8)
    # Widened from 512 to 8192: some corporate deployments authenticate
    # against internal AI proxies with signed JWTs (~700-1500 chars) or
    # long-lived opaque bearers. 8192 is arbitrary but well above what
    # any reasonable auth token needs, and the underlying DB column is
    # already TEXT so there's no schema constraint to relax.
    ai_api_key: Optional[str] = Field(None, max_length=8192)
    ai_api_url: Optional[str] = Field(None, max_length=URL)
    ai_default_model: Optional[str] = Field(None, max_length=NAME)
    # Per-provider toggle to skip TLS certificate verification on the
    # AI-API HTTP client. Same shape and use case as ldap_tls_verify:
    # some operators point RedWire at an internal AI gateway with a
    # self-signed / private-CA cert and can't easily install the CA
    # into the backend image. "false" disables verification. Default
    # "true" (verify).
    ai_tls_verify: Optional[str] = Field(None, max_length=8)
    # JSON object string mapping header name → value. Merged into every
    # outbound httpx request against ai_api_url (fetch-models, chat,
    # summarizer). Custom names override the built-in Authorization
    # header case-insensitively so admins can plug in providers whose
    # auth uses X-API-Key / api-key / x-goog-api-key etc. Bounded to
    # keep an over-generous KV row from producing an oversized request
    # or a huge parsed dict. See _ai_custom_headers for the guard set.
    ai_custom_headers: Optional[str] = Field(None, max_length=16384)
    # Request timeout (seconds) for the chat / tool-use / summarizer
    # calls. Local Ollama on CPU can legitimately take 3-5 minutes;
    # the built-in 120s default kills those mid-flight. Bounded [5,
    # 600] to prevent both a stray "0" from tightening it to unusable
    # and a runaway value from wedging the worker on a hung upstream.
    ai_request_timeout_seconds: Optional[str] = Field(None, max_length=8)
    # JSON object of extra query parameters merged onto every AI-API
    # request URL. Common use: Azure OpenAI needs ?api-version=... on
    # every path. Users can put params on the base URL for endpoints
    # where our code appends nothing, but that breaks for /models,
    # /chat/completions, etc. — this KV formalises it. Same guard
    # shape as ai_custom_headers.
    ai_extra_query: Optional[str] = Field(None, max_length=4096)
    # Streaming toggle. Some corporate proxies strip SSE. When "false"
    # the chat handler falls back to a non-streaming POST and returns
    # the full response as a single SSE ``chunk`` event, so the
    # frontend contract is unchanged. Default "true".
    ai_streaming_enabled: Optional[str] = Field(None, max_length=8)
    chatbot_enabled: Optional[str] = Field(None, max_length=8)
    mcp_enabled: Optional[str] = Field(None, max_length=8)
    # GHSA-q4x9-5gmc-fxh5 (a2): admin toggle for write-capable MCP tools.
    # Default false — keep off unless per-call user confirmation lands.
    ai_write_tools_enabled: Optional[str] = Field(None, max_length=8)
    # GHSA-f4j9-gvm9-frjw follow-up: token-budget compaction settings.
    # Numeric strings so they share the existing AiSetting (key, value)
    # KV shape; coerced in the chat handler.
    ai_max_context_tokens: Optional[str] = Field(None, max_length=8)
    ai_compact_keep_recent_turns: Optional[str] = Field(None, max_length=4)
    ai_compact_threshold_pct: Optional[str] = Field(None, max_length=4)


class ToolApprovalDecisionBody(BaseModel):
    decision: Literal["approve", "deny"]


class McpCallToolRequest(BaseModel):
    tool_name: str = Field(..., max_length=SLUG)
    arguments: dict = {}


# ── admin-customisable prompts (utils/ai_prompts.py) ────────────────────

from schemas.base import Instant  # noqa: E402
from utils.ai_prompts import PROMPT_MAX_LENGTH  # noqa: E402


class AiPrompt(ResponseModel):
    """One prompt: its shipped default and the admin's override (None when
    the default is in use)."""
    key: str
    group: str
    label: str
    description: str
    default: str
    override: Optional[str] = None
    updated_at: Optional[Instant] = None
    # The last editor (names filled in by utils.user_refs).
    updated_by: Optional[str] = None
    updated_by_username: Optional[str] = None
    updated_by_full_name: Optional[str] = None
    updated_by_profile_photo: Optional[str] = None


class AiPromptPlaceholder(ResponseModel):
    name: str
    description: str


class AiPromptCatalog(ResponseModel):
    prompts: list[AiPrompt]
    placeholders: list[AiPromptPlaceholder]
    max_length: int


class AiPromptUpdate(BaseModel):
    """PUT /ai/prompts/{prompt_key}: the override text. Placeholders are
    replaced from a fixed whitelist, nothing else in it is interpreted."""
    text: str = Field(..., min_length=1, max_length=PROMPT_MAX_LENGTH)
