"""The agent's output contract: the submit_block tool definition + a grounding
validator.

submit_block is the agent's ONLY output sink and the loop's termination signal
(see loop.py) — not part of the MCP server. `strict: true` gets us API-side
structural validation for free (required fields, types, enums). What the API
cannot check is semantic: whether a cited grounded_in.tool was actually called
during this run. That's the one thing validate() checks, because a
recommendation whose grounding names a tool the agent never invoked is exactly
the fabrication this whole design exists to prevent.
"""
from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple

TOOL_NAMES = [
    "get_exercise_history",
    "get_progression",
    "get_training_load",
    "get_recent_blocks",
]

_GROUNDED_IN_ITEM = {
    "type": "object",
    "properties": {
        "tool": {"type": "string", "enum": TOOL_NAMES},
        "args_summary": {
            "type": "string",
            "description": "Short human-readable summary of the args used in the "
            "cited call, e.g. \"exercise=squat, start_date=2025-01-01\".",
        },
        "evidence": {
            "type": "string",
            "description": "The specific fact from that tool's result that "
            "justifies the claim, e.g. \"stall_analysis.is_stalled=true; "
            "recent 147.6kg vs prior 200.1kg\".",
        },
    },
    "required": ["tool", "args_summary", "evidence"],
    "additionalProperties": False,
}

_RECOMMENDATION_ITEM = {
    "type": "object",
    "properties": {
        "id": {"type": "string"},
        "type": {
            "type": "string",
            "enum": [
                "exercise_progression", "volume", "intensity", "deload",
                "accessory", "conditioning", "recovery",
            ],
        },
        "target": {"type": "string"},
        "claim": {"type": "string"},
        "reasoning": {"type": "string"},
        "grounded_in": {"type": "array", "items": _GROUNDED_IN_ITEM},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "depends_on": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["id", "type", "target", "claim", "reasoning", "grounded_in",
                 "confidence", "depends_on"],
    "additionalProperties": False,
}

_UNCERTAINTY_ITEM = {
    "type": "object",
    "properties": {
        "issue": {"type": "string"},
        "detail": {"type": "string"},
        "affects": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["issue", "detail", "affects"],
    "additionalProperties": False,
}

OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "schema_version": {"type": "string", "enum": ["1.0"]},
        "generated_at": {"type": "string", "description": "ISO 8601 UTC timestamp"},
        "athlete_question": {"type": "string"},
        "block_overview": {
            "type": "object",
            "properties": {
                "duration_weeks": {"type": "integer"},
                "primary_focus": {"type": "string"},
                "rationale": {"type": "string"},
                "grounded_in": {"type": "array", "items": _GROUNDED_IN_ITEM},
            },
            "required": ["duration_weeks", "primary_focus", "rationale", "grounded_in"],
            "additionalProperties": False,
        },
        "recommendations": {"type": "array", "items": _RECOMMENDATION_ITEM},
        "flagged_uncertainties": {"type": "array", "items": _UNCERTAINTY_ITEM},
        "unresolved_questions": {"type": "array", "items": {"type": "string"}},
        "trace_ref": {"type": "string"},
    },
    "required": [
        "schema_version", "generated_at", "athlete_question", "block_overview",
        "recommendations", "flagged_uncertainties", "unresolved_questions", "trace_ref",
    ],
    "additionalProperties": False,
}

SUBMIT_BLOCK_TOOL = {
    "name": "submit_block",
    "description": (
        "Submit the final training-block recommendation. Call this EXACTLY ONCE, "
        "as your final action, once you have gathered enough grounded evidence. "
        "This is the only way to produce your answer."
    ),
    "strict": True,
    "input_schema": OUTPUT_SCHEMA,
}


def validate_grounding(payload: Dict[str, Any], called_tools: Set[str]) -> List[str]:
    """Semantic check the API's strict schema cannot do: every grounded_in.tool
    must name a tool actually invoked earlier in this run. Returns a list of
    human-readable errors (empty = passes). Structural correctness (required
    fields, enums, types) is already guaranteed by strict tool use."""
    errors: List[str] = []

    def _check(label: str, grounded_in: List[dict]) -> None:
        if not grounded_in:
            errors.append(f"{label}: grounded_in is empty — every claim needs grounding")
            return
        for j, g in enumerate(grounded_in):
            tool = g.get("tool")
            if tool not in called_tools:
                errors.append(
                    f"{label}.grounded_in[{j}]: cites tool '{tool}', which was never "
                    f"called this run (tools actually called: {sorted(called_tools)}). "
                    f"Ungrounded claims are not allowed — either call {tool} first, or "
                    f"remove/revise this claim to cite a tool you actually called."
                )

    _check("block_overview", payload.get("block_overview", {}).get("grounded_in", []))
    for i, rec in enumerate(payload.get("recommendations", [])):
        _check(f"recommendations[{i}] (id={rec.get('id')})", rec.get("grounded_in", []))

    if not payload.get("recommendations"):
        errors.append("recommendations is empty — the block must contain at least one recommendation")

    return errors


def validate(payload: Dict[str, Any], called_tools: Set[str]) -> Tuple[bool, List[str]]:
    errors = validate_grounding(payload, called_tools)
    return (len(errors) == 0, errors)
