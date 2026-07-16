"""Bridges the agent loop to the stdio MCP server: spawns it, lists tools as
Anthropic tool schemas, and dispatches tool_use calls to it.

The agent loop is synchronous (a plain `for` loop over blocking Anthropic
calls); the MCP client SDK is async-only. This module owns the one place that
crosses that boundary.

Implementation note: the stdio_client/ClientSession async context managers
must be entered AND exited from the SAME asyncio Task — anyio's cancel scopes
are task-affine, and calling __aenter__/__aexit__ via separate
`run_coroutine_threadsafe` submissions (even on the same loop) can land them
in different Tasks and raise "Attempted to exit cancel scope in a different
task than it was entered in" on shutdown. So the whole session lifecycle
(connect, serve tool calls, disconnect) runs as ONE coroutine on a background
loop; the synchronous `call()`/`close()` API hands work to it via a thread-safe
queue and blocks on a `concurrent.futures.Future` for the result.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import sys
import threading
from typing import Any, Dict, List, Optional

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


class MCPBridge:
    """Owns one MCP stdio session for the lifetime of an agent run."""

    def __init__(self):
        self._loop = asyncio.new_event_loop()
        self._ready: "concurrent.futures.Future[List[Any]]" = concurrent.futures.Future()
        self._req_q: Optional[asyncio.Queue] = None
        self._thread = threading.Thread(target=self._thread_main, daemon=True)
        self._thread.start()
        # Blocks until the worker has connected and listed tools, or raises
        # whatever connection error the worker hit.
        self._tools = self._ready.result()

    def _thread_main(self) -> None:
        asyncio.set_event_loop(self._loop)
        try:
            self._loop.run_until_complete(self._worker())
        finally:
            self._loop.close()

    async def _worker(self) -> None:
        self._req_q = asyncio.Queue()
        params = StdioServerParameters(command=sys.executable, args=["-m", "src.mcp_server.server"])
        try:
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tools = (await session.list_tools()).tools
                    if not self._ready.done():
                        self._ready.set_result(tools)
                    while True:
                        item = await self._req_q.get()
                        if item is None:  # shutdown sentinel
                            break
                        name, arguments, fut = item
                        try:
                            result = await session.call_tool(name, arguments)
                            if not fut.done():
                                fut.set_result(result)
                        except Exception as e:  # noqa: BLE001
                            if not fut.done():
                                fut.set_exception(e)
        except Exception as e:  # noqa: BLE001
            if not self._ready.done():
                self._ready.set_exception(e)

    def anthropic_tool_schemas(self) -> List[Dict[str, Any]]:
        """MCP tool definitions -> Anthropic Messages API `tools` entries."""
        return [
            {"name": t.name, "description": t.description or "", "input_schema": t.inputSchema}
            for t in self._tools
        ]

    def call(self, name: str, arguments: Dict[str, Any]) -> Any:
        """Call an MCP tool synchronously; returns the parsed JSON result.

        Raises on both transport errors and tool-reported errors (isError) so
        the caller has one place to catch and convert to a structured
        tool_result — see loop.py.
        """
        fut: "concurrent.futures.Future[Any]" = concurrent.futures.Future()
        assert self._req_q is not None, "MCPBridge not connected"
        self._loop.call_soon_threadsafe(self._req_q.put_nowait, (name, arguments, fut))
        result = fut.result()

        text = "".join(c.text for c in result.content if hasattr(c, "text"))
        if result.isError:
            raise RuntimeError(text or f"tool '{name}' reported an error with no message")
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            return {"raw_text": text}

    def close(self) -> None:
        if self._req_q is not None:
            self._loop.call_soon_threadsafe(self._req_q.put_nowait, None)
        self._thread.join(timeout=10)
