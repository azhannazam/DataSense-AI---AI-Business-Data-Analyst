"""The compact schema text the model sees. Built from stored metadata, never from a full data dump."""

import re
from collections.abc import Sequence
from datetime import date, timedelta

from app.models import DatasetColumn, DatasetTable, loads
from app.services.settings import RuntimeSettings


def engine_schema(tables: Sequence[DatasetTable]) -> dict[str, dict[str, str]]:
    """What the guard checks against: every loaded column of every table."""
    return {t.table_name: {"_row_id": "INTEGER", **{c.column_name: c.data_type for c in t.active_columns}} for t in tables}


def _clean(text: object, limit: int = 60) -> str:
    """Cell text goes into a delimited block: no line breaks, no tag characters, bounded length."""
    flat = re.sub(r"[\s<>]+", " ", str(text)).strip()
    return flat[:limit] + ("…" if len(flat) > limit else "")


def _number(text: str | float | None) -> str:
    try:
        value = float(text)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return _clean(text)
    return f"{value:,.2f}".rstrip("0").rstrip(".") if value % 1 else f"{value:,.0f}"


def _facts(c: DatasetColumn, distinct_max: int) -> str:
    parts = []
    if c.data_type in ("TEXT", "BOOLEAN"):
        top = [str(v["value"]) for v in loads(c.top_values_json, [])]
        distinct = c.distinct_count or 0
        if c.data_type == "TEXT" and 0 < distinct <= min(distinct_max, len(top)):
            parts.append("values: " + ", ".join(f'"{_clean(v)}"' for v in sorted(top)))
        elif c.data_type == "TEXT":
            parts.append(f"{distinct:,} distinct, e.g. " + ", ".join(f'"{_clean(v)}"' for v in top[:3]))
    elif c.min_value is not None:
        show = _number if c.data_type in ("INTEGER", "DECIMAL") else _clean
        parts.append(f"range {show(c.min_value)} .. {show(c.max_value)}")
        if c.mean is not None and c.semantic_role == "MEASURE":
            parts.append(f"mean {_number(c.mean)}")
    if c.null_count:
        parts.append(f"{c.null_count:,} empty")
    if c.unit:
        fraction = c.unit == "%" and c.max_value is not None and float(c.max_value) <= 1
        parts.append("a fraction: 0.15 means 15%" if fraction else f"unit: {_clean(c.unit)}")
    if c.source_name and re.sub(r"\W+", "_", c.source_name.lower()).strip("_") != c.column_name:
        parts.append(f'header "{_clean(c.source_name)}"')
    if c.description:
        parts.append(f"meaning: {_clean(c.description, 200)}")
    return "; ".join(parts)


def _words(text: str) -> set[str]:
    return {w[:-1] if len(w) > 3 and w.endswith("s") else w for w in re.findall(r"[a-z0-9]+", text.lower())}


def _select(table: DatasetTable, question: str, limit: int) -> tuple[list[DatasetColumn], list[DatasetColumn]]:
    """For wide tables: the columns closest to the question, plus every time and identifier column."""
    columns = table.active_columns
    if len(columns) <= limit:
        return columns, []
    wanted = _words(question)

    def overlap(c: DatasetColumn) -> int:
        names = _words(f"{c.column_name} {c.source_name} {c.description or ''}".replace("_", " "))
        values = _words(" ".join(str(v["value"]) for v in loads(c.top_values_json, [])) if c.data_type == "TEXT" else "")
        return 3 * len(wanted & names) + len(wanted & values)

    always = {c.id for c in columns if c.semantic_role in ("TIME", "IDENTIFIER")}
    ranked = sorted((c for c in columns if c.id not in always), key=lambda c: (-overlap(c), c.ordinal))
    keep = always | {c.id for c in ranked[: max(limit - len(always), 5)]}
    return [c for c in columns if c.id in keep], [c for c in columns if c.id not in keep]


def relative_dates(latest: date, earliest: date | None = None) -> list[str]:
    """Calendar ranges counted back from the latest date in the data, worked out here and not by the model."""

    def month_start(day: date, back: int = 0) -> date:
        index = day.year * 12 + day.month - 1 - back
        return date(index // 12, index % 12 + 1, 1)

    def complete_until(start: date, months: int) -> bool:
        return latest >= month_start(start, -months) - timedelta(days=1)

    def period(start: date, months: int) -> str:
        return f"{start} .. {month_start(start, -months) - timedelta(days=1)}"

    month = month_start(latest)
    quarter = date(latest.year, (latest.month - 1) // 3 * 3 + 1, 1)
    last_month = month if complete_until(month, 1) else month_start(month, 1)
    last_quarter = quarter if complete_until(quarter, 3) else month_start(quarter, 3)
    out = [f"this month {month} .. {latest}", f"last month {period(last_month, 1)}",
           f"this quarter {quarter} .. {latest}", f"last quarter {period(last_quarter, 3)}",
           f"this year {date(latest.year, 1, 1)} .. {latest}"]
    if earliest is None or earliest.year < latest.year:
        out.append(f"last year {date(latest.year - 1, 1, 1)} .. {date(latest.year - 1, 12, 31)}")
    out.append(f"last 30 days {latest - timedelta(days=29)} .. {latest}")
    return out


def _day(text: str | None) -> date | None:
    try:
        return date.fromisoformat((text or "")[:10])
    except ValueError:
        return None


def build(tables: Sequence[DatasetTable], question: str, settings: RuntimeSettings, today: date) -> str:
    lines = ["DATABASE: DuckDB (SQL dialect: DuckDB / PostgreSQL-like)", f"TODAY: {today}"]
    for table in tables:
        shown, omitted = _select(table, question, settings.schema_max_columns)
        lines += ["", f'TABLE {table.table_name} ({table.row_count:,} rows), from "{_clean(table.source_name)}".'
                      + (f" {_clean(table.description, 300)}" if table.description else "")]
        width = max((len(c.column_name) for c in shown), default=0)
        for c in shown:
            facts = _facts(c, settings.schema_distinct_values_max)
            lines.append(f"  {c.column_name:<{width}}  {c.data_type:<8} {c.semantic_role.lower():<10} {facts}".rstrip())
        if omitted:
            lines.append("  Other columns, not described: " + ", ".join(c.column_name for c in omitted))
        for c in shown:
            if c.semantic_role == "TIME" and (latest := _day(c.max_value)):
                lines.append(f"  Relative dates for {c.column_name}: " + "; ".join(relative_dates(latest, _day(c.min_value))))
    lines.append("\n_row_id exists in every table and is the source row number. Use it only if asked for specific rows. "
                 "Never join on it.")
    return "\n".join(lines)
