"""The SQL guard: the only producer of `SafeSQL`, and the boundary between generated text and the engine.

Every check works on the parsed tree. The statement that reaches DuckDB is regenerated from that checked
tree rather than copied from the input, so nothing the parser skipped or read differently (comments,
odd quoting) can travel along with it.
"""

import difflib
import logging
import re
import threading
from collections.abc import Iterator, Mapping
from dataclasses import dataclass, field

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.errors import OptimizeError, SqlglotError
from sqlglot.optimizer.qualify import qualify

from app.engine.base import _GUARD_KEY, SafeSQL
from app.nl2sql.allowed_functions import (
    AGGREGATES,
    CAST_TYPES,
    FUNCTIONS,
    NAMED_AGGREGATES,
    NAMED_FUNCTIONS,
    SYNTAX,
)

logging.getLogger("sqlglot").setLevel(logging.ERROR)
logger = logging.getLogger(__name__)

DIALECT = "duckdb"
MAX_JOINS = 6
MAX_DEPTH = 5
MAX_EXPANDED = 5_000  # expressions and columns once every alias and star is written out
_MIXED_INTERVAL = re.compile(r"\binterval\s*'[^':]*[a-z][^':]*\d:\d", re.IGNORECASE)
Schema = Mapping[str, Mapping[str, str]]  # table -> column -> application type

MESSAGES = {
    "PARSE_ERROR": "The SQL could not be read.",
    "MULTIPLE_STATEMENTS": "Only one statement is allowed.",
    "FORBIDDEN_STATEMENT": "Only read-only SELECT statements are allowed.",
    "UNKNOWN_TABLE": "The query uses a table that is not in this dataset.",
    "TABLE_FUNCTION": "Reading from files, addresses or table functions is not allowed.",
    "UNKNOWN_COLUMN": "The query uses a column that its tables do not have.",
    "AMBIGUOUS_COLUMN": "The query uses a column name that several of its tables have.",
    "FORBIDDEN_FUNCTION": "The query uses a function that is not allowed.",
    "TOO_MANY_JOINS": f"At most {MAX_JOINS} joins are allowed.",
    "CARTESIAN_JOIN": "Tables must be joined with a condition that links them.",
    "TOO_COMPLEX": "The query is too complex.",
}


@dataclass(frozen=True)
class Violation:
    code: str
    detail: str

    def as_dict(self) -> dict[str, str]:
        return {"code": self.code, "detail": self.detail}


@dataclass
class Verdict:
    violations: list[Violation] = field(default_factory=list)
    safe_sql: SafeSQL | None = None
    tree: exp.Expression | None = None  # qualified; only set when the guard passed

    @property
    def ok(self) -> bool:
        return self.safe_sql is not None

    @property
    def message(self) -> str:
        return MESSAGES[self.violations[0].code] if self.violations else ""

    @property
    def summary(self) -> str:
        return "; ".join(f"{v.code}: {v.detail}" for v in self.violations)


class _Rejected(Exception):
    def __init__(self, *violations: Violation):
        self.violations = list(violations)


def check(sql: str, schema: Schema, max_rows: int, max_length: int) -> Verdict:
    """Run all checks. `safe_sql` is set only if every one of them passed."""
    try:
        root = _parse(sql, max_length)
        _statement(root)
        _nodes(root)
        _depth(root)
        _tables(root, schema)
        _joins(root)
        _expansion(root, schema)
        qualified = _columns(root, schema)
        _cartesian(qualified)
        text = f"SELECT * FROM (\n{root.sql(dialect=DIALECT, comments=False)}\n) AS q LIMIT {int(max_rows) + 1}"
        _second_opinion(text)
        return Verdict(safe_sql=SafeSQL(text, _GUARD_KEY), tree=qualified)
    except _Rejected as exc:
        return Verdict(violations=exc.violations)
    except RecursionError:
        return Verdict(violations=[Violation("TOO_COMPLEX", "expression nesting")])


def _parse(sql: str, max_length: int) -> exp.Expression:
    if len(sql) > max_length:
        raise _Rejected(Violation("PARSE_ERROR", f"the SQL is longer than {max_length} characters"))
    if "\x00" in sql:
        raise _Rejected(Violation("PARSE_ERROR", "the SQL contains a null character"))
    if _MIXED_INTERVAL.search(sql):  # the parser would silently drop the time of day
        raise _Rejected(Violation("PARSE_ERROR", "write INTERVAL '1 day 02:30:00' as INTERVAL '1 day' + INTERVAL '02:30:00'"))
    try:
        parsed = sqlglot.parse(sql, dialect=DIALECT)
    except SqlglotError as exc:
        raise _Rejected(Violation("PARSE_ERROR", _first_line(str(exc)))) from exc
    statements = [s for s in parsed if s is not None and not isinstance(s, exp.Semicolon)]
    if not statements:
        raise _Rejected(Violation("PARSE_ERROR", "there is no statement"))
    if len(statements) > 1:
        raise _Rejected(Violation("MULTIPLE_STATEMENTS", f"{len(statements)} statements"))
    return statements[0]


def _first_line(text: str) -> str:
    return re.sub(r"\x1b\[\d*m", "", text).split("\n")[0][:200]


def _statement(root: exp.Expression) -> None:
    body = root
    while isinstance(body, exp.Subquery | exp.Paren) and body.this is not None:
        body = body.this
    if not isinstance(body, exp.Select | exp.SetOperation):
        name = str(root.this) if isinstance(root, exp.Command) else root.key
        raise _Rejected(Violation("FORBIDDEN_STATEMENT", name.upper()[:40]))


def _nodes(root: exp.Expression) -> None:
    """Every node in the tree must be on an allow-list. An unknown construct is a rejection, not a pass."""
    found: list[Violation] = []

    def reject(code: str, detail: str) -> None:
        violation = Violation(code, detail[:80])
        if violation not in found:
            found.append(violation)

    for node in root.walk():
        kind = type(node)
        if isinstance(node, exp.Anonymous):
            if node.name.lower() not in NAMED_FUNCTIONS or _qualified_call(node):
                code = "TABLE_FUNCTION" if isinstance(node.parent, exp.Table) else "FORBIDDEN_FUNCTION"
                reject(code, node.name.lower())
            elif isinstance(node.parent, exp.Table):
                reject("TABLE_FUNCTION", node.name.lower())
        elif isinstance(node, exp.Table):
            if not isinstance(node.this, exp.Identifier):
                reject("TABLE_FUNCTION", node.this.sql(DIALECT).split("(")[0].lower() if node.this else "expression")
        elif kind in FUNCTIONS:
            if isinstance(node, exp.Cast) and not _castable(node.to):
                reject("FORBIDDEN_FUNCTION", f"cast to {node.to.sql(DIALECT)}")
            if _qualified_call(node):
                reject("FORBIDDEN_FUNCTION", "schema-qualified function")
        elif kind in SYNTAX:
            if isinstance(node, exp.With) and node.args.get("recursive"):
                reject("FORBIDDEN_STATEMENT", "WITH RECURSIVE")
            if isinstance(node, exp.Select) and (node.args.get("into") or node.args.get("locks")):
                reject("FORBIDDEN_STATEMENT", "SELECT INTO" if node.args.get("into") else "FOR UPDATE")
        elif isinstance(node, exp.UDTF):
            reject("TABLE_FUNCTION", node.key)
        elif isinstance(node, exp.Func) and not isinstance(node, exp.Binary | exp.Connector):
            reject("TABLE_FUNCTION" if isinstance(node.parent, exp.Table) else "FORBIDDEN_FUNCTION", node.sql_name().lower())
        else:
            reject("FORBIDDEN_STATEMENT", node.key.upper())
    if found:
        raise _Rejected(*found)


def _qualified_call(node: exp.Expression) -> bool:
    return isinstance(node.parent, exp.Dot)


def _castable(kind: exp.Expression) -> bool:
    return isinstance(kind, exp.DataType) and kind.this in CAST_TYPES


def _ancestors(node: exp.Expression) -> Iterator[exp.Expression]:
    parent = node.parent
    while parent is not None:
        yield parent
        parent = parent.parent


def _depth(root: exp.Expression) -> None:
    for select in root.find_all(exp.Select):
        depth = sum(1 for a in _ancestors(select) if isinstance(a, exp.Select))
        if depth > MAX_DEPTH:
            raise _Rejected(Violation("TOO_COMPLEX", f"subqueries nested more than {MAX_DEPTH} deep"))


def _visible_ctes(table: exp.Expression) -> dict[str, exp.CTE]:
    """CTEs a table reference can see: those of every enclosing query, and inside a WITH only earlier ones."""
    visible: dict[str, exp.CTE] = {}
    child = table
    for parent in _ancestors(table):
        if isinstance(parent, exp.With):
            for cte in parent.expressions:
                if cte is child:
                    break
                visible.setdefault(cte.alias.lower(), cte)
        elif isinstance(parent, exp.Query) and (block := parent.args.get("with")) is not None and block is not child:
            for cte in block.expressions:
                visible.setdefault(cte.alias.lower(), cte)
        child = parent
    return visible


def _closest(name: str, options: list[str]) -> str:
    near = difflib.get_close_matches(name.lower(), options, n=3, cutoff=0.5)
    return f"; closest: {', '.join(near)}" if near else ""


def _tables(root: exp.Expression, schema: Schema) -> None:
    found: list[Violation] = []
    for table in root.find_all(exp.Table):
        if table.args.get("db") or table.args.get("catalog"):
            name = ".".join(p.name for p in table.parts)
            found.append(Violation("UNKNOWN_TABLE", f"{name[:80]} (schema-qualified names are not allowed)"))
        elif table.name.lower() not in schema and table.name.lower() not in _visible_ctes(table):
            tables = list(schema)
            hint = _closest(table.name, tables) or f"; tables: {', '.join(tables[:20])}"
            found.append(Violation("UNKNOWN_TABLE", f"{table.name[:80]}{hint}"))
    if found:
        raise _Rejected(*dict.fromkeys(found))


def _joins(root: exp.Expression) -> None:
    joins = list(root.find_all(exp.Join))
    if len(joins) > MAX_JOINS:
        raise _Rejected(Violation("TOO_MANY_JOINS", f"{len(joins)} joins"))
    for join in joins:
        method = str(join.args.get("method") or "").upper()
        if method == "NATURAL":  # every table has _row_id, so this would silently match unrelated rows
            raise _Rejected(Violation("CARTESIAN_JOIN", "NATURAL JOIN; write the join condition with ON or USING"))
        if method == "POSITIONAL" or str(join.args.get("kind") or "").upper() == "POSITIONAL":
            raise _Rejected(Violation("CARTESIAN_JOIN", "POSITIONAL JOIN; write the join condition with ON or USING"))


def _expansion(root: exp.Expression, schema: Schema) -> None:
    """`SELECT 1 AS a, a+a AS b, b+b AS c` doubles with every step, and `*, *` with every level. Count what it
    would become before anything writes it out. The count errs on the high side."""
    widths: dict[int, int] = {}

    def width(query: exp.Expression | None) -> int:
        """Number of columns a query or table returns."""
        if query is None:
            return 1
        if id(query) not in widths:
            widths[id(query)] = 1  # also ends a circular reference
            widths[id(query)] = measure(query)
        return widths[id(query)]

    def measure(query: exp.Expression) -> int:
        if isinstance(query, exp.Table):
            cte = _visible_ctes(query).get(query.name.lower())
            return width(cte.this) if cte else len(schema.get(query.name.lower(), ())) or 1
        if isinstance(query, exp.Subquery | exp.CTE):
            return width(query.this)
        if isinstance(query, exp.SetOperation):
            return max(width(query.left), width(query.right))
        if not isinstance(query, exp.Select):
            return 1
        sources = [query.args["from"].this] if query.args.get("from") else []
        sources += [j.this for j in query.args.get("joins") or []]
        every = sum(width(s) for s in sources) or 1
        return min(sum(every if p.is_star else 1 for p in query.expressions), MAX_EXPANDED + 1)

    total = 0
    for select in root.find_all(exp.Select):
        total += width(select)
        sizes: dict[str, int] = {}

        def size(part: exp.Expression, known: dict[str, int] = sizes) -> int:
            return sum(known.get(n.name.lower(), 1) if isinstance(n, exp.Column) else 1 for n in part.walk())

        for projection in select.expressions:
            cost = size(projection)
            total += cost
            if projection.alias:
                sizes[projection.alias.lower()] = cost
            if total > MAX_EXPANDED:
                break
        total += sum(size(part) for key in ("where", "group", "having", "qualify", "order")
                     if (part := select.args.get(key)) is not None)
        if total > MAX_EXPANDED:
            raise _Rejected(Violation("TOO_COMPLEX", "aliases that build on each other, or repeated stars, make it too large"))


def _output(source: exp.Expression, schema: Schema, known: dict[int, set[str]]) -> set[str]:
    """The column names a table, WITH query or subquery offers. For messages only, so an odd case may give too few.
    `known` keeps the names per query, so that stars on stars are followed once."""
    if given := {c.name.lower() for c in (source.args.get("alias") or exp.TableAlias()).args.get("columns") or []}:
        return given  # a(x, y)
    query = source.this if isinstance(source, exp.Subquery) else source
    if isinstance(source, exp.Table):
        cte = _visible_ctes(source).get(source.name.lower())
        if cte is None:
            return {c.lower() for c in schema.get(source.name.lower(), {})}
        if given := {c.name.lower() for c in (cte.args.get("alias") or exp.TableAlias()).args.get("columns") or []}:
            return given
        query = cte.this
    while isinstance(query, exp.SetOperation | exp.Subquery):
        query = query.this
    if not isinstance(query, exp.Select):
        return set()
    if id(query) in known:
        return known[id(query)]
    names = known[id(query)] = set()
    for p in query.expressions:
        if isinstance(p, exp.Star) or isinstance(p, exp.Column) and isinstance(p.this, exp.Star):
            for inner in _sources(query):
                if isinstance(p, exp.Star) or inner.alias_or_name.lower() == p.table.lower():
                    names |= _output(inner, schema, known)
        else:
            names.add(p.alias_or_name.lower())
    return names


def _sources(select: exp.Expression) -> list[exp.Expression]:
    parts = [select.args.get("from"), *(select.args.get("joins") or [])]
    return [p.this for p in parts if p is not None and p.this is not None]


def _sources_with(root: exp.Expression, column: str, schema: Schema) -> list[str]:
    """The names of the tables that make an unqualified column ambiguous, if there is such a place. For the message only."""
    known: dict[int, set[str]] = {}
    looked_at: set[int] = set()
    for node in root.find_all(exp.Column):
        if node.name.lower() != column or node.table:
            continue
        select = node.find_ancestor(exp.Select)
        if select is None or id(select) in looked_at:
            continue
        looked_at.add(id(select))
        if any(column in {u.name.lower() for u in j.args.get("using") or []} for j in select.args.get("joins") or []):
            continue  # USING makes one column of the two
        having = [source.alias_or_name for source in _sources(select) if column in _output(source, schema, known)]
        if len(having) > 1:
            return having
    return []


def _unresolved(root: exp.Expression, name: str, schema: Schema) -> Violation:
    """Why a column was not found. "category does not exist; closest: category" makes the model give up, so for a
    column that exists the message says what to change."""
    column = name.split(".")[-1].lower()
    if "." not in name and (several := _sources_with(root, column, schema)):
        named = [n[:80] for n in several if n]
        where = f" ({', '.join(named[:5])})" if named else ""
        advice = f"write the table in front, for example {named[0]}.{column[:80]}" if named else "give each subquery a name and write it in front"
        return Violation("AMBIGUOUS_COLUMN", f"{column[:80]} is in more than one table of this query{where}; {advice}")
    if owners := [t for t, columns in schema.items() if column in columns]:
        return Violation("UNKNOWN_COLUMN", f"{name[:80]} is not available in this part of the query; {column[:80]} is a column of "
                                           f"{', '.join(owners[:5])}, so read it with FROM or JOIN and use that name or its alias")
    return Violation("UNKNOWN_COLUMN", f"{name[:80]} does not exist in the tables this part of the query reads"
                                       f"{_closest(column, sorted({c for columns in schema.values() for c in columns}))}")


def _columns(root: exp.Expression, schema: Schema) -> exp.Expression:
    """Resolve every column. Returns the tree with each column tied to its table."""
    real = {c for columns in schema.values() for c in columns}
    local = {a.alias.lower() for a in root.find_all(exp.Alias, exp.Subquery, exp.CTE)}
    local |= {c.name.lower() for a in root.find_all(exp.TableAlias) for c in a.columns}
    missing = [c.name for c in root.find_all(exp.Column) if not isinstance(c.this, exp.Star)
               and c.name.lower() not in real | local]
    if missing:
        raise _Rejected(*(Violation("UNKNOWN_COLUMN", f"{n[:80]}{_closest(n, sorted(real))}") for n in dict.fromkeys(missing)))
    try:
        return qualify(root.copy(), dialect=DIALECT, schema={t: dict(c) for t, c in schema.items()},
                       quote_identifiers=False, identify=False)
    except OptimizeError as exc:
        text = _first_line(str(exc))
        match = re.search(r"[Cc]olumn:? '?\"?([\w.]+)", text)
        name = match.group(1) if match else text
        raise _Rejected(_unresolved(root, name, schema)) from exc
    except SqlglotError as exc:
        raise _Rejected(Violation("PARSE_ERROR", _first_line(str(exc)))) from exc
    except RecursionError:
        raise
    except Exception as exc:  # noqa: BLE001 - the library stumbles over some unusual queries; what cannot be resolved does not run
        logger.warning("columns could not be resolved: %s", type(exc).__name__)
        raise _Rejected(Violation("PARSE_ERROR", "the columns of this query could not be resolved; write it in a simpler way")) from exc


_parser = duckdb.connect(":memory:", config={"enable_external_access": "false", "threads": "1"})
_parser_lock = threading.Lock()


def _second_opinion(text: str) -> None:
    """DuckDB's own parser must agree that the final text is exactly one SELECT. Nothing is executed."""
    try:
        with _parser_lock:
            kinds = [s.type for s in _parser.extract_statements(text)]
    except duckdb.Error as exc:
        raise _Rejected(Violation("PARSE_ERROR", _first_line(str(exc)))) from exc
    if len(kinds) != 1:
        raise _Rejected(Violation("MULTIPLE_STATEMENTS", f"{len(kinds)} statements"))
    if kinds[0] != duckdb.StatementType.SELECT:  # type: ignore[attr-defined]
        raise _Rejected(Violation("FORBIDDEN_STATEMENT", str(kinds[0])))


# --- cartesian products -----------------------------------------------------------------------------


def _one_row(query: exp.Expression | None) -> bool:
    """True if the query certainly returns at most one row."""
    if not isinstance(query, exp.Select):
        return False
    limit = query.args.get("limit")
    if isinstance(limit, exp.Limit) and isinstance(limit.expression, exp.Literal) and limit.expression.name in ("0", "1"):
        return True
    if query.args.get("from") is None:
        return True
    if query.args.get("group"):
        return False
    return any(_aggregates(projection) for projection in query.expressions)


def _aggregates(projection: exp.Expression) -> bool:
    for node in projection.walk(prune=lambda n: isinstance(n, exp.Query | exp.Window)):
        if type(node) in AGGREGATES or (isinstance(node, exp.Anonymous) and node.name.lower() in NAMED_AGGREGATES):
            return True
    return False


def _cartesian(root: exp.Expression) -> None:
    """Within each FROM, all multi-row sources must be linked, directly or indirectly, by a comparison."""
    for select in root.find_all(exp.Select):
        joins = select.args.get("joins") or []
        if not joins:
            continue
        sources = [select.args["from"].this, *(j.this for j in joins)]
        groups: dict[str, str] = {}
        for source in sources:
            query = source.this if isinstance(source, exp.Subquery) else None
            if isinstance(source, exp.Table) and (cte := _visible_ctes(source).get(source.name.lower())):
                query = cte.this
            if not _one_row(query):
                groups[source.alias_or_name] = source.alias_or_name

        def find(name: str, parents: dict[str, str] = groups) -> str:
            while parents[name] != name:
                name = parents[name]
            return name

        conditions = [c for c in (select.args.get("where"), *(j.args.get("on") for j in joins)) if c is not None]
        for condition in conditions:
            for test in condition.find_all(exp.Predicate):
                linked = {c.table for c in test.find_all(exp.Column)} & set(groups)
                first, *rest = sorted(linked) or [""]
                for other in rest:
                    groups[find(other)] = find(first)
        if len({find(n) for n in groups}) > 1:
            raise _Rejected(Violation("CARTESIAN_JOIN", f"no condition links {' and '.join(sorted(groups)[:4])}"))


# --- filters, for the zero-row hint -----------------------------------------------------------------


def text_filters(tree: exp.Expression, schema: Schema) -> list[tuple[str, str, str]]:
    """(table, column, literal) for each comparison of a text column with a fixed value."""
    aliases = {t.alias_or_name: t.name.lower() for t in tree.find_all(exp.Table)}
    out: list[tuple[str, str, str]] = []
    for test in tree.find_all(exp.EQ, exp.In, exp.Like, exp.ILike):
        column = next(test.find_all(exp.Column), None)
        table = aliases.get(column.table, "") if column else ""
        if column is None or schema.get(table, {}).get(column.name) != "TEXT":
            continue
        out.extend((table, column.name, lit.name) for lit in test.find_all(exp.Literal) if lit.is_string)
    return out
