"""Dispatches each training-log file to its layout parser.

Layouts whose parser isn't built yet are reported (so coverage is honest) and
skipped — they slot in here as they land.
"""
from __future__ import annotations

from pathlib import Path
from typing import Callable, Dict, List, Tuple

from ..records import SessionRec
from . import (
    layout_candito,
    layout_idriss,
    layout_juggernaut,
    layout_mikey_pyon,
    layout_nuckols,
    layout_prs,
    layout_standard_block,
)
from .sheets_registry import LAYOUT_BY_FILE

# layout key -> parser callable. Missing keys = not yet implemented.
_PARSERS: Dict[str, Callable[[Path], List[SessionRec]]] = {
    "standard_block": layout_standard_block.parse,
    "candito": layout_candito.parse,
    "nuckols": layout_nuckols.parse,
    "juggernaut": layout_juggernaut.parse,
    "idriss": layout_idriss.parse,
    "prs": layout_prs.parse,
    "mikey_pyon": layout_mikey_pyon.parse,
}


def parse_all(sheets_dir) -> Tuple[List[SessionRec], List[str]]:
    """Parse every registered file. Returns (sessions, list_of_skipped_notes)."""
    sheets_dir = Path(sheets_dir)
    sessions: List[SessionRec] = []
    skipped: List[str] = []
    for filename, layout in LAYOUT_BY_FILE.items():
        path = sheets_dir / filename
        if not path.exists():
            skipped.append(f"{layout}: MISSING FILE {filename}")
            continue
        parser = _PARSERS.get(layout)
        if parser is None:
            skipped.append(f"{layout}: parser not implemented ({filename})")
            continue
        sessions.extend(parser(path))
    return sessions, skipped
