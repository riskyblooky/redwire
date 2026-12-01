"""Response models for /ai."""

from __future__ import annotations

from typing import Any, Literal, Optional, Union

from pydantic import ConfigDict

from schemas.base import ResponseModel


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
