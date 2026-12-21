"""How a query picked its rows. "Which 3 products had the lowest revenue?" returns three rows, and the highest of
those is not the highest of the data. A summary has to know that."""

from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

UNKNOWN: dict[str, Any] = {"limit": None, "by": None, "lowest": False}
DATES = (exp.Interval, exp.TimestampTrunc, exp.DateTrunc, exp.Extract, exp.Year, exp.Quarter, exp.Month, exp.Week, exp.Day)


def picked(sql: str | None) -> dict[str, Any] | None:
    """None if the result shows every group or row that matches the filters. Otherwise the limit and, for a plain
    "first N by a column of the result", that column and whether the lowest come first."""
    if not sql:
        return None
    try:
        root: Any = sqlglot.parse_one(sql, dialect="duckdb")
    except (SqlglotError, RecursionError):
        return UNKNOWN
    while isinstance(root, exp.Subquery | exp.Paren) and root.this is not None and not root.args.get("limit"):
        root = root.this
    last = root.args.get("limit")
    if _picks(root, last):
        return UNKNOWN
    if last is None:
        return None
    count = last.args.get("expression")
    if not (isinstance(last, exp.Limit) and isinstance(count, exp.Literal) and count.name.isdigit()):
        return UNKNOWN
    by, lowest = _order(root)
    return {"limit": int(count.name), "by": by, "lowest": lowest}


def _picks(root: exp.Expression, last: exp.Expression | None) -> bool:
    """Whether anything but the final LIMIT leaves out rows because of a computed value or a comparison between rows.
    An ordinary filter on the data does not count. In doubt the answer is yes: the summary is then only more careful."""
    for node in root.walk():
        if node is not last and isinstance(node, exp.Limit | exp.Fetch | exp.Offset | exp.Qualify | exp.Except | exp.Intersect | exp.TableSample):
            return True
        if isinstance(node, exp.Distinct) and node.args.get("on"):
            return True
        if isinstance(node, exp.Having) and not all(_not_empty(c) for c in _conditions(node.this)):
            return True
    ctes = {c.alias.lower() for c in root.find_all(exp.CTE)}
    computed = _computed(root)
    for select in root.find_all(exp.Select):
        joins = select.args.get("joins") or []
        sources = [part.this for part in (select.args.get("from"), *joins) if part is not None]
        names = computed if any(not isinstance(s, exp.Table) or s.name.lower() in ctes for s in sources) else set()
        where = select.args.get("where")
        conditions = [c for part in (where.this if where else None, *(j.args.get("on") for j in joins)) if part is not None for c in _conditions(part)]
        if any(_compares(c, names) for c in conditions) or any(u.name.lower() in names for j in joins for u in j.args.get("using") or []):
            return True
        if any(str(j.args.get(k) or "").upper() in ("SEMI", "ANTI", "ASOF") for j in joins for k in ("kind", "side", "method")):
            return True
    return False


def _conditions(condition: exp.Expression) -> list[exp.Expression]:
    condition = condition.unnest()
    return [c.unnest() for c in condition.flatten()] if isinstance(condition, exp.And) else [condition]


def _not_empty(condition: exp.Expression) -> bool:
    return isinstance(condition, exp.Not) and isinstance(condition.this, exp.Is) and isinstance(condition.this.expression, exp.Null)


def _compares(condition: exp.Expression, computed: set[str]) -> bool:
    """A condition on a computed value, on the result of a subquery, or between the rows of two tables."""
    if _not_empty(condition):
        return False
    dates = [d for d in condition.find_all(*DATES) if not (inner := d.find_ancestor(exp.Select)) or inner is condition.find_ancestor(exp.Select)]
    if dates and not condition.find(exp.Or):
        return False  # "the last three months", also when the last date comes from a query
    columns = list(condition.find_all(exp.Column))
    if condition.find(exp.Select) or any(c.name.lower() in computed for c in columns):
        return True
    return not isinstance(condition, exp.EQ) and len({c.table.lower() for c in columns if c.table}) > 1


def _computed(root: exp.Expression) -> set[str]:
    """The names under which WITH queries and subqueries offer a computed value, such as a total or a rank."""
    names: set[str] = set()
    bodies = [(n.this, {c.name.lower() for c in (n.args.get("alias") or exp.TableAlias()).args.get("columns") or []})
              for n in root.find_all(exp.CTE, exp.Subquery)]
    while True:
        before = len(names)
        for body, given in bodies:
            selects = [body] if isinstance(body, exp.Select) else list(body.find_all(exp.Select))
            found = {p.alias_or_name.lower() or p.sql(dialect="duckdb").lower() for s in selects for p in s.expressions
                     if p.find(exp.AggFunc, exp.Window, exp.Select, exp.Anonymous) or any(c.name.lower() in names for c in p.find_all(exp.Column))}
            if found and (given or len(selects) > 1):  # names by position: take them all
                found |= given | {p.alias_or_name.lower() for p in selects[0].expressions}
            names |= found
        if len(names) == before:
            return names


def _order(root: Any) -> tuple[str | None, bool]:
    """The result column that decides which rows are kept, if the first ORDER BY term is one."""
    order = root.args.get("order")
    if not isinstance(root, exp.Select) or order is None or not order.expressions:
        return None, False
    first = order.expressions[0]
    term, lowest = (first.this, not first.args.get("desc")) if isinstance(first, exp.Ordered) else (first, True)
    shown = root.expressions
    star = any(isinstance(p, exp.Star) or isinstance(p, exp.Column) and isinstance(p.this, exp.Star) for p in shown)
    if isinstance(term, exp.Literal) and not term.is_string and term.name.isdigit() and not star and 0 < int(term.name) <= len(shown):
        return shown[int(term.name) - 1].alias_or_name or None, lowest
    for p in shown:
        if (isinstance(term, exp.Column) and not term.table and p.alias_or_name.lower() == term.name.lower()) or p.unalias() == term:
            return p.alias_or_name or None, lowest
    return (term.name, lowest) if star and isinstance(term, exp.Column) else (None, False)
