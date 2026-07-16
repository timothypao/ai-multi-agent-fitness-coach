"""CLI entry point.

    python -m src.agent.run "What should my next training block be?"
    python -m src.agent.run "What should my next block be if I'm prioritizing running?"

Prints the validated submit_block JSON to stdout. Requires Anthropic
credentials on the environment (ANTHROPIC_API_KEY, or an `ant auth login`
profile) — this module does not run without a live model.
"""
from __future__ import annotations

import json
import sys

from .loop import AgentRunError, run


def main() -> None:
    question = " ".join(sys.argv[1:]) or "What should my next training block be?"
    try:
        result = run(question)
    except AgentRunError as e:
        print(f"agent run failed: {e}", file=sys.stderr)
        sys.exit(1)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
