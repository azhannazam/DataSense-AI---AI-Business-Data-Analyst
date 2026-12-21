"""Find the table inside a sheet: title rows, (multi-row) header, data rows, totals and footers."""

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.importer.types import parse_datetime, parse_number, to_text

Rows = list[list[Any]]
SCAN = 20
_WORD = r"(?:(?:grand|overall|net|sub)\s*-?\s*)*totals?|sum|gesamt(?:summe)?|(?:zwischen)?summe|suma|somme|totale|totaal|total\s+g[eé]n[eé]ral"
_TOTAL_ONLY = re.compile(rf"^(?:{_WORD})\s*(?:\([^)]*\))?\s*[:\-]?$", re.I)  # "Grand Total (USD):"
_TOTAL = re.compile(rf"^(?:{_WORD})\b|\b(?:sub-?)?totals?\s*:?$", re.I)  # also "Total revenue", "North total"
_STATISTIC = re.compile(r"^(?:average|avg|mean|median|min(?:imum)?|max(?:imum)?|count|durchschnitt)\b", re.I)


@dataclass
class Excluded:
    row: int  # 1-based source row
    reason: str  # TITLE_ROW | ABOVE_HEADER | GROUP_HEADER | TOTALS_ROW | FOOTER_ROW | BLANK_ROW
    cells: list[str] = field(default_factory=list)


@dataclass
class Structure:
    header_row: int | None  # 1-based; None when the file has no header
    headers: list[tuple[int, str]]  # (1-based source column, display name)
    data: list[int]  # 0-based indexes of data rows
    excluded: list[Excluded]
    multi_row: bool = False
    header_guessed: bool = False
    subtotals: int = 0


def filled(row: list[Any]) -> list[int]:
    return [i for i, v in enumerate(row) if v is not None]


def is_text(value: Any, style: str) -> bool:
    if not isinstance(value, str):
        return False
    return parse_number(value, style) is None and parse_datetime(value) is None


def _cells(row: list[Any]) -> list[str]:
    return [str(to_text(v))[:60] for v in row if v is not None][:8]


def _typical_width(rows: Rows) -> int:
    widths = sorted(len(filled(r)) for r in rows[: SCAN * 3] if filled(r))
    return widths[len(widths) // 2] if widths else 0


def _looks_like_header(row: list[Any], width: int, style: str, min_unique: float = 0.5) -> bool:
    cells = [row[i] for i in filled(row)]
    if len(cells) < (1 if width <= 1 else max(2, width * 0.5)):
        return False
    # A year is a common header ("2024", "2025") although it is numeric.
    texts = sum(is_text(c, style) for c in cells)
    return texts / len(cells) >= 0.7 and len({str(c).lower() for c in cells}) / len(cells) >= min_unique


def _differs(header: list[Any], following: Rows, style: str, width: int) -> bool:
    """Text over values. A complete header also counts when only most values differ, as after a first "N/A"."""
    for i in filled(header):
        if not is_text(header[i], style):
            continue
        values = [r[i] for r in following if i < len(r) and r[i] is not None]
        other = [not is_text(v, style) for v in values]
        if other and following[0][i : i + 1] and following[0][i] is not None and other[0]:
            return True
        if len(filled(header)) >= width and len(values) >= 3 and sum(other) > len(values) / 2:
            return True
    return False


def _periods(row: list[Any]) -> list[datetime]:
    """Years or months that follow each other, as in "Region | 2023 | 2024 | 2025"."""
    found = []
    for i in filled(row):
        year = re.fullmatch(r"(?:19|20)\d\d", str(to_text(row[i])))
        if moment := datetime(int(year[0]), 1, 1) if year else parse_datetime(row[i]):
            found.append(moment)
    steps = {(b.year - a.year) * 12 + b.month - a.month for a, b in zip(found, found[1:], strict=False)}
    return found if len(steps) == 1 and steps & {-12, -3, -1, 1, 3, 12} else []


def _period_header(row: list[Any], following: list[Any], width: int, style: str) -> bool:
    periods = len(_periods(row))
    texts = sum(is_text(row[i], style) and parse_datetime(row[i]) is None for i in filled(row))
    return periods >= 2 and len(filled(row)) >= width and periods + texts == len(filled(row)) and not _periods(following)


def find_header(rows: Rows, style: str) -> tuple[int | None, bool]:
    """(0-based header index, guessed). Guessed means every column is text, so nothing confirms it."""
    candidates = [i for i in range(min(SCAN, len(rows))) if filled(rows[i])]
    width = _typical_width(rows)
    for i in candidates:
        # Labels repeat by design under a group row (Plan | Actual over H1, H2, H1, H2).
        grouped = i > 0 and 2 <= len(filled(rows[i - 1])) < len(filled(rows[i]))
        following = [r for r in rows[i + 1 : i + 40] if filled(r)][:10]
        if following and _period_header(rows[i], following[0], width, style):
            return i, False
        if not _looks_like_header(rows[i], width, style, 0.2 if grouped else 0.5):
            continue
        if not following:  # a file with only headers, not merely the last row of the data
            if all(len(filled(r)) < len(filled(rows[i])) for r in rows[:i]):
                return i, False
        elif _differs(rows[i], following, style, width):
            return i, False
    for i in candidates:  # all-text tables: accept short, unique, complete labels that never recur as data
        row = rows[i]
        if len(filled(row)) < max(1, width):
            continue
        labels = [row[c] for c in filled(row)]
        body = [r for r in rows[i + 1 : i + 200] if filled(r)]
        recurs = any(c < len(r) and r[c] == row[c] for r in body for c in filled(row))
        if (body and all(isinstance(v, str) and len(v) <= 40 for v in labels)
                and len(set(labels)) == len(labels) and not recurs and _looks_like_header(row, width, style)):
            return i, True
        break
    return None, False


def _group_header(rows: Rows, header: int, style: str) -> list[str | None] | None:
    """Group labels above the header ("2024 | | 2025 |" from merged cells), spread over their columns.

    A label merged downwards ("Region" beside "2024") has an empty cell below it and names only its own column.
    """
    if header == 0:
        return None
    above, labels = rows[header - 1], filled(rows[header])
    cells = filled(above)
    alone = [i for i in cells if i not in labels]
    if len(cells) < 2 or len(cells) - len(alone) >= len(labels) or any(isinstance(above[i], datetime) for i in cells):
        return None
    if any(not is_text(above[i], style) and not re.fullmatch(r"(19|20)\d\d", str(above[i])) for i in cells):
        return None
    if not any(i not in cells for i in range(cells[0], max(labels) + 1)):
        return None
    out: list[str | None] = []
    current: str | None = None
    for i in range(max([*labels, *cells]) + 1):
        if i < len(above) and above[i] is not None:
            current = str(to_text(above[i]))
        out.append(current)
        if i in alone:
            current = None
    return out


def _matches_sums(rows: Rows, numbers: dict[int, float], above: list[int], style: str, every: bool) -> bool:
    """Do the numbers equal the sums of the rows above: every one of them, or at least one?"""
    for column, total in numbers.items():
        def add(indexes: list[int], at: int = column) -> float:
            values = (parse_number(rows[i][at], style) for i in indexes if at < len(rows[i]) and rows[i][at] is not None)
            return sum(v[0] for v in values if v)

        # Most rows are ruled out by the first values already, which keeps long tables fast.
        head = add(above[:2000])
        equal = not (len(above) > 2000 and abs(head) > 2 * abs(total))
        equal = equal and abs(head + add(above[2000:]) - total) <= max(0.01, abs(total) * 1e-6)
        if equal and total and not every:
            return True
        if every and not equal:
            return False
    return every and any(numbers.values())


def _is_total(rows: Rows, index: int, data: list[int], typical: set[int], style: str, after_total: bool) -> bool:
    row = rows[index]
    cells = filled(row)
    texts = [row[i] for i in cells if is_text(row[i], style)]
    numbers = {i: n[0] for i in cells if (n := parse_number(row[i], style))}
    incomplete = not typical.issubset(cells)
    if texts and (numbers or len(cells) == 1) and _TOTAL_ONLY.match(texts[0]):
        return True
    if not numbers:
        return False
    if texts and (incomplete or len(texts) == 1) and after_total and _STATISTIC.match(texts[0]):
        return True
    above = [i for i in data if i < index]
    if texts and _TOTAL.search(texts[0]):
        # "Total Care" can be a product: believe the label only when the row is incomplete or really adds up.
        dated = any(parse_datetime(row[i]) is not None and i not in numbers for i in cells)
        return incomplete or (not dated and len(above) >= 2 and _matches_sums(rows, numbers, above, style, every=False))
    if len(texts) > 1 or (texts and len(above) < 3) or len(above) < 2 or not (incomplete or texts):
        return False
    return _matches_sums(rows, numbers, above, style, every=True)


def analyse(rows: Rows, style: str = "POINT", header_override: int | None = None) -> Structure:
    """`header_override` is 1-based; 0 states that there is no header."""
    excluded: list[Excluded] = []
    guessed = False
    if header_override is not None:
        header = header_override - 1 if 0 < header_override <= len(rows) else None
    else:
        header, guessed = find_header(rows, style)

    groups = _group_header(rows, header, style) if header is not None else None
    start = 0 if header is None else header + 1
    for i in range(0, start - 1 if header is not None else 0):
        is_group = groups is not None and i == start - 2
        if filled(rows[i]):
            reason = "GROUP_HEADER" if is_group else "TITLE_ROW" if len(filled(rows[i])) <= 2 else "ABOVE_HEADER"
            excluded.append(Excluded(i + 1, reason, _cells(rows[i])))

    data = [i for i in range(start, len(rows)) if filled(rows[i])]
    blanks = [i for i in range(start, len(rows)) if not filled(rows[i])]

    notes = 0  # single-cell lines at the very end: they neither shape the table nor hide the totals above them
    wide = any(len(filled(rows[i])) >= 3 for i in data[:50])
    while wide and notes < min(30, len(data) - 1) and len(filled(rows[data[-1 - notes]])) == 1:
        notes += 1
    # Columns present in nearly all data rows define a complete row. In a very short table the totals and
    # footer rows themselves are a large share of the sample, so the bar is lower there.
    small = len(data) - notes <= 12
    sample = data[: len(data) - notes] if small else data[:-5][:500]
    counts: dict[int, int] = {}
    for i in sample:
        for column in filled(rows[i]):
            counts[column] = counts.get(column, 0) + 1
    typical = {c for c, n in counts.items() if n >= (0.5 if small else 0.9) * max(1, len(sample))}

    tail: list[Excluded] = []
    for i in data[-5 - notes :]:
        count = len(filled(rows[i]))
        gone = {t.row - 1 for t in tail}
        if _is_total(rows, i, [d for d in data if d not in gone], typical, style, bool(tail)):
            tail.append(Excluded(i + 1, "TOTALS_ROW", _cells(rows[i])))
        elif count == 1 and len(typical) >= 3 and (tail or (i - 1) in blanks) and len(data) > 1:
            tail.append(Excluded(i + 1, "FOOTER_ROW", _cells(rows[i])))
    removed = {t.row - 1 for t in tail}
    data = [i for i in data if i not in removed]
    excluded += tail + [Excluded(i + 1, "BLANK_ROW") for i in blanks if data and i < data[-1]][:50]

    labels: dict[str, list[int]] = {}
    for i in data:
        first = next((v for v in rows[i] if v is not None), None)
        if isinstance(first, str) and len(first) <= 60 and _TOTAL.search(first):
            labels.setdefault(first, []).append(i)
    subtotals = sum(  # a product called "Total Care" comes back in complete rows; a subtotal does not
        sum(1 for i in at if _TOTAL_ONLY.match(label) or len(at) == 1 or not typical.issubset(filled(rows[i])))
        for label, at in labels.items()
    )

    last = max((len(rows[i]) for i in [*data[:2000], *([header] if header is not None else [])]), default=0)
    if len(data) > 2000:
        last = max(last, max(len(rows[i]) for i in data[2000:]))
    used = {c for i in data for c in filled(rows[i])} if last <= 400 else set(range(last))
    headers = []
    for column in range(last):
        label = rows[header][column] if header is not None and column < len(rows[header]) else None
        above = groups[column] if groups and column < len(groups) else None
        if label is None and column not in used and above is None:
            continue  # fully empty column
        text = str(to_text(label)) if label is not None else ""
        if groups and column < len(groups) and groups[column]:
            text = f"{groups[column]} {text}".strip()
        headers.append((column + 1, text))
    excluded.sort(key=lambda e: e.row)
    return Structure(header + 1 if header is not None else None, headers, data, excluded,
                     groups is not None, guessed, subtotals)
