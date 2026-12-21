"""Declarative chart specs: classify the result, validate a proposal, or choose by rule (specification 9.7).

A spec is always built here from the result itself. The model (or the user) only proposes a type and columns.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

import numpy as np
import pyarrow as pa

from app.engine.results import app_type, cell

MAX_BARS = 30
MAX_SERIES = 8
MAX_POINTS = 2_000
MAX_BINS = 40
PERIOD = r"(?:year|yr|quarter|qtr|month|week|day|weekday|dow|hour|period)"
ORDINAL = re.compile(rf"(^|_)(?:{PERIOD}|date)(_|s?$)")
# Whole numbers are labels only when the name ends in a period and the values can be one: month 1 to 12.
NUMBERED = re.compile(r"(?:^|_)(year|yr|quarter|qtr|month|week|day|weekday|dow|hour)(?:_(?:no|num|number|of_(?:year|month|week|day)))?$")
NOT_LABELS = re.compile(r"(?:^|_)(?:total|sum|avg|average|count|num|number_of|this|last|previous|prior|current|next|per|in|of)_")
RANGES = {"year": (1900, 2100), "yr": (1900, 2100), "quarter": (1, 4), "qtr": (1, 4), "month": (1, 12), "week": (0, 53), "day": (0, 366),
          "weekday": (0, 7), "dow": (0, 7), "hour": (0, 23)}
SINGLE_DAYS = re.compile(r"(^|_)(date|day)s?$")
IDENTIFIER = re.compile(r"(?:^|_)(?:id|code|sku|zip|postcode|phone)$")
MONTHS = [m.lower() for m in "January February March April May June July August September October November December".split()]
DAYS = [d.lower() for d in "Monday Tuesday Wednesday Thursday Friday Saturday Sunday".split()]


class InvalidChart(ValueError):
    """The requested chart does not fit the result."""


@dataclass
class Column:
    name: str
    type: str
    kind: str  # time | number | category | id (a key beside readable labels; never drawn)
    values: list[Any]
    distinct: int

    @property
    def ordinal(self) -> bool:
        return self.kind == "category" and (ORDINAL.search(self.name) is not None or calendar_order(self.values) is not None)


@dataclass
class Shape:
    rows: int
    columns: list[Column]
    by_name: dict[str, Column] = field(init=False)

    def __post_init__(self) -> None:
        self.by_name = {c.name: c for c in self.columns}

    def of(self, kind: str) -> list[Column]:
        return [c for c in self.columns if c.kind == kind]


def _calendar_key(text: str) -> tuple[str, int, int] | None:
    """(kind, year, place) of texts such as "March", "Mon", "Jan 2025", "Q1 2025" and "2025-Q1"."""
    words = re.sub(r"[\s,_/-]+", " ", text.strip().lower()).split(" ")
    year = next((int(w) for w in words if re.fullmatch(r"(?:19|20)\d\d", w)), 0)
    rest = [w for w in words if not re.fullmatch(r"(?:19|20)\d\d", w)]
    if len(rest) != 1 or len(words) > 2:
        return None
    if quarter := re.fullmatch(r"q([1-4])", rest[0]):
        return "quarter", year, int(quarter[1])
    for kind, names in (("month", MONTHS), ("day", DAYS)):
        place = next((i for i, n in enumerate(names) if len(rest[0]) >= 3 and n.startswith(rest[0])), None)
        if place is not None and (kind == "month" or not year):
            return kind, year, place
    return None


def calendar_order(values: Sequence[Any]) -> list[str] | None:
    """The distinct texts in calendar order, if all of them name a month, weekday or quarter in the same way."""
    texts = list(dict.fromkeys(str(v) for v in values if v is not None))
    keys = {t: _calendar_key(t) for t in texts}
    if not texts or None in keys.values() or len({(k[0], k[1] > 0) for k in keys.values() if k}) != 1:
        return None
    return sorted(texts, key=lambda t: keys[t] or ("", 0, 0))


def _is_label(name: str, values: Sequence[Any]) -> bool:
    match = NUMBERED.search(name.lower())
    if not match or NOT_LABELS.search(name.lower()):
        return False
    low, high = RANGES[match[1]]
    known = [v for v in values if v is not None]
    return bool(known) and low <= min(known) and max(known) <= high


def classify(table: pa.Table) -> Shape:
    out = []
    for name, data in zip(table.schema.names, table.columns, strict=True):
        kind, values = app_type(data.type), data.to_pylist()
        distinct = len({v for v in values if v is not None})
        if kind in ("DATE", "DATETIME"):
            role = "time"
        elif kind == "INTEGER":
            role = "id" if IDENTIFIER.search(name.lower()) else "category" if _is_label(name, values) else "number"
        else:
            role = "number" if kind == "DECIMAL" else "category"
        out.append(Column(name, kind, role, values, distinct))
    out = [c for c in out if c.name != "_row_id"]
    readable = any(c.kind in ("category", "time") for c in out)
    for c in out:
        if c.kind == "id" and not readable:
            c.kind = "category"
    return Shape(table.num_rows, out)


# --- which types fit --------------------------------------------------------------------------------


def _pivot_column(shape: Shape) -> Column | None:
    """The column that splits a result into series: the category with the fewest values."""
    categories = shape.of("category")
    x = _x(shape)
    options = [c for c in categories if c is not x and 1 < len(set(c.values)) <= MAX_SERIES]  # an empty name is a series too
    return min(options, key=lambda c: c.distinct) if options else None


def _x(shape: Shape) -> Column | None:
    if times := shape.of("time"):
        return times[0]
    categories = shape.of("category")
    ordered = [c for c in categories if c.ordinal]
    if len(categories) > 1 and len(ordered) == 1:
        return ordered[0]
    return max(categories, key=lambda c: c.distinct) if categories else None


def _unique(shape: Shape, *columns: Column) -> bool:
    """Each combination occurs once. Otherwise marks would silently overlap or be added up."""
    keys = list(zip(*(c.values for c in columns), strict=True))
    return len(set(keys)) == len(keys)


def allowed_types(shape: Shape) -> list[str]:
    """Types valid for this result, the rule-based choice first. `none` (table only) is always last."""
    numbers, times, categories = [c for c in shape.of("number") if c.distinct], shape.of("time"), shape.of("category")
    out: list[str] = []
    x = _x(shape)
    if shape.rows == 0 or not numbers:
        return ["none"]
    if shape.rows == 1:
        if len(numbers) == 1:
            return ["kpi", "none"]
        return ["bar", "hbar", "none"] if len(_comparable(numbers)[0]) == len(numbers) else ["none"]  # a lone bar says nothing
    if len(times) <= 1 and x is not None and len(categories) + len(times) == 1:
        if not _unique(shape, x) or None in x.values and x.kind == "time":
            pass
        elif x.kind == "time":
            if shape.rows <= MAX_POINTS:
                out = ["line", "area", "bar"] if shape.rows <= MAX_BARS else ["line", "area"]
                if len(numbers) > 1:
                    out = ["line", "grouped_bar"] if shape.rows <= 12 and len(numbers) <= MAX_SERIES else ["line"]
        elif len(numbers) == 1:
            out = ["bar", "hbar", "line"] if x.ordinal else ["bar", "hbar"] if x.distinct <= 8 else ["hbar", "bar"]
            if not x.ordinal and x.distinct > MAX_BARS:
                out = ["hbar"]
        else:
            out = ["bar", "hbar"] if x.distinct <= 8 else ["hbar"] if x.distinct > MAX_BARS else ["hbar", "bar"]
            if x.distinct <= 12 and len(numbers) <= 6:
                out += ["grouped_bar"]
    elif x is not None and len(categories) + len(times) == 2:
        series = _pivot_column(shape)
        if series and _unique(shape, x, series):
            if x.kind == "time" and shape.rows <= MAX_POINTS:
                out = ["line"] + (["stacked_bar", "grouped_bar"] if x.distinct <= 24 else [])
            elif x.kind == "category" and x.distinct <= MAX_BARS and series.distinct <= 6:
                out = ["grouped_bar", "stacked_bar"] + (["line"] if x.ordinal else [])
    if len(numbers) >= 2 and shape.rows >= 10 and len(times) == 0:
        out.append("scatter")
    if len(numbers) == 1 and len(shape.columns) == 1 and sum(v is not None for v in numbers[0].values) >= 30:
        out.append("histogram")
    return [*dict.fromkeys(out), "none"]


# --- building ---------------------------------------------------------------------------------------


# The model names the columns of a result. A name may be a few words or an expression, but not a sentence.
NAME = re.compile(r"\w{1,60}(?: \w{1,30}){0,3}|[\w.]{1,60}\([\w., *\"]{0,60}\)")


def title_of(name: str) -> str:
    if not NAME.fullmatch(name):
        return "Value"
    text = name.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def _percent_style(names: Sequence[str], values: Sequence[float]) -> str | None:
    """Nothing says whether 0.4 means 0.4% or 40%. A % sign is shown only where name and values agree on one reading."""
    if all(re.search(r"(^|_)(pct|percent|percentage)(_|$)", n) for n in names):
        return "percentvalue:1" if max(values) > 1 else None
    if all(re.search(r"(^|_)share(_|$)", n) for n in names):
        if max(values) <= 1:
            return "percent:1"
        return "percentvalue:1" if 95 <= sum(values) <= 105 else None
    return None


def number_style(columns: Sequence[Column]) -> str:
    values = [abs(float(v)) for c in columns for v in c.values if v is not None and np.isfinite(float(v))]
    if values and (percent := _percent_style([c.name for c in columns], values)):
        return percent
    if all(c.type == "INTEGER" for c in columns):
        return "compact" if values and max(values) >= 1_000_000 else "number:0"
    if values and max(values) >= 1_000_000:
        return "compact"
    return "number:2"


def _axis(column: Column) -> dict[str, str]:
    return {"field": column.name, "title": title_of(column.name), "kind": column.kind}


def _measure(column: Column, style: str) -> dict[str, str]:
    return {"field": column.name, "title": title_of(column.name), "format": style}


def build(shape: Shape, kind: str, *, x: str | None = None, y: Sequence[str] = (), series: str | None = None) -> dict[str, Any]:
    """A spec for an allowed type. Columns named in the request must exist and suit their role."""
    allowed = allowed_types(shape)
    if kind not in allowed:
        raise InvalidChart(f"A {kind} chart does not fit this result.")
    for name in [x, *y, series]:
        if name is not None and name not in shape.by_name:
            raise InvalidChart(f"The result has no column “{name[:60]}”.")
    if any(shape.by_name[n].kind != "number" for n in y):
        raise InvalidChart("Only number columns can be measured on a chart.")
    if kind == "none":
        return {"type": "none", "title": "", "allowed": allowed}
    numbers = [c for c in shape.of("number") if c.distinct]
    chosen = [shape.by_name[n] for n in dict.fromkeys(y)] or numbers
    spec: dict[str, Any] = {"type": kind, "title": ""}
    if kind == "kpi":
        label = next((cell(c.values[0]) for c in shape.columns if c.kind in ("category", "time")), None)
        return _finish(spec | {"y": [_measure(numbers[0], kpi_style(numbers[0]))], "value": cell(numbers[0].values[0]),
                               "label": None if label is None else str(label)}, shape)
    if kind == "histogram":
        return _finish(spec | _histogram(numbers[0]), shape)
    if kind == "scatter":
        return _finish(spec | _scatter(shape, shape.by_name.get(x or ""), chosen), shape)
    if shape.rows == 1:  # several measures in one row: the measures are the categories
        numbers, left_out = _comparable(numbers)
        spec |= left_out
        data = [[title_of(c.name), cell(c.values[0])] for c in numbers]
        return _finish(spec | {"x": {"field": "measure", "title": "", "kind": "category"},
                               "y": [{"field": "value", "title": "Value", "format": number_style(numbers)}],
                               "sort": "none", "data": {"columns": ["measure", "value"], "rows": data}}, shape)
    axis = _x(shape)
    if axis is None:
        raise InvalidChart("The result has nothing to put on the horizontal axis.")
    split = _pivot_column(shape) if len(shape.of("category")) + len(shape.of("time")) == 2 else None
    if kind in ("bar", "hbar", "area") or split:
        if len(chosen) > 1:
            spec["note"] = f"Only in the table: {', '.join(title_of(c.name) for c in chosen[1:])}"
        chosen = chosen[:1]
    if kind == "line" and not split:
        chosen = chosen[:MAX_SERIES]
    if len(chosen) > 1:
        chosen, left_out = _comparable(chosen)
        spec |= left_out
    spec |= {"x": _axis(axis), "y": [_measure(c, number_style(chosen)) for c in chosen]}
    if split:
        spec["series"] = {"field": split.name, "title": title_of(split.name)}
    _order(spec, shape, axis, chosen[0], kind)
    return _finish(spec, shape)


def _comparable(measures: list[Column]) -> tuple[list[Column], dict[str, str]]:
    """The largest group of measures that can share one axis. Revenue in millions would flatten a count in tens."""
    sizes = {c.name: max((abs(float(v)) for v in c.values if v is not None), default=0.0) for c in measures}

    def near(a: Column) -> list[Column]:
        return [c for c in measures if c is a or not sizes[a.name] or not sizes[c.name]
                or 1 / 50 <= sizes[c.name] / sizes[a.name] <= 50]

    keep = max((near(c) for c in measures if sizes[c.name]), key=len, default=measures)
    dropped = [title_of(c.name) for c in measures if c not in keep]
    return keep, {"note": f"Not shown because the scale differs: {', '.join(dropped)}"} if dropped else {}


def kpi_style(column: Column) -> str:
    style = number_style([column])
    return {"compact": "number:0" if column.type == "INTEGER" else "number:2"}.get(style, style)


def _order(spec: dict[str, Any], shape: Shape, axis: Column, measure: Column, kind: str) -> None:
    """Time and calendar axes ascend; other bars are sorted by value and limited to the top 30."""
    if axis.kind == "time" or axis.ordinal:
        spec["sort"] = "x_asc"
        if ordered := calendar_order(axis.values):
            spec["x"]["order"] = ordered
        return
    spec["sort"] = "y_desc"
    if kind in ("bar", "hbar") and shape.rows > MAX_BARS:
        ranked = sorted((r for r in range(shape.rows) if measure.values[r] is not None),
                        key=lambda r: -float(measure.values[r]))[:MAX_BARS]
        spec["data"] = {"columns": [axis.name, measure.name],
                        "rows": [[cell(axis.values[r]), cell(measure.values[r])] for r in ranked]}
        spec["note"] = "; ".join(filter(None, [f"Showing top {MAX_BARS} of {shape.rows:,} categories", spec.get("note")]))


def _scatter(shape: Shape, x: Column | None, y: list[Column]) -> dict[str, Any]:
    numbers = shape.of("number")
    if x is not None and x.kind != "number":
        x = None  # a label column cannot be an axis here; fall back to the first two measures
    rest = [c for c in y if c is not x]
    if x is None:
        x, rest = numbers[0], [c for c in y if c is not numbers[0]]
    other = rest[0] if rest else next(c for c in numbers if c is not x)
    pairs = [(a, b) for a, b in zip(x.values, other.values, strict=True) if a is not None and b is not None]
    out: dict[str, Any] = {"x": _axis(x) | {"format": number_style([x])}, "y": [_measure(other, number_style([other]))], "sort": "none"}
    if len(pairs) > MAX_POINTS:
        keep = np.sort(np.random.default_rng(0).choice(len(pairs), MAX_POINTS, replace=False))
        out["note"] = f"Showing a random sample of {MAX_POINTS:,} of {len(pairs):,} points"
        pairs = [pairs[i] for i in keep]
    out["data"] = {"columns": [x.name, other.name], "rows": [[cell(a), cell(b)] for a, b in pairs]}
    return out


def _histogram(column: Column) -> dict[str, Any]:
    """Freedman–Diaconis bins, capped at 40. Whole numbers get whole-number bin edges."""
    values = np.array([float(v) for v in column.values if v is not None], dtype=float)
    values = values[np.isfinite(values)]
    if not len(values):
        raise InvalidChart("The column has no values to count.")
    low, high = float(values.min()), float(values.max())
    if low == high:
        edges = np.array([low, high + 1])
    else:
        q1, q3 = np.percentile(values, [25, 75])
        width = 2 * (q3 - q1) / len(values) ** (1 / 3)
        bins = int(min(MAX_BINS, max(1, np.ceil((high - low) / width)))) if width > 0 else min(MAX_BINS, 10)
        edges = np.linspace(low, high, bins + 1)
        if column.type == "INTEGER":
            step = max(1, int(np.ceil((high - low + 1) / bins)))
            edges = np.arange(low, high + step + 1, step, dtype=float)
    counts, edges = np.histogram(values, edges)
    digits = 0 if column.type == "INTEGER" else max(0, min(6, 2 - int(np.floor(np.log10(max(edges[1] - edges[0], 1e-9))))))
    ends = edges[1:] - 1 if column.type == "INTEGER" else edges[1:]  # whole numbers: 0 to 1, 2 to 3
    labels = [f"{a:,.{digits}f}" if a == b else f"{a:,.{digits}f} to {b:,.{digits}f}" for a, b in zip(edges[:-1], ends, strict=True)]
    return {"x": {"field": "range", "title": title_of(column.name), "kind": "category"},
            "y": [{"field": "rows", "title": "Number of rows", "format": "number:0"}], "sort": "none",
            "data": {"columns": ["range", "rows"], "rows": [[t, int(n)] for t, n in zip(labels, counts, strict=True)]}}


def _finish(spec: dict[str, Any], shape: Shape) -> dict[str, Any]:
    """The title (always from the columns shown, never from the model), the rows to draw, and the other types the viewer may switch to."""
    spec["allowed"] = allowed_types(shape)
    names = [m["title"] for m in spec["y"]]
    measures = " and ".join(names) if len(names) < 3 else f"{names[0]}, {names[1]} and {len(names) - 2} more"
    by = " and ".join(a["title"] for a in (spec.get("x"), spec.get("series")) if a and a["title"])
    spec["title"] = {"histogram": f"Distribution of {by}", "kpi": measures, "scatter": f"{measures} against {by}"}.get(
        spec["type"], f"{measures} by {by.lower()}" if by else measures)
    if "data" not in spec and spec["type"] != "kpi":
        fields = [spec["x"]["field"], *([spec["series"]["field"]] if spec.get("series") else []),
                  *(m["field"] for m in spec["y"])]
        columns = [[cell(v) for v in shape.by_name[f].values] for f in fields]
        spec["data"] = {"columns": fields, "rows": [list(r) for r in zip(*columns, strict=True)]}
        if spec["x"]["kind"] == "time":
            _time_axis(spec, shape.by_name[fields[0]])
    return spec


def _time_axis(spec: dict[str, Any], column: Column) -> None:
    """The step between periods decides how dates are labelled (Mar 2025, not 2025-03-01). Periods without data keep
    their place, so that a gap looks like one."""
    moments = [v for v in column.values if v is not None]
    unit = spec["x"]["unit"] = granularity(sorted(set(moments)), column.name)
    if any(_has_time(v) for v in moments):
        return
    days = {v.date() if isinstance(v, datetime) else v for v in moments}
    if unit == "day" and len(days) > 1 and all(d.day == 1 for d in days):  # chosen days, not a calendar with holes
        return
    every = _periods(min(days), max(days), unit)
    missing = [d for d in every if d not in days]
    rows = spec["data"]["rows"]
    if not missing or not days <= set(every) or len(rows) + len(missing) > MAX_POINTS:
        return
    series = [rows[0][1]] if spec.get("series") else []
    stamp = "T00:00:00" if column.type == "DATETIME" else ""
    rows.extend([d.isoformat() + stamp, *series, *([None] * len(spec["y"]))] for d in missing)
    if unit != "day":  # days without sales are ordinary
        spec["note"] = "; ".join(filter(None, [spec.get("note"), f"No data for {len(missing):,} {unit}{'' if len(missing) == 1 else 's'}"]))


def _periods(first: date, last: date, unit: str) -> list[date]:
    out: list[date] = []
    at = first
    months = {"month": 1, "quarter": 3, "year": 12}.get(unit)
    while at <= last and len(out) <= MAX_POINTS:
        out.append(at)
        if months:
            total = at.year * 12 + at.month - 1 + months
            at = date(total // 12, total % 12 + 1, 1)
        else:
            at += timedelta(days=7 if unit == "week" else 1)
    return out


def _has_time(value: date | datetime) -> bool:
    return isinstance(value, datetime) and (value.hour, value.minute, value.second) != (0, 0, 0)


def granularity(moments: Sequence[date | datetime], name: str = "") -> str:
    """The period each moment stands for. One date alone is a day, unless the column's name says otherwise."""
    if any(_has_time(v) for v in moments):
        return "day"
    days = sorted({v.date() if isinstance(v, datetime) else v for v in moments})
    starts = bool(days) and all(d.day == 1 for d in days)
    for unit, fits in (("year", starts and all(d.month == 1 for d in days)), ("quarter", starts and all(d.month % 3 == 1 for d in days)),
                       ("month", starts)):
        if fits and re.search(rf"(^|_){unit}(_|$)", name.lower()):
            return unit
    if len(days) < 2 or SINGLE_DAYS.search(name.lower()):  # sales on the first of each month are not the sales of the month
        return "day"
    if starts and all(d.month == 1 for d in days):
        return "year"
    if starts:
        steps = {(b.year - a.year) * 12 + b.month - a.month for a, b in zip(days, days[1:], strict=False)}
        return "quarter" if all(s % 3 == 0 for s in steps) and all(d.month % 3 == 1 for d in days) else "month"
    if all((b - a) % timedelta(days=7) == timedelta(0) for a, b in zip(days, days[1:], strict=False)):
        return "week"
    return "day"


# --- entry points -----------------------------------------------------------------------------------


def choose(table: pa.Table, proposal: dict[str, Any] | None, truncated: bool = False) -> tuple[dict[str, Any], str]:
    """(spec, source). The model's proposal is used if valid; otherwise the first allowed type by rule."""
    shape = classify(table)
    if proposal and isinstance(proposal.get("type"), str):
        try:
            y = proposal.get("y")
            x, series = proposal.get("x") or None, proposal.get("series") or None
            spec = build(shape, proposal["type"], x=x, series=series,
                         y=[y] if isinstance(y, str) else [str(n) for n in y or []])
            if spec["type"] != "none" and _honours(spec, x, series):
                return mark_truncated(spec, shape.rows, truncated), "LLM"
        except (InvalidChart, TypeError):  # TypeError: a list or number where a name belongs
            pass
    kind = allowed_types(shape)[0]
    return mark_truncated(build(shape, kind), shape.rows, truncated), "NONE" if kind == "none" else "RULES"


def mark_truncated(spec: dict[str, Any], rows: int, truncated: bool) -> dict[str, Any]:
    if truncated and spec["type"] != "none":
        spec["note"] = "; ".join(filter(None, [spec.get("note"), f"Only the first {rows:,} rows of the result are included"]))
    return spec


def _honours(spec: dict[str, Any], x: str | None, series: str | None) -> bool:
    """A proposal that put columns in the wrong roles is discarded, not silently rearranged."""
    if spec["type"] in ("kpi", "histogram") or "measure" in spec.get("data", {}).get("columns", []):
        return True
    if series and spec.get("series", {}).get("field") != series:
        return False
    return x is None or spec["x"]["field"] == x
