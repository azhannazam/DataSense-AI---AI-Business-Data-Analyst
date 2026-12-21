"""Summaries written by code. The main sentence, used alone when the model does not choose or is switched off."""

from typing import Any

from app.narrative.facts import show_as


def answer(facts: dict[str, Any], filters: list[tuple[str, str, str]]) -> str:
    rows, measures = facts["row_count"], facts["measures"]
    if rows == 0:
        used = "; ".join(f"{column} = “{value}”" for _, column, value in filters)
        return "No rows match this question." + (f" Filters used: {used}." if used else "")
    if rows == 1:
        return _single(facts)
    if not measures:
        return f"The result has {rows:,} rows."
    if text := first_rows(facts):
        return text
    m = measures[0]
    title = m["title"]
    if trend := m.get("trend"):
        change = f" ({change_of(trend, m['style'])})" if change_of(trend, m["style"]) else ""
        first, last = pair(trend["first"]["value"], trend["last"]["value"], m["style"])
        text = f"From {trend['first']['label']} to {trend['last']['label']}, {title.lower()} went from {first} to {last}{change}."
        return text if (facts.get("cut") or {}).get("first") else among(facts, text, "From")  # the last six months are a development
    if m["min"] == m["max"]:
        return among(facts, f"{title} is {show_as(m['min'], m['style'])} in all {rows:,} rows." if m["count"] == rows else (
            f"{title} is {show_as(m['min'], m['style'])} in {m['count']:,} of {rows:,} rows and empty in the others."), title)
    low, high = pair(m["min"], m["max"], m["style"])
    if (highest := m.get("highest")) and highest["ties"] == m["lowest"]["ties"] == 1:
        what = f"{title}: " if len(measures) > 1 else ""
        return among(facts, f"{what}{highest['label']} is highest at {high}; {m['lowest']['label']} is lowest at {low} ({rows:,} {'rows' if len(measures) > 1 else 'groups'}{without_value(m, rows)}).")
    return among(facts, f"{title} ranges from {low} to {high} across {m['count']:,} rows" + (
        f", with an average of {show_as(m['mean'], m['style'])}." if m["additive"] else "."), title)


def first_rows(facts: dict[str, Any]) -> str | None:
    """The answer to "the 3 lowest": which rows the query picked, and by what."""
    cut, rows = facts.get("cut"), facts["row_count"]
    if not cut or not cut["by"]:
        return None
    start = f"The {rows:,} {'lowest' if cut['lowest'] else 'highest'} by {cut['title'].lower()}"
    if rows > len(cut["rows"]):
        (first, a), (last, b) = cut["rows"][0], cut["last"]
        return f"{start} run from {first} ({show_as(a, cut['style'])}) to {last} ({show_as(b, cut['style'])})."
    return f"{start}: " + ", ".join(f"{label} ({show_as(value, cut['style'])})" for label, value in cut["rows"]) + "."


def among(facts: dict[str, Any], text: str, opening: str = "") -> str:
    """Says so when the query picked only some rows. `opening` is the start of the sentence if it is not a name."""
    if not facts.get("cut"):
        return text
    if opening and text.startswith(opening):
        text = text[0].lower() + text[1:]
    return f"Among these {facts['row_count']:,} rows, {text}"


def _single(facts: dict[str, Any]) -> str:
    label, measures = facts["rows"][0]["label"], facts["measures"]
    if not measures:
        empty = label is None or label == "(empty)"
        return "The result is empty: there is no value." if empty else f"The result is {label}."
    values = [f"{m['title']} is {show_as(m['sum'], m['style'])}" for m in measures[:4]]
    if label:
        return f"{label}: " + "; ".join(v[0].lower() + v[1:] for v in values) + "."
    return f"The result is {show_as(measures[0]['sum'], measures[0]['style'])}." if len(measures) == 1 else "; ".join(values) + "."


def pair(a: float, b: float, style: str) -> tuple[str, str]:
    """Two values that differ must not read the same: 0.999 and 0.9951 are not both 1.00."""
    texts = show_as(a, style), show_as(b, style)
    factor, sign = (100 if style == "percent:1" else 1, "%") if style.startswith("percent") else (1, "")
    digits = 6
    while texts[0] == texts[1] and a != b and digits <= 17:
        texts = f"{a * factor:,.{digits}g}{sign}", f"{b * factor:,.{digits}g}{sign}"
        digits += 1
    return texts


def change_of(trend: dict[str, Any], style: str) -> str:
    """From 10% to 11% is one percentage point, not ten percent."""
    if style.startswith("percent"):
        return f"{trend['change'] * (100 if style == 'percent:1' else 1):+,.1f} percentage points"
    return f"{trend['change_pct']:+,.1f}%" if trend["change_pct"] is not None else ""


def without_value(m: dict[str, Any], rows: int) -> str:
    return f", {rows - m['count']:,} without a value" if m["count"] < rows else ""
