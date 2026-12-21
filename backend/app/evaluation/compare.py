"""Is a generated result the same as the gold result? (specification 13.6.2)

Same number of rows, column names and order ignored, extra columns allowed, numbers equal to 1e-6 relative.
Row order counts only when the question asks for an order. Two presentations count as equal: a month written
"2025-01", and numbers of at least 1 rounded to two decimals.
"""

import math
import re
from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from typing import Any

import pyarrow as pa

TOLERANCE = 1e-6
MAX_PAIRINGS = 500
MONTH, MONTH_START = re.compile(r"\d{4}-\d\d"), re.compile(r"\d{4}-\d\d-01")


def plain(value: Any) -> Any:
    """Values as they compare: numbers as floats, midnight timestamps as dates, dates as text."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, (int, float, Decimal)):
        number = float(value)
        return None if math.isnan(number) else number
    if isinstance(value, datetime):
        return value.date().isoformat() if value.time() == time() else value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return str(value)


def equal(a: Any, b: Any) -> bool:
    if isinstance(a, float) and isinstance(b, float):
        return math.isclose(a, b, rel_tol=TOLERANCE, abs_tol=1e-9)
    return type(a) is type(b) and a == b


def _order(value: Any) -> tuple[int, Any]:
    """Sorts mixed values. Numbers are rounded so that equal ones sort alike."""
    if value is None:
        return 0, 0
    if isinstance(value, float):
        return 2, float(f"{value:.5g}")
    return (1, int(value)) if isinstance(value, bool) else (3, value)


def _exact(value: Any) -> tuple[int, Any]:
    return (2, value) if isinstance(value, float) else _order(value)


def _presented(gold: list[Any], found: list[Any]) -> list[Any] | None:
    """The gold column as the found one shows it, if that is only another way to write the same values."""
    numbers = [v for v in gold if isinstance(v, float)]
    if numbers and all(abs(v) >= 1 or v == 0 for v in numbers) and all(
            not isinstance(v, float) or math.isclose(v, round(v, 2), rel_tol=1e-12) for v in found):
        return [round(v, 2) if isinstance(v, float) else v for v in gold]
    if all(v is None or isinstance(v, str) and MONTH_START.fullmatch(v) for v in gold) and all(
            v is None or isinstance(v, str) and MONTH.fullmatch(v) for v in found):
        return [v and v[:7] for v in gold]
    return None


def _same_rows(gold: Sequence[tuple[Any, ...]], found: Sequence[tuple[Any, ...]], ordered: bool) -> bool:
    if not ordered:
        # Exact order first: rounding can give two different values the same place.
        for key in (_exact, _order):
            left, right = (sorted(rows, key=lambda r: [key(v) for v in r]) for rows in (gold, found))  # noqa: B023 - used at once
            if _same_rows(left, right, ordered=True):
                return True
        return False
    return all(equal(a, b) for x, y in zip(gold, found, strict=True) for a, b in zip(x, y, strict=True))


def same(gold: pa.Table, found: pa.Table, ordered: bool = False) -> tuple[bool, str]:
    """(equal, reason when not)."""
    if gold.num_rows != found.num_rows:
        return False, f"{found.num_rows} rows instead of {gold.num_rows}"
    if found.num_columns < gold.num_columns:
        return False, f"{found.num_columns} columns instead of {gold.num_columns}"
    wanted = [[plain(v) for v in column.to_pylist()] for column in gold.columns]
    have = [[plain(v) for v in column.to_pylist()] for column in found.columns]
    # One version of the gold column per found column, since each may present it in its own way.
    shown = [[w if _same_rows([(v,) for v in w], [(v,) for v in column], ordered) else _presented(w, column) for column in have] for w in wanted]
    options = [[j for j, column in enumerate(have) if (s := versions[j]) is not None and _same_rows([(v,) for v in s], [(v,) for v in column], ordered)]
               for versions in shown]
    for i, found_in in enumerate(options):
        if not found_in:
            return False, f"no column has the values of “{gold.schema.names[i]}”"
    pairings: list[list[int]] = [[]]
    for found_in in options:
        pairings = [[*p, j] for p in pairings for j in found_in if j not in p][:MAX_PAIRINGS]
    for pairing in pairings:
        rows = list(zip(*(shown[i][j] or [] for i, j in enumerate(pairing)), strict=True))
        if _same_rows(rows, list(zip(*(have[j] for j in pairing), strict=True)), ordered):
            return True, ""
    return False, "the columns match one by one, but their values belong to different rows"
