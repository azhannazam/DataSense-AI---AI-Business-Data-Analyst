"""Starter questions, written from the dataset's own columns. No model call."""

from collections.abc import Sequence

from app.models import DatasetColumn, DatasetTable


def _title(c: DatasetColumn) -> str:
    return (c.source_name or c.column_name).replace("_", " ").strip().lower()


def _plural(word: str) -> str:
    if word.endswith("y") and word[-2:-1] not in "aeiou":
        return word[:-1] + "ies"
    return word if word.endswith("s") else word + "s"


def starter_questions(tables: Sequence[DatasetTable]) -> list[str]:
    """At most six, from the largest table. Each one needs the columns it names to exist."""
    if not tables:
        return []
    table = max(tables, key=lambda t: t.row_count)
    role = {r: [c for c in table.active_columns if c.semantic_role == r] for r in ("MEASURE", "DIMENSION", "TIME")}
    # Money reads best in a first question; a rate or percentage should not be summed.
    summable = [c for c in role["MEASURE"] if c.unit != "%" and not any(w in c.column_name for w in ("rate", "price", "age", "score"))]
    money = [c for c in summable if c.unit] + [c for c in summable if not c.unit]
    groups = sorted((c for c in role["DIMENSION"] if 2 <= (c.distinct_count or 0) <= 50), key=lambda c: c.distinct_count or 0)
    wide = [c for c in role["DIMENSION"] if (c.distinct_count or 0) > 5]
    out = []
    if money and groups:
        out.append(f"What is the total {_title(money[0])} by {_title(groups[0])}?")
    if money and role["TIME"]:
        out.append(f"Show the monthly trend of {_title(money[0])}")
        if groups:
            out.append(f"What was the total {_title(money[0])} by {_title(groups[0])} last quarter?")
    if money and wide:
        out.append(f"What are the top 5 {_plural(_title(wide[-1]))} by {_title(money[0])}?")
    if role["MEASURE"] and groups:
        out.append(f"What is the average {_title(role['MEASURE'][0])} for each {_title(groups[-1])}?")
    elif groups:
        out.append(f"How many rows are there for each {_title(groups[0])}?")
    out.append("What columns are in this data?")
    return list(dict.fromkeys(out))[:6]
