"""Every sentence a summary can contain, written from the computed facts.

The model only chooses, by name, which of them answer the question. It cannot add a word or a number, so a summary
cannot say anything that the result does not say. A result of picked rows ("the 3 lowest") is described as such.
"""

from typing import Any

from app.narrative.facts import show_as
from app.narrative.templates import among, answer, change_of, first_rows, pair

MAX_MEASURES = 4
MAX_ROWS = 12


def write(facts: dict[str, Any]) -> dict[str, str]:
    """Name to sentence, ready to show. The standard answer comes first."""
    measures = facts["measures"][:MAX_MEASURES]
    main = answer(facts, [])
    if facts["row_count"] < 2 or not measures:
        return {"overview": main}
    trend = measures[0].get("trend")
    out = {"highest_and_lowest": main} if first_rows(facts) else {"change_over_time" if trend else "highest_and_lowest" if measures[0].get("highest") else "overview": main}
    for i, m in enumerate(measures):
        for name, text in _measure(m, facts).items():
            out.setdefault(name if not i else f"{name}_of_{m['name'][:40]}", text)
    if facts["keys"] and facts["unique"] and facts["row_count"] <= MAX_ROWS:
        for i, row in enumerate(facts["rows"], 1):
            if text := _row(row, measures):
                out[f"row_{i}"] = text
    return out


def _measure(m: dict[str, Any], facts: dict[str, Any]) -> dict[str, str]:
    title, style, out = m["title"], m["style"], {}
    if m["count"] < 2 or m["min"] == m["max"]:
        return {}
    least, most = pair(m["min"], m["max"], style)
    things = "periods" if m.get("trend") else "groups"
    if high := m.get("highest"):
        low = m["lowest"]
        top = f"highest for {high['label']}, at {most}" if high["ties"] == 1 else f"highest for {high['ties']} {things} together, at {most} each"
        end = f"lowest for {low['label']}, at {least}" if low["ties"] == 1 else f"lowest for {low['ties']} {things} together, at {least} each"
        out["highest_and_lowest"] = among(facts, f"{title} is {top}, and {end}{f' ({left} without a value)' if (left := facts['row_count'] - m['count']) else ''}.", title)
    else:
        out["range"] = among(facts, f"{title} ranges from {least} to {most}.", title)
    if ranking := m.get("ranking"):
        out["top_three"] = f"The top three by {title.lower()}: " + ", ".join(f"{label} ({show_as(value, style)})" for label, value in ranking) + "."
    if (trend := m.get("trend")) and not first_rows(facts):  # the three best months are not a development
        first, last = pair(trend["first"]["value"], trend["last"]["value"], style)
        share = f", a change of {change}" if (change := change_of(trend, style)) else ""
        text = f"{title} went from {first} in {trend['first']['label']} to {last} in {trend['last']['label']}{share}."
        out["change_over_time"] = text if (facts.get("cut") or {}).get("first") else among(facts, text, title)
        for kind, word in (("rise", "increase"), ("fall", "decrease")):
            if step := trend.get(kind):
                before, after = pair(step["from"]["value"], step["to"]["value"], style)
                out[f"biggest_{word}"] = among(facts, f"The largest {word} in {title.lower()} from one {'date in the result' if 'day' in facts['units'] else 'period'} to the next was from {step['from']['label']} "
                                          f"({before}) to {step['to']['label']} ({after}).", "The largest")
    if m["additive"]:
        out["total"] = f"{title} adds up to {show_as(m['sum'], style)} over {'all ' if m['count'] == facts['row_count'] else ''}{m['count']:,} rows {'of the result' if m['count'] == facts['row_count'] else 'with a value'}."
        out["average"] = f"The average {title.lower()} per row {'of the result' if m['count'] == facts['row_count'] else 'with a value'} is {show_as(m['mean'], style)}."
    return out


def _row(row: dict[str, Any], measures: list[dict[str, Any]]) -> str:
    values = [f"{m['title'].lower()} is {show_as(v, m['style'])}" for m in measures if (v := row["values"].get(m["name"])) is not None]
    return f"{row['label']}: {'; '.join(values)}." if values else ""
