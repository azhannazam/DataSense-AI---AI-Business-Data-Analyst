"""Original file → parsed tables with inferred types, warnings and a preview."""

import re
from collections import Counter
from collections.abc import Callable, Iterator
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd

from app.config import get_config
from app.errors import AppError
from app.importer import naming, sniff, structure, types
from app.schemas import ImportOptions, TableOverride

PREVIEW_ROWS = 50
FLAG_NAME = r"^(is|has|was|can)_|flag|active|enabled|paid$|approved"


@dataclass
class Column:
    ordinal: int
    source_name: str
    column_name: str
    inferred_type: str
    data_type: str
    date_order: str
    unit: str | None = None
    excluded: bool = False
    overridden: bool = False
    parse_failures: int = 0
    failure_examples: list[str] = field(default_factory=list)


@dataclass
class Table:
    source_name: str
    table_name: str
    header_row: int | None
    rows: list[list[Any]]
    data: list[int]
    excluded_rows: list[structure.Excluded]
    columns: list[Column] = field(default_factory=list)
    style: str = "POINT"

    def raw(self, column: Column) -> pd.Series:
        at = column.ordinal - 1
        values = [r[at] if at < len(r) else None for r in (self.rows[i] for i in self.data)]
        return pd.Series(values, index=pd.Index([i + 1 for i in self.data], name="_row_id"), dtype=object)

    def converted(self) -> Iterator[tuple[Column, types.Converted]]:
        """Convert one column at a time, so only one raw copy is in memory."""
        for column in self.columns:
            if not column.excluded:
                yield column, types.convert(self.raw(column), column.data_type, self.style, column.date_order)


@dataclass
class Parsed:
    detected: dict[str, Any]
    tables: list[Table]
    warnings: list[dict[str, Any]]


def _warn(code: str, message: str, table: str | None = None, column: str | None = None, count: int | None = None) -> dict:
    return {"code": code, "table": table, "column": column, "message": message, "count": count}


def _n(count: int, one: str, many: str) -> str:
    return f"{count:,} {one if count == 1 else many}"


def _list(numbers: list[int]) -> str:
    return ", ".join(map(str, numbers[:3])) + (" and others" if len(numbers) > 3 else "")


def parse(path: Path, file_type: str, source_name: str, options: ImportOptions | None = None,
          progress: Callable[[float], None] = lambda _: None) -> Parsed:
    options = options or ImportOptions()
    warnings: list[dict[str, Any]] = []
    detected: dict[str, Any] = {"file_type": file_type}
    if file_type == "CSV":
        dialect = sniff.sniff_csv(path, options.encoding, options.delimiter)
        detected |= {"encoding": dialect.encoding, "delimiter": dialect.delimiter}
        if not dialect.encoding_sure:
            warnings.append(_warn("ENCODING_GUESSED", f"The text encoding was guessed as {dialect.encoding}. Check accented letters."))
        if not dialect.delimiter_sure:
            warnings.append(_warn("DELIMITER_GUESSED", "The column separator is unclear. Check that columns are split correctly."))
        rows, repaired, joined = sniff.read_csv(path, dialect)
        if repaired:
            warnings.append(_warn("STRAY_QUOTES", f"{_n(len(repaired), 'row contains', 'rows contain')} an unpaired quotation mark and {'was' if len(repaired) == 1 else 'were'} split without it. Check row {_list(repaired)}.", count=len(repaired)))
        if joined:
            warnings.append(_warn("JOINED_LINES", f"{_n(len(joined), 'row', 'rows')} may be several lines joined by a stray quotation mark. Check row {_list(joined)}.", count=len(joined)))
        sheets = [sniff.RawSheet(source_name, rows)]
    else:
        sheets = sniff.read_xlsx(path)
    progress(0.4)
    sheets = [s for s in sheets if any(structure.filled(r) for r in s.rows)]
    if not sheets:
        raise AppError("EMPTY_FILE", "The file contains no data.")

    style = options.decimal_style or _decimal_style(sheets, detected.get("delimiter") == ";", warnings)
    tables: list[Table] = []
    names = naming.table_names([s.name for s in sheets])
    unknown = set(options.tables) - {s.name for s in sheets}
    if unknown:
        raise AppError("VALIDATION_ERROR", f"The file has no table called “{sorted(unknown)[0]}”.")
    for index, (sheet, name) in enumerate(zip(sheets, names, strict=True)):
        override = options.tables.get(sheet.name, TableOverride())
        if not override.excluded:
            tables.append(_table(sheet, name, style, override, file_type, warnings))
        progress(0.4 + 0.1 * (index + 1) / len(sheets))
    if not tables:
        raise AppError("VALIDATION_ERROR", "At least one table must be imported.")

    detected["date_order"] = _infer_columns(tables, {s.name: s.formats for s in sheets}, options, warnings)
    detected["decimal_style"] = style
    progress(0.9)
    return Parsed(detected, tables, warnings)


def _decimal_style(sheets: list[sniff.RawSheet], semicolons: bool, warnings: list[dict[str, Any]]) -> str:
    values: set[Any] = set()
    for sheet in sheets:
        for row in sheet.rows[:5_000]:
            values.update(v for v in row if isinstance(v, str))
    votes = types.decimal_style_votes(list(values))
    comma, point = votes["COMMA"], votes["POINT"]
    if min(comma, point) > 0.05 * max(comma, point, 1) and min(comma, point) > 1:
        warnings.append(_warn("MIXED_DECIMAL_STYLE", "Some numbers use a decimal comma and others a decimal point. Check the number style."))
    elif votes["UNDECIDED"] and not comma and not point and semicolons:
        # Semicolon files usually come from places that write 1.037 for one thousand and thirty-seven.
        warnings.append(_warn("DECIMAL_STYLE_GUESSED", "Numbers such as 1.037 or 1,037 can mean about one or about one thousand. They were read with a decimal point. Change the number style if that is wrong."))
    return "COMMA" if comma > point else "POINT"


def _table(sheet: sniff.RawSheet, name: str, style: str, override: TableOverride, file_type: str,
           warnings: list[dict[str, Any]]) -> Table:
    cfg = get_config()
    if override.header_row and override.header_row > len(sheet.rows):
        raise AppError("VALIDATION_ERROR", f"“{sheet.name}” has only {_n(len(sheet.rows), 'row', 'rows')}, so row {override.header_row} cannot be the header.")
    found = structure.analyse(sheet.rows, style, override.header_row)
    if len(found.headers) > cfg.max_columns_per_table:
        raise AppError("TOO_MANY_COLUMNS", f"“{sheet.name}” has {len(found.headers)} columns; the limit is {cfg.max_columns_per_table}.")
    if len(found.data) > cfg.max_rows_per_table:
        raise sniff.row_limit_error()
    if not found.headers:
        raise AppError("EMPTY_FILE", f"“{sheet.name}” contains no columns.")
    if file_type == "CSV":
        _repair_ragged(sheet.rows, found, name, warnings)

    if found.header_row is None:
        warnings.append(_warn("NO_HEADER", "No header row was found, so columns are named column_1, column_2 and so on.", name))
    elif found.header_guessed and override.header_row is None:
        warnings.append(_warn("HEADER_GUESSED", f"Row {found.header_row} is used as the header, but every column is text. Check that it is right.", name))
    if found.multi_row:
        warnings.append(_warn("MULTI_ROW_HEADER", "Two header rows were combined into one. Check the column names.", name))
    if found.subtotals:
        warnings.append(_warn("SUBTOTAL_ROWS", f"{_n(found.subtotals, 'row inside the data looks like a subtotal', 'rows inside the data look like subtotals')} and would be counted twice.", name, count=found.subtotals))
    if not found.data:
        warnings.append(_warn("EMPTY_TABLE", "This table has a header but no data rows.", name))
    if sheet.uncalculated:
        warnings.append(_warn("UNCALCULATED_FORMULAS", "Some formulas have no stored result and will be empty. Open the file in Excel, save it and upload it again.", name))

    columns = [
        Column(ordinal, text or f"Column {ordinal}", slug, "TEXT", "TEXT", "DMY")
        for (ordinal, text), slug in zip(found.headers, naming.column_names(found.headers), strict=True)
    ]
    blank = sum(not text for _, text in found.headers)
    if blank and found.header_row is not None:
        warnings.append(_warn("EMPTY_COLUMN_NAME", f"{_n(blank, 'column has', 'columns have')} no name in the header.", name, count=blank))
    labels = [text.lower() for _, text in found.headers if text]
    if len(set(labels)) < len(labels):
        warnings.append(_warn("DUPLICATE_COLUMN_NAME", "Some columns share a name and were numbered.", name))
    return Table(sheet.name, name, found.header_row, sheet.rows, found.data, found.excluded, columns, style)


def _repair_ragged(rows: list[list[Any]], found: structure.Structure, name: str, warnings: list[dict[str, Any]]) -> None:
    """Short rows are padded on read; overflow is merged into the last column."""
    width = len(rows[found.header_row - 1]) if found.header_row else Counter(len(rows[i]) for i in found.data).most_common(1)[0][0]
    ragged = 0
    for i in found.data:
        row = rows[i]
        if len(row) > width and any(v is not None for v in row[width:]):
            # Not joined with a space: "500" and "250" would become the number 500 250.
            row[width - 1 :] = [", ".join(str(v) for v in row[width - 1 :] if v is not None)]
            ragged += 1
        elif len(row) < width:
            ragged += 1
    found.headers = [h for h in found.headers if h[0] <= width]
    if ragged > 5 and ragged > 0.05 * len(found.data):
        raise AppError("CORRUPT_FILE", f"{ragged:,} of {len(found.data):,} rows have a different number of fields than the header. Check the separator and quoting.")
    if ragged:
        warnings.append(_warn("RAGGED_ROWS", f"{_n(ragged, 'row has', 'rows have')} too few or too many fields. Missing fields are empty; extra text was joined to the last column.", name, count=ragged))


def _infer_columns(tables: list[Table], formats: dict[str, dict[int, str]], options: ImportOptions,
                   warnings: list[dict[str, Any]]) -> str:
    votes: dict[tuple[str, int], Counter[str]] = {}
    for table in tables:
        for column in table.columns:
            values = table.raw(column).dropna()
            texts = [v for v in values.unique() if isinstance(v, str)] if len(values) else []
            votes[table.table_name, column.ordinal] = types.date_order_votes(texts)
    total: Counter[str] = sum(votes.values(), Counter())
    file_order = options.date_order or ("MDY" if total["MDY"] > total["DMY"] else "DMY")

    for table in tables:
        override = options.tables.get(table.source_name, TableOverride())
        bad = set(override.columns) - {c.ordinal for c in table.columns}
        if bad:
            raise AppError("VALIDATION_ERROR", f"“{table.source_name}” has no column {min(bad)}.")
        for column in table.columns:
            chosen = override.columns.get(column.ordinal)
            mine = votes[table.table_name, column.ordinal]
            own = "MDY" if mine["MDY"] > mine["DMY"] else "DMY" if mine["DMY"] else file_order
            column.date_order = (chosen and chosen.date_order) or options.date_order or own
            column.excluded = bool(chosen and chosen.excluded)
            raw = table.raw(column)
            column.inferred_type = types.infer(raw, table.style, column.date_order, bool(re.search(FLAG_NAME, column.column_name)))
            column.data_type = (chosen and chosen.data_type) or column.inferred_type
            column.overridden = column.data_type != column.inferred_type
            if column.excluded:
                continue
            _check_column(table, column, types.convert(raw, column.data_type, table.style, column.date_order),
                          mine, formats.get(table.source_name, {}), options, chosen is not None and chosen.date_order is not None, warnings)
        if all(c.excluded for c in table.columns):
            raise AppError("VALIDATION_ERROR", f"At least one column of “{table.source_name}” must be imported.")
    return file_order


_DOLLARS = {"1009": "CAD", "C0C": "CAD", "C09": "AUD", "1409": "NZD", "1004": "SGD", "C04": "HKD", "80A": "MXN"}


def excel_unit(number_format: str) -> str | None:
    """Excel writes a currency as [$symbol-locale], so the first "$" is not always a dollar."""
    plain = re.sub(r"\[[^\]]*\]", "", number_format)
    if "%" in plain:
        return "%"
    for symbol, locale in re.findall(r"\[\$([^\]-]+)(?:-([0-9A-Fa-f]+))?\]", number_format):
        symbol = symbol.strip()
        if symbol == "$" and locale.upper().lstrip("0") in _DOLLARS:
            return _DOLLARS[locale.upper().lstrip("0")]
        return types.CURRENCY.get(symbol) or (symbol.upper() if symbol.upper() in types.CODES else None)
    symbols = sorted(types.CURRENCY, key=len, reverse=True)
    return (next((types.CURRENCY[s] for s in symbols if s in plain), None)
            or next((c for c in types.CODES if re.search(rf"\b{c}\b", plain)), None))


def _check_column(table: Table, column: Column, result: types.Converted, votes: Counter[str], formats: dict[int, str],
                  options: ImportOptions, order_chosen: bool, warnings: list[dict[str, Any]]) -> None:
    name = table.table_name
    number_format = formats.get(column.ordinal - 1, "")
    column.unit = result.unit
    if column.unit is None and column.data_type in ("INTEGER", "DECIMAL"):
        column.unit = excel_unit(number_format)
    column.parse_failures = int(result.failed.sum())
    column.failure_examples = result.examples
    if column.parse_failures:
        kind = {"INTEGER": "whole numbers", "DECIMAL": "numbers", "DATE": "dates", "DATETIME": "dates", "BOOLEAN": "yes/no values"}[column.data_type]
        examples = ", ".join(f"'{e}'" for e in column.failure_examples)
        one = column.parse_failures == 1
        warnings.append(_warn("PARSE_FAILURES", f"{column.parse_failures:,} value{'' if one else 's'} could not be read as {kind} and will be empty (e.g. {examples}).", name, column.column_name, column.parse_failures))
    if "%" in result.units_seen and (result.plain or len(result.units_seen) > 1):
        warnings.append(_warn("MIXED_PERCENT", "The column mixes percentages and plain numbers: 10% is stored as 0.10, but 10 stays 10. Totals and averages would be wrong.", name, column.column_name))
    if len(result.units_seen - {"%"}) > 1:
        warnings.append(_warn("MIXED_CURRENCIES", f"The column mixes currencies ({', '.join(sorted(result.units_seen))}). Amounts are not converted.", name, column.column_name))
    if column.data_type in ("DATE", "DATETIME") and not order_chosen and not options.date_order:
        if votes["DMY"] and votes["MDY"]:
            warnings.append(_warn("MIXED_DATE_ORDER", "The column mixes day-first and month-first dates.", name, column.column_name))
        elif votes["AMBIGUOUS"] and not votes["DMY"] and not votes["MDY"]:
            reading = "day/month/year" if column.date_order == "DMY" else "month/day/year"
            warnings.append(_warn("AMBIGUOUS_DATE_ORDER", f"Dates read as {reading}. Change this if it is wrong.", name, column.column_name))
    if column.data_type == "TEXT" and votes["DMY"] and votes["MDY"] and votes.total() >= 0.8 * result.values.nunique():
        warnings.append(_warn("MIXED_DATE_ORDER", "The column mixes day-first and month-first dates, so it was kept as text.", name, column.column_name))
    if column.data_type == "TEXT" and column.inferred_type == "TEXT" and not column.overridden:
        texts = types.sample_of(result.values)
        numeric = sum(types.parse_number(v, table.style) is not None and not types.keeps_as_text(v) for v in texts)
        if 0.8 * len(texts) <= numeric < len(texts):
            warnings.append(_warn("MIXED_TYPES", f"{numeric:,} of {len(texts):,} checked values are numbers, so the column was kept as text. Choose a number type to calculate with it.", name, column.column_name, len(texts) - numeric))
    if table.data and result.values.isna().all() and not column.parse_failures:
        warnings.append(_warn("EMPTY_COLUMN", "The column has a name but no values.", name, column.column_name))


def preview(parsed: Parsed) -> dict[str, Any]:
    tables = []
    for table in parsed.tables:
        head = Table(**{**table.__dict__, "data": table.data[:PREVIEW_ROWS]})
        failures = []
        for at, column in enumerate(table.columns):
            if not column.excluded:
                result = types.convert(head.raw(column), column.data_type, table.style, column.date_order)
                failures += [[int(r), at] for r in result.failed.nonzero()[0]]
        tables.append({
            "source_name": table.source_name, "table_name": table.table_name, "header_row": table.header_row,
            "first_data_row": table.data[0] + 1 if table.data else None,
            "last_data_row": table.data[-1] + 1 if table.data else None,
            "row_count": len(table.data),
            "excluded_rows": [asdict(e) for e in table.excluded_rows],
            "columns": [asdict(c) for c in table.columns],
            "preview_rows": [
                [i + 1] + [types.to_text(table.rows[i][c.ordinal - 1] if c.ordinal <= len(table.rows[i]) else None)
                           for c in table.columns]
                for i in head.data
            ],
            "preview_failures": failures,
        })
    return {"detected": parsed.detected, "tables": tables, "warnings": parsed.warnings}


def needs_review(result: dict[str, Any]) -> bool:
    return bool(result["warnings"]) or any(
        e["reason"] != "BLANK_ROW" for t in result["tables"] for e in t["excluded_rows"])
