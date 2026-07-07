"""Thin openpyxl helpers shared by the Excel layout parsers.

``data_only=True`` is essential: the Lift Vault / Candito sheets are formula
driven, and we want the *computed* values, not the formula strings.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import openpyxl


def load_grid(path, sheet_name: str) -> Dict[Tuple[int, int], Any]:
    """Return a sparse {(row, col): value} dict (0-based indices) for a sheet."""
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    ws = wb[sheet_name]
    grid: Dict[Tuple[int, int], Any] = {}
    for r, row in enumerate(ws.iter_rows(values_only=True)):
        for c, val in enumerate(row):
            if val is not None and not (isinstance(val, str) and val.strip() == ""):
                grid[(r, c)] = val
    wb.close()
    return grid


def sheet_names(path) -> List[str]:
    wb = openpyxl.load_workbook(path, data_only=True, read_only=True)
    names = list(wb.sheetnames)
    wb.close()
    return names


def cell(grid: Dict[Tuple[int, int], Any], r: int, c: int) -> Optional[Any]:
    return grid.get((r, c))


def cell_str(grid: Dict[Tuple[int, int], Any], r: int, c: int) -> Optional[str]:
    v = grid.get((r, c))
    if v is None:
        return None
    s = str(v).strip()
    return s or None


def max_row(grid: Dict[Tuple[int, int], Any]) -> int:
    return max((r for r, _ in grid), default=-1)
