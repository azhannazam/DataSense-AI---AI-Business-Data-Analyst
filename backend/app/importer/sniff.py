"""Read raw cells from CSV and XLSX files. Cells stay as found: text for CSV, typed values for Excel."""

import codecs
import csv
import re
import zipfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, time
from itertools import islice
from pathlib import Path
from typing import Any

import openpyxl
from charset_normalizer import from_bytes

from app.config import get_config
from app.errors import AppError

csv.field_size_limit(4 * 1024 * 1024)
DELIMITERS = (",", ";", "\t", "|")
Cell = Any  # None | str | int | float | bool | datetime | date | time


@dataclass
class RawSheet:
    name: str
    rows: list[list[Cell]]  # rows[i] is source row i + 1
    formats: dict[int, str] = field(default_factory=dict)  # column index → Excel number format
    uncalculated: bool = False


@dataclass
class CsvDialect:
    encoding: str
    delimiter: str
    quote: str
    encoding_sure: bool = True
    delimiter_sure: bool = True


def row_limit_error() -> AppError:
    limit = get_config().max_rows_per_table
    return AppError("TOO_MANY_ROWS", f"A table has more than {limit:,} rows, which is the limit.")


# --- CSV ---------------------------------------------------------------------------------------------


def detect_encoding(path: Path) -> tuple[str, bool]:
    with path.open("rb") as handle:
        head = handle.read(4)
    if head.startswith(codecs.BOM_UTF8):
        return "utf-8-sig", True
    if head.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return "utf-16", True
    data = path.read_bytes()
    try:
        data.decode("utf-8")
        return "utf-8", True
    except UnicodeDecodeError:
        pass
    high = sum(b >= 0x80 for b in data[:1_000_000])
    if high / min(len(data), 1_000_000) < 0.15:
        # Mostly ASCII with a few accented letters: Western European in practice.
        try:
            data.decode("cp1252")
            return "cp1252", False
        except UnicodeDecodeError:
            return "latin-1", False
    best = from_bytes(data[:262_144]).best()
    return (best.encoding, False) if best else ("utf-8", False)


def _quote_char(sample: str, delimiter: str) -> str:
    edge = re.escape(delimiter)
    single = len(re.findall(rf"(?:^|{edge})'[^'\n]*'(?={edge}|\r?$)", sample, re.M))
    double = len(re.findall(rf'(?:^|{edge})"', sample, re.M))
    return "'" if single > max(double, 2) else '"'


def detect_delimiter(sample: str) -> tuple[str, bool]:
    """The delimiter that splits the sample into the most consistent, then widest, rows."""
    best: tuple[float, int, str] = (0.0, 0, ",")
    for delimiter in DELIMITERS:
        reader = csv.reader(sample.splitlines(keepends=True), delimiter=delimiter, quotechar=_quote_char(sample, delimiter))
        widths = []
        try:
            for row in reader:
                if row:
                    widths.append(len(row))
                if len(widths) >= 200:
                    break
        except csv.Error:
            continue
        split = [w for w in widths if w > 1]
        if not split:
            continue
        width, count = Counter(split).most_common(1)[0]
        best = max(best, (round(count / len(widths), 2), width, delimiter))
    # A single-column file has no delimiter at all, which is not a detection failure.
    plain = not any(d in sample for d in DELIMITERS)
    return best[2], plain or best[0] >= 0.5


def sniff_csv(path: Path, encoding: str | None = None, delimiter: str | None = None) -> CsvDialect:
    enc, enc_sure = (encoding, True) if encoding else detect_encoding(path)
    try:
        with path.open(encoding=enc, errors="replace", newline="") as handle:
            sample = handle.read(200_000)
    except (LookupError, UnicodeError) as exc:
        raise AppError("VALIDATION_ERROR", f"The encoding “{enc}” cannot read this file.") from exc
    if len(sample) == 200_000:
        sample = sample[: sample.rfind("\n") + 1] or sample
    found, sure = (delimiter, True) if delimiter else detect_delimiter(sample)
    return CsvDialect(enc, found, _quote_char(sample, found), enc_sure, sure)


def _split(line: str, dialect: CsvDialect) -> list[str]:
    """One line on its own. With an unpaired quote the quotes mean nothing, so only the separator counts."""
    if line.count(dialect.quote) % 2:
        return [c.strip().strip(dialect.quote) for c in line.split(dialect.delimiter)]
    return next(csv.reader([line], delimiter=dialect.delimiter, quotechar=dialect.quote), [])


def read_csv(path: Path, dialect: CsvDialect) -> tuple[list[list[Cell]], list[int], list[int]]:
    """(rows, rows repaired after a stray quote, rows that look like several lines joined by one); 1-based.

    An unclosed quote makes a lenient reader swallow every line up to the next quote. The strict reader
    reports it instead; that line is then split on its own and reading goes on with the next one.
    """
    limit = get_config().max_rows_per_table + 50  # room for titles and totals; checked exactly later
    rows: list[list[Cell]] = []
    repaired: list[int] = []
    joined: list[int] = []
    try:
        with path.open(encoding=dialect.encoding, errors="replace", newline="") as handle:
            lines = handle.readlines()
        at = 0  # lines already turned into rows
        while at < len(lines):
            base = at
            reader = csv.reader(islice(lines, base, None), delimiter=dialect.delimiter, quotechar=dialect.quote, strict=True)
            try:
                for row in reader:
                    end = base + reader.line_num
                    rows.append([c.strip() or None for c in row])
                    if end - at > 1 and len(row) > 1 and all(len(_plain(line, dialect)) == len(row) for line in lines[at:end]):
                        joined.append(len(rows))
                    at = end
                    if len(rows) > limit:
                        raise row_limit_error()
            except csv.Error:
                row = _split(lines[at], dialect)
                rows.append([c.strip() or None for c in row])
                if lines[at].count(dialect.quote) % 2:
                    repaired.append(len(rows))
                at += 1
    except csv.Error as exc:
        raise AppError("CORRUPT_FILE", f"The CSV file could not be read near row {len(rows) + 1}.") from exc
    return rows, repaired, joined


def _plain(line: str, dialect: CsvDialect) -> list[str]:
    return line.split(dialect.delimiter)


# --- Excel -------------------------------------------------------------------------------------------

_UNCALCULATED = re.compile(rb"(?:</f>|<f[^>]*/>)\s*(?:<v\s*/>|<v></v>)?\s*</c>")


def _clean(value: Cell) -> Cell:
    if isinstance(value, str):
        return value.strip() or None
    if isinstance(value, time):
        return value.isoformat()
    if isinstance(value, date) and not isinstance(value, datetime):
        return datetime(value.year, value.month, value.day)
    return value


def _has_uncalculated(path: Path, part: str) -> bool:
    with zipfile.ZipFile(path) as archive, archive.open(part.lstrip("/")) as handle:
        return bool(_UNCALCULATED.search(handle.read(4_000_000)))


def read_xlsx(path: Path) -> list[RawSheet]:
    """Every visible sheet with content. Formulas give their cached value; macros are never run."""
    cfg = get_config()
    with path.open("rb") as handle:
        if handle.read(4) == b"\xd0\xcf\x11\xe0":
            raise AppError("FILE_ENCRYPTED", "The workbook is password-protected. Remove the password and upload it again.")
    sheets: list[RawSheet] = []
    try:
        book = openpyxl.load_workbook(path, read_only=True, data_only=True)
        try:
            for sheet in book.worksheets:
                if sheet.sheet_state != "visible":
                    continue
                sheet.reset_dimensions()  # some exporters write a wrong size, which would hide cells
                rows: list[list[Cell]] = []
                blank = 0
                for values in sheet.iter_rows(values_only=True):
                    row = [_clean(v) for v in values]
                    while row and row[-1] is None:
                        row.pop()
                    blank = 0 if row else blank + 1
                    rows.append(row)
                    if len(rows) - blank > cfg.max_rows_per_table + 50:
                        raise row_limit_error()
                    if blank > 10_000:
                        break  # formatting far below the data
                while rows and not rows[-1]:
                    rows.pop()
                if not rows:
                    continue
                formats: dict[int, Counter[str]] = {}
                for cells in sheet.iter_rows(max_row=200):
                    for index, cell in enumerate(cells):
                        if isinstance(cell.value, int | float) and not isinstance(cell.value, bool):
                            formats.setdefault(index, Counter())[cell.number_format] += 1
                part = getattr(sheet, "_worksheet_path", "")
                sheets.append(RawSheet(sheet.title, rows, {i: c.most_common(1)[0][0] for i, c in formats.items()},
                                       bool(part) and _has_uncalculated(path, part)))
        finally:
            book.close()
    except AppError:
        raise
    except Exception as exc:  # openpyxl raises many unrelated types on damaged files
        raise AppError("CORRUPT_FILE", "The workbook is damaged and could not be read.") from exc
    if len(sheets) > cfg.max_sheets:
        raise AppError("TOO_MANY_SHEETS", f"The workbook has {len(sheets)} sheets with data; the limit is {cfg.max_sheets}.")
    return sheets
