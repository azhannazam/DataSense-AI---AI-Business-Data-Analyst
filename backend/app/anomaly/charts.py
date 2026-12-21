"""Charts for findings: the data around them, the expected range and the flagged points (contract 7.4)."""

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from app.anomaly.common import MAX_ROW_IDS, Finding, Thresholds, title
from app.anomaly.detectors.quality import impossible_dates, missing_shares
from app.anomaly.detectors.timeseries import NAMES, WORDS, compare
from app.anomaly.runner import Source, load

AROUND = 200  # periods shown on each side of a finding
POINTS = 1_500
UNIT = {"DAY": "day", "WEEK": "week", "MONTH": "month"}
NONE: dict[str, Any] = {"type": "none", "title": "", "allowed": ["none"]}


def _style(values: Sequence[float], unit: str | None) -> str:
    top = max((abs(v) for v in values), default=0)
    if unit == "%":
        return "percent:1"
    return "compact" if top >= 1_000_000 else "number:0" if all(float(v).is_integer() for v in values) else "number:2"


def draw(path: Path, source: Source, findings: Sequence[Finding], t: Thresholds, exclude: set[int] | None = None) -> dict[str, Any]:
    """One chart for findings of the same detector, column and group. The first one is the one in focus."""
    f = findings[0]
    column = source.find(f.column)
    if f.detector == "TIME_SERIES":
        return _series(path, source, findings, t, exclude or set())
    if column is None:
        return NONE
    if f.detector == "MISSING_SPIKE":
        return _missing(path, source, findings)
    if f.detector == "RARE_CATEGORY":
        return _labels(path, source, f)
    if f.observed is not None and column.type in ("INTEGER", "DECIMAL"):
        return _points(path, source, findings)
    return NONE


def series(path: Path, source: Source, f: Finding, t: Thresholds, exclude: set[int]) -> pd.DataFrame | None:
    """value, low, high and z per period, as the detector saw them."""
    time, measure = source.find(f.context.get("time_column")), source.find(f.column)
    if time is None:
        return None
    by = [c for k in f.group or {} if (c := source.find(k))]
    data = load(path, source.name, [time, *([measure] if measure else []), *(c for c in by if c is not measure)])
    data[time.name] = data[time.name].mask(data.index.isin(impossible_dates(data[time.name], t)))
    for name, value in (f.group or {}).items():
        data = data[data[name].astype(str) == value]
    how, step = f.context["aggregation"], f.context["granularity"]
    values = data[measure.name] if measure else None
    return compare(data[time.name], values, how, step, t, exclude)


def _series(path: Path, source: Source, findings: Sequence[Finding], t: Thresholds, exclude: set[int]) -> dict[str, Any]:
    f = findings[0]
    frame = series(path, source, f, t, exclude)
    if frame is None:
        return NONE
    starts = [str(p.start_time.date()) for p in frame.index]
    at = starts.index(f.start) if f.start in starts else len(starts) // 2
    first = 0 if len(starts) <= 2 * AROUND else min(max(0, at - AROUND), len(starts) - 2 * AROUND)
    frame, starts = frame.iloc[first : first + 2 * AROUND], starts[first : first + 2 * AROUND]
    column = source.find(f.column)
    how, step = f.context["aggregation"], f.context["granularity"]
    name = f"{WORDS[how]} {title(f.column or 'rows').lower()}" if column else "Number of rows"
    unit = column.unit if column and how != "COUNT" else None
    group = "".join(f", {title(k).lower()} {v}" for k, v in (f.group or {}).items())
    return {
        "type": "line", "title": f"{name}, {NAMES[step]}{group}", "allowed": ["line"], "sort": "x_asc",
        "x": {"field": "period", "title": title(f.context["time_column"]), "kind": "time", "unit": UNIT[step]},
        "y": [{"field": "value", "title": name, "format": _style(frame.value.tolist(), unit)}],
        "data": {"columns": ["period", "value"], "rows": [[s, round(float(v), 6)] for s, v in zip(starts, frame.value, strict=True)]},
        "band": [{"x": s, "low": round(float(a), 6), "high": round(float(b), 6)}
                 for s, a, b in zip(starts, frame.low, frame.high, strict=True)],
        "annotations": [{"kind": "point", "x": g.start, "label": "Anomaly" if g is f else ""} for g in findings if g.start in starts],
    }


def _missing(path: Path, source: Source, findings: Sequence[Finding]) -> dict[str, Any]:
    f = findings[0]
    time, column = source.find(f.context.get("time_column")), source.find(f.column)
    if time is None or column is None:
        return NONE
    data = load(path, source.name, [time, column])
    step = f.context["granularity"]
    shares = missing_shares(data[column.name], data[time.name], step)
    rows = [[str(p.start_time.date()), round(float(v), 6)] for p, v in shares["mean"].items()]  # type: ignore[attr-defined]
    return {
        "type": "line", "title": f"Share of empty cells in {title(column.name).lower()}, {NAMES[step]}", "allowed": ["line"],
        "sort": "x_asc", "x": {"field": "period", "title": title(time.name), "kind": "time", "unit": UNIT[step]},
        "y": [{"field": "empty", "title": "Empty cells", "format": "percent:1"}],
        "data": {"columns": ["period", "empty"], "rows": rows},
        "band": [{"x": r[0], "low": 0, "high": f.high} for r in rows],
        "annotations": [{"kind": "point", "x": r[0], "label": "Gap" if r[0] == f.start else ""} for r in rows
                        for g in findings if (g.start or "") <= str(r[0]) <= (g.end or "")],
    }


def _labels(path: Path, source: Source, f: Finding) -> dict[str, Any]:
    column = source.find(f.column)
    if column is None:
        return NONE
    counts = load(path, source.name, [column])[column.name].value_counts()
    value = str(f.context.get("value"))
    rows = [[str(v), int(n)] for v, n in counts.head(8).items()]
    for extra in (str(f.context.get("similar")), value):
        if extra in counts.index and all(r[0] != extra for r in rows):
            rows.append([extra, int(counts[extra])])
    return {
        "type": "hbar", "title": f"Rows per {title(column.name).lower()}", "allowed": ["hbar"], "sort": "y_desc",
        "x": {"field": "label", "title": title(column.name), "kind": "category"},
        "y": [{"field": "rows", "title": "Rows", "format": "number:0"}], "data": {"columns": ["label", "rows"], "rows": rows},
        "highlight": [value], **({"note": f"Showing {len(rows)} of {len(counts):,} values"} if len(counts) > len(rows) else {}),
    }


def _points(path: Path, source: Source, findings: Sequence[Finding]) -> dict[str, Any]:
    """Every value at its row number, so a flagged one can be compared with its neighbours."""
    f = findings[0]
    column = source.find(f.column)
    if column is None:
        return NONE
    by = [c for k in f.group or {} if (c := source.find(k))]
    data = load(path, source.name, [column, *by])
    for name, value in (f.group or {}).items():
        data = data[data[name].astype(str) == value]
    values = data[column.name].dropna()
    marked = {r for g in findings for r in g.row_ids[:MAX_ROW_IDS]}
    others = values[~values.index.isin(marked)]
    note = {}
    if len(others) > POINTS:
        pick = np.sort(np.random.default_rng(0).choice(len(others), POINTS, replace=False))
        note = {"note": f"Showing the flagged values and a random sample of {POINTS:,} of {len(others):,} other rows"}
        others = others.iloc[pick]
    flagged = values[values.index.isin(marked)]
    group = "".join(f", {title(k).lower()} {v}" for k, v in (f.group or {}).items())
    return {
        "type": "scatter", "title": f"{title(column.name)} by source row{group}", "allowed": ["scatter"], "sort": "none",
        "x": {"field": "source_row", "title": "Source row", "kind": "number", "format": "number:0"},
        "y": [{"field": column.name, "title": title(column.name), "format": _style(values.tolist(), column.unit)}],
        "data": {"columns": ["source_row", column.name], "rows": [[int(r), float(v)] for r, v in others.items()]},  # type: ignore[call-overload]
        "flagged": [[int(r), float(v)] for r, v in flagged.items()],  # type: ignore[call-overload]
        "range": {"low": f.low, "high": f.high}, **note,
    }
