"""The in-app chat's tools, run as the REST calls they name.

Each in-app tool in ``utils.ai_tool_registry`` names a route (or several,
``compose``). The chat calls that route in-process, through the whole app
(middleware, auth, permissions, response model), with the caller's own
credentials: so a tool answers exactly what the same user would get from the
REST API or the MCP server, and there is no second, hand-written copy of the
queries and permission checks to drift from it.
"""

from __future__ import annotations

from typing import Any, Optional

import httpx
from fastapi import Request

from utils.ai_tool_registry import BY_NAME, plan_request, shape_result

# What identifies the caller and where they came from; nothing else of the
# chat request is passed on.
_FORWARD = ("authorization", "cookie", "x-real-ip", "x-forwarded-for", "user-agent")


class ToolCallError(Exception):
    """The route refused or failed: its status and ``detail``."""

    def __init__(self, status_code: int, detail: Any):
        super().__init__(f"{status_code}: {detail}")
        self.status_code = status_code
        self.detail = detail


class ToolCaller:
    """Calls tool routes as the user of ``request``. Built when the request
    arrives: the chat runs its tools later, from inside the stream."""

    def __init__(self, headers: dict[str, str], client: Optional[tuple[str, int]]):
        self._headers = headers
        self._client = client or ("127.0.0.1", 0)

    @classmethod
    def from_request(cls, request: Request) -> "ToolCaller":
        headers = {k: v for k, v in request.headers.items() if k.lower() in _FORWARD}
        client = (request.client.host, request.client.port) if request.client else None
        return cls(headers, client)

    async def _call(self, http: httpx.AsyncClient, method: str, path: str,
                    params: dict, body: Optional[dict]) -> Any:
        resp = await http.request(method, path, params=params or None, json=body)
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise ToolCallError(resp.status_code, detail)
        if resp.status_code == 204 or not resp.content:
            return None
        return resp.json()

    async def run(self, name: str, args: dict) -> Any:
        spec = BY_NAME.get(name)
        if spec is None or not spec.in_app:
            raise ToolCallError(400, f"Unknown tool: {name}")
        from dataclasses import asdict

        import main
        d = asdict(spec)
        transport = httpx.ASGITransport(app=main.app, client=self._client, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://redwire.internal",
                                     headers=self._headers, timeout=60) as http:
            if spec.compose:
                out = {}
                for key, method, path, query in spec.compose:
                    sub = {"method": method, "path": path, "query": tuple(query),
                           "input_schema": d["input_schema"]}
                    out[key] = await self._call(http, *plan_request(sub, args))
                return out
            if not spec.method:
                raise ToolCallError(400, f"Tool {name} has no route")
            result = await self._call(http, *plan_request(d, args))
        return shape_result(d, result)
