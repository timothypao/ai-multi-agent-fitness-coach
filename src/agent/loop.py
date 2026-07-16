"""Hand-written agent loop. No tool_runner — we own the whole loop so
termination (a validated submit_block call) and grounding enforcement are
explicit and easy to audit, not hidden behind an SDK helper.

Workflow prescription (WORKFLOW in prompts.py) is a deliberate v1 tradeoff: a
scripted gather-then-synthesize sequence buys reliability now, at the cost of
flexibility a more open-ended agent would have. Loosen it later via evals
once there's a baseline to regress against — don't loosen it up front on
guesswork.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

import anthropic

from . import schema
from .mcp_bridge import MCPBridge
from .prompts import SYSTEM_PROMPT
from .trace import Trace

MODEL = "claude-opus-4-8"
MAX_TOKENS = 8000
MAX_ITERS = 20      # the prescribed workflow can use 6-9 tool calls before synthesis;
                     # 12 was marginal in practice, so this has real headroom.
MAX_REMINDERS = 2    # cap on end_turn-without-submit nudges so that path can't
                     # silently consume the whole iteration budget — see below.


class AgentRunError(RuntimeError):
    """Raised when the loop terminates without a validated submit_block call."""


def _tool_use_blocks(response) -> List[Any]:
    return [b for b in response.content if b.type == "tool_use"]


def _error_result(tool_use_id: str, message: str) -> Dict[str, Any]:
    return {
        "type": "tool_result", "tool_use_id": tool_use_id,
        "content": message, "is_error": True,
    }


def _ok_result(tool_use_id: str, content: Any) -> Dict[str, Any]:
    import json
    text = content if isinstance(content, str) else json.dumps(content, default=str)
    return {"type": "tool_result", "tool_use_id": tool_use_id, "content": text}


def run(question: str, client: anthropic.Anthropic | None = None) -> Dict[str, Any]:
    """Run the agent to completion. Returns the validated submit_block payload
    (with trace_ref filled in). Raises AgentRunError on any failure path —
    max-iterations, reminder budget exhausted, or an unrecoverable transport
    error — always with a written trace for post-mortem."""
    client = client or anthropic.Anthropic()
    trace = Trace(question)
    bridge = MCPBridge()
    try:
        tools = bridge.anthropic_tool_schemas() + [schema.SUBMIT_BLOCK_TOOL]
        messages: List[Dict[str, Any]] = [{"role": "user", "content": question}]
        reminders = 0

        for i in range(MAX_ITERS):
            with client.messages.stream(
                model=MODEL,
                max_tokens=MAX_TOKENS,
                system=SYSTEM_PROMPT,
                tools=tools,
                thinking={"type": "adaptive"},
                output_config={"effort": "high"},
                messages=messages,
            ) as stream:
                response = stream.get_final_message()
            trace.model_turn(i, response)

            if response.stop_reason not in ("tool_use", "end_turn"):
                # pause_turn / max_tokens / refusal etc. — not a state this loop
                # knows how to resume; fail loudly rather than guess.
                trace.failure("unhandled_stop_reason", response.stop_reason)
                raise AgentRunError(f"unhandled stop_reason: {response.stop_reason}")

            if response.stop_reason == "end_turn":
                reminders += 1
                trace.reminder(i, reminders)
                if reminders > MAX_REMINDERS:
                    trace.failure(
                        "end_turn_without_submit",
                        f"model stopped without calling submit_block {reminders} times",
                    )
                    raise AgentRunError(
                        f"model ended its turn without calling submit_block "
                        f"{reminders} times (cap={MAX_REMINDERS}); giving up rather "
                        f"than silently burning the iteration budget"
                    )
                messages.append({"role": "assistant", "content": response.content})
                messages.append({
                    "role": "user",
                    "content": (
                        "<system-reminder>You must produce your answer only by "
                        "calling submit_block — you have not done so yet. If you "
                        "have gathered enough grounded evidence, call it now.</system-reminder>"
                    ),
                })
                continue

            # stop_reason == "tool_use"
            messages.append({"role": "assistant", "content": response.content})
            tool_results = []
            terminated = False
            final_payload = None

            for tb in _tool_use_blocks(response):
                if tb.name == "submit_block":
                    ok, errors = schema.validate(tb.input, trace.called_tools)
                    trace.tool_call(i, tb.name, tb.id, tb.input)
                    trace.tool_result(i, tb.id, {"ok": ok, "errors": errors}, is_error=not ok)
                    if ok:
                        final_payload = dict(tb.input)
                        final_payload["generated_at"] = datetime.now(timezone.utc).isoformat()
                        final_payload["trace_ref"] = trace.trace_ref
                        terminated = True
                        break
                    tool_results.append(_error_result(
                        tb.id,
                        "submit_block validation failed — fix and resubmit:\n"
                        + "\n".join(f"- {e}" for e in errors),
                    ))
                    continue

                trace.tool_call(i, tb.name, tb.id, tb.input)
                try:
                    out = bridge.call(tb.name, tb.input)
                    trace.tool_result(i, tb.id, out)
                    tool_results.append(_ok_result(tb.id, out))
                except Exception as e:  # noqa: BLE001 — deliberately broad: any
                    # MCP/transport failure becomes a structured, recoverable
                    # tool_result rather than crashing the run.
                    msg = f"{type(e).__name__}: {e}"
                    trace.tool_result(i, tb.id, {"error": msg}, is_error=True)
                    tool_results.append(_error_result(tb.id, msg))

            if terminated:
                trace.final(final_payload)
                return final_payload

            messages.append({"role": "user", "content": tool_results})

        trace.failure("max_iterations_without_submit", f"MAX_ITERS={MAX_ITERS} exhausted")
        raise AgentRunError(
            f"exhausted MAX_ITERS={MAX_ITERS} without a validated submit_block call"
        )
    finally:
        bridge.close()
        trace.close()
