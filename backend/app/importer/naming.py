"""Safe SQL identifiers from arbitrary headers and sheet names."""

import re
import unicodedata
from functools import lru_cache

import duckdb

MAX_LENGTH = 48
IDENTIFIER = re.compile(r"^[a-z][a-z0-9_]*$")


@lru_cache
def reserved_words() -> frozenset[str]:
    with duckdb.connect(":memory:") as con:
        rows = con.execute("SELECT keyword_name FROM duckdb_keywords() WHERE keyword_category <> 'unreserved'")
        return frozenset(r[0].lower() for r in rows.fetchall())


def slug(text: str, prefix: str, fallback: str) -> str:
    """`prefix` is put in front of names that start with a digit or are SQL keywords."""
    folded = unicodedata.normalize("NFKD", text.casefold()).encode("ascii", "ignore").decode().lower()
    name = re.sub(r"[^a-z0-9]+", "_", folded).strip("_")
    if not name:
        return fallback
    if not name[0].isalpha() or name in reserved_words():
        name = f"{prefix}{name}"
    return name[:MAX_LENGTH].rstrip("_")


def unique(names: list[str]) -> list[str]:
    """De-duplicate with _2, _3 … without ever producing a name that is already taken."""
    taken: set[str] = set()
    out = []
    reserved = set(names)
    for name in names:
        candidate, n = name, 2
        while candidate in taken or (candidate != name and candidate in reserved):
            suffix = f"_{n}"
            candidate, n = name[: MAX_LENGTH - len(suffix)] + suffix, n + 1
        taken.add(candidate)
        out.append(candidate)
    return out


def column_names(headers: list[tuple[int, str]]) -> list[str]:
    return unique([slug(text, "c_", f"column_{ordinal}") for ordinal, text in headers])


def table_names(sources: list[str]) -> list[str]:
    return unique([slug(text, "t_", f"table_{i}") for i, text in enumerate(sources, 1)])
