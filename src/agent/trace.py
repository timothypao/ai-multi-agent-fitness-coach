"""JSONL step logger for an agent run.

One record per model turn, tool call, tool result, and the final outcome
(success or failure), written to traces/<ISO>.jsonl as the run progresses (not
buffered — a crash mid-run still leaves a readable partial trace). Also tracks
which MCP tools were actually invoked, since that set is what
schema.validate_grounding() checks every citation against.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Set

from .. import paths

TRACE_DIR = paths.ROOT / "traces"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _block_to_dict(block: Any) -> Dict[str, Any]:
    if hasattr(block, "model_dump"):
        return block.model_dump()
    return {"repr": repr(block)}


class Trace:
    def __init__(self, question: str, run_dir: Path = TRACE_DIR):
        run_dir.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.path = run_dir / f"{stamp}.jsonl"
        self._f = open(self.path, "a", encoding="utf-8")
        self.called_tools: Set[str] = set()
        self._write({"type": "run_start", "question": question})

    def _write(self, record: Dict[str, Any]) -> None:
        record["ts"] = _now_iso()
        self._f.write(json.dumps(record, default=str) + "\n")
        self._f.flush()

    def model_turn(self, iteration: int, response: Any) -> None:
        self._write({
            "type": "model_turn",
            "iteration": iteration,
            "stop_reason": response.stop_reason,
            "content": [_block_to_dict(b) for b in response.content],
            "usage": _block_to_dict(response.usage) if response.usage else None,
        })

    def tool_call(self, iteration: int, name: str, tool_use_id: str, tool_input: Any) -> None:
        if name != "submit_block":
            self.called_tools.add(name)
        self._write({
            "type": "tool_call", "iteration": iteration,
            "name": name, "tool_use_id": tool_use_id, "input": tool_input,
        })

    def tool_result(self, iteration: int, tool_use_id: str, result: Any, is_error: bool = False) -> None:
        self._write({
            "type": "tool_result", "iteration": iteration,
            "tool_use_id": tool_use_id, "is_error": is_error, "result": result,
        })

    def reminder(self, iteration: int, count: int) -> None:
        self._write({"type": "reminder", "iteration": iteration, "reminder_count": count})

    def final(self, payload: Dict[str, Any]) -> None:
        self._write({"type": "final", "payload": payload})

    def failure(self, reason: str, detail: str = "") -> None:
        self._write({"type": "failure", "reason": reason, "detail": detail})

    @property
    def trace_ref(self) -> str:
        return str(self.path.relative_to(paths.ROOT))

    def close(self) -> None:
        self._f.close()
