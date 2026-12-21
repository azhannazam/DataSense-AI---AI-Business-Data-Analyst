"""Facts computed from a result. Summaries are written from these and nothing else."""

import itertools
import math
import re
from typing import Any

import pyarrow as pa

from app.charts.spec import Column, Shape, classify, granularity, number_style, title_of
from app.engine.results import cell

ROWS_SHOWN = 30
MOST_NAMED = 5  # of the highest or lowest rows that a query picked
LABEL = 60  # longer names are cut in a summary


def number(value: Any) -> float | None:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return None
    return out if math.isfinite(out) else None


def show(value: float | None) -> str:
    """Two decimals at most; more only for small fractions that would otherwise read 0.00."""
    if value is None:
        return "empty"
    if value == int(value) and abs(value) < 1e15:
        return f"{value:,.0f}"
    if abs(value) < 0.01:
        return f"{value:.3g}" if abs(value) >= 1e-6 else f"{value:.2e}"
    return f"{value:,.2f}"


# The sum of averages or shares, and their plain average, are not the total or the average of the data.
NOT_ADDITIVE = re.compile(r"(^|_)(avg|average|mean|median|share|pct|percent|percentage|rate|ratio|distinct|unique|min|max|highest|lowest"
                          r"|cumulative|cum|running|balance|price|age|growth|change|rank|previous|prev|per|unit|rating|score|margin|temperature|discount)(_|$)")


def show_as(value: float | None, style: str) -> str:
    """With a % sign where the chart has one too."""
    if value is None or not style.startswith("percent"):
        return show(value)
    return f"{value * 100 if style == 'percent:1' else value:,.1f}%"


def period_unit(column: Column) -> str | None:
    if column.kind != "time":
        return None
    return granularity([v for v in column.values if v is not None], column.name)


def follows(a: Any, b: Any, unit: str | None) -> bool:
    """Whether b is the period right after a. With a period missing in between, the two are not neighbours."""
    if unit in ("month", "quarter", "year"):
        return bool((b.year - a.year) * 12 + b.month - a.month == {"month": 1, "quarter": 3, "year": 12}[unit])
    return unit != "week" or (b - a).days == 7


def label(value: Any, column: Column, unit: str | None) -> str:
    """`unit` is the column's `period_unit`, worked out once and not for every value."""
    if value is None:
        return "(empty)"
    if column.kind == "time":
        if unit in ("month", "quarter", "year"):
            return f"{value:%Y}" if unit == "year" else f"{value:%Y-%m}" if unit == "month" else f"{value:%Y} Q{(value.month - 1) // 3 + 1}"
        return str(cell(value))[:10] if column.type == "DATE" or str(cell(value)).endswith("T00:00:00") else str(cell(value))
    text = str(cell(value))
    return text if len(text) <= LABEL else text[: LABEL - 1] + "…"


def key_columns(shape: Shape) -> list[Column]:
    return [c for c in shape.columns if c.kind in ("category", "time")]


def compute(table: pa.Table, truncated: bool, picked: dict[str, Any] | None = None) -> dict[str, Any]:
    """Row count, statistics per measure, extremes, first-to-last change, and the first rows. `picked` comes from
    `selection.picked` and says that the query kept only some of the rows."""
    shape = classify(table)
    keys, measures = key_columns(shape), shape.of("number")
    units = [period_unit(c) for c in keys]

    def raw_name(i: int) -> tuple[Any, ...]:
        return tuple(c.values[i] for c in keys)

    def name(i: int) -> str:
        return " / ".join(label(c.values[i], c, unit) for c, unit in zip(keys, units, strict=True))

    names = [name(i) for i in range(shape.rows)] if keys else []
    unique = len({raw_name(i) for i in range(shape.rows)}) == len(set(names)) == len(names) if keys else True  # otherwise a row is one record among several with that name
    times = shape.of("time")
    cut = truncated or picked is not None and (picked["limit"] is None or shape.rows >= picked["limit"])  # LIMIT 10 with 4 groups leaves nothing out
    facts: dict[str, Any] = {"row_count": shape.rows, "truncated": truncated, "keys": [title_of(c.name) for c in keys], "unique": unique,
                             "units": [u for u in units if u], "measures": [], "rows": []}
    for c in measures:
        pairs = [(i, v) for i, raw in enumerate(c.values) if (v := number(raw)) is not None]
        if not pairs:
            continue
        values = [v for _, v in pairs]
        total = math.fsum(values)
        stats: dict[str, Any] = {"name": c.name, "title": title_of(c.name), "style": number_style([c]), "count": len(values), "sum": total,
                                 "additive": not truncated and not NOT_ADDITIVE.search(c.name.lower()),
                                 "mean": total / len(values), "min": min(values), "max": max(values)}
        if keys and unique and len(values) > 1:
            top, low = max(pairs, key=lambda p: p[1]), min(pairs, key=lambda p: p[1])
            stats |= {"highest": {"label": names[top[0]], "value": top[1], "ties": values.count(top[1])},
                      "lowest": {"label": names[low[0]], "value": low[1], "ties": values.count(low[1])}}
            ranked = sorted(pairs, key=lambda p: -p[1])[:4]
            if not cut and not times and "rank" not in c.name.lower() and len(values) > 2 and len({v for _, v in ranked}) == len(ranked):  # without ties a place is a place
                stats["ranking"] = [(names[i], v) for i, v in ranked[:3]]
        ordered = sorted((p for p in pairs if times[0].values[p[0]] is not None), key=lambda p: times[0].values[p[0]]) if times else []
        if len(keys) == 1 and unique and len(ordered) > 1:
            first, last = ordered[0], ordered[-1]
            stats["trend"] = {"first": {"label": names[first[0]], "value": first[1]}, "last": {"label": names[last[0]], "value": last[1]},
                              "change": last[1] - first[1],
                              # From a loss to a profit, or from nothing, a percentage has no meaning.
                              "change_pct": (last[1] - first[1]) / first[1] * 100 if first[1] > 0 and last[1] >= 0 else None}
            steps = [(b[1] - a[1], a, b) for a, b in itertools.pairwise(ordered)
                     if follows(times[0].values[a[0]], times[0].values[b[0]], units[0])] if len(ordered) > 2 else []
            for kind, sign in (("rise", 1), ("fall", -1)):
                best = max(steps, key=lambda s: sign * s[0], default=None)
                if best and sign * best[0] > 0 and sum(s[0] == best[0] for s in steps) == 1:
                    stats["trend"][kind] = {end: {"label": names[p[0]], "value": p[1]} for end, p in (("from", best[1]), ("to", best[2]))}
        facts["measures"].append(stats)
    if cut:
        facts["cut"] = {"by": None, "first": bool(picked and picked["limit"])}  # first: the rows that come first in an order
        decides = next((c for c in measures if picked and picked["by"] and c.name.lower() == picked["by"].lower()), None)
        kept = [v for raw in decides.values if (v := number(raw)) is not None] if decides else []
        if picked and decides and names and unique and not truncated and len(kept) == shape.rows > 1 and kept == sorted(kept, reverse=not picked["lowest"]):
            facts["cut"] |= {"by": decides.name, "title": title_of(decides.name), "style": number_style([decides]), "lowest": picked["lowest"],
                            "rows": list(zip(names, kept, strict=True))[:MOST_NAMED], "last": (names[-1], kept[-1])}
    for i in range(min(shape.rows, ROWS_SHOWN)):
        facts["rows"].append({"label": names[i] if keys else None, "parts": [label(c.values[i], c, unit) for c, unit in zip(keys, units, strict=True)],
                              "values": {c.name: number(c.values[i]) for c in measures}})
    return facts
