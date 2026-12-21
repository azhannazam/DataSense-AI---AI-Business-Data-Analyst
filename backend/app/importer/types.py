"""Value parsing, column type inference and conversion.

Every parser works on one value and returns None when it does not apply. Columns are processed through
their distinct values, so repeated values cost nothing extra.
"""

import math
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

import numpy as np
import pandas as pd

SAMPLE_ALL_BELOW = 100_000
TRUE, FALSE = {"true", "yes", "y", "t", "1"}, {"false", "no", "n", "f", "0"}
CURRENCY = {"$": "USD", "€": "EUR", "£": "GBP", "¥": "JPY", "₹": "INR", "₱": "PHP", "₩": "KRW", "₫": "VND", "฿": "THB",
            "US$": "USD", "A$": "AUD", "C$": "CAD", "HK$": "HKD", "S$": "SGD", "R$": "BRL", "RM": "MYR", "Rp": "IDR"}
CODES = ("USD EUR GBP JPY INR PHP AUD CAD SGD HKD CNY KRW CHF SEK NOK DKK MYR IDR THB VND BRL MXN ZAR AED SAR "
         "NZD PLN CZK TRY").split()
_SYMBOL = "|".join(re.escape(s) for s in sorted([*CURRENCY, *CODES], key=len, reverse=True))
_LEAD = re.compile(rf"^({_SYMBOL})\s*")
_TRAIL = re.compile(rf"\s*({_SYMBOL})$")
_DIGITS = {
    "POINT": re.compile(r"^(?:\d{1,3}(?:[,\s'’]\d{3})+|\d{1,2}(?:,\d{2})+,\d{3}|\d+)?(?:\.\d+)?$"),  # also Indian 1,23,456
    "COMMA": re.compile(r"^(?:\d{1,3}(?:[.\s'’]\d{3})+|\d+)?(?:,\d+)?$"),
}
_SCIENTIFIC = re.compile(r"^[+-]?\d+(?:\.\d+)?[eE][+-]?\d+$")
_PLAIN = re.compile(r"^-?(?:0|[1-9]\d*)(?:\.\d+)?$")
_LEADING_ZERO = re.compile(r"^[+-]?0\d+$")
_PHONE = re.compile(r"^\+\d{8,15}$")
INT64 = 2**63


def parse_number(value: Any, style: str = "POINT") -> tuple[float, str | None] | None:
    """(number, unit). Percentages become fractions with unit "%"."""
    if type(value) is str and (value.isdecimal() and value.isascii() or (style == "POINT" and _PLAIN.match(value))):
        return float(value), None  # the common case, and the one that decides how long a large import takes
    if isinstance(value, bool) or isinstance(value, datetime):
        return None
    if isinstance(value, int | float | np.number):
        return (float(value), None) if math.isfinite(value) else None
    text = str(value).replace(" ", " ").replace(" ", " ").replace("−", "-").strip()
    if not text or not any(c.isdigit() for c in text):
        return None
    if _SCIENTIFIC.match(text):
        number = float(text)
        return (number, None) if math.isfinite(number) else None
    sign, unit = 1, None
    bracketed = text.startswith("(") and text.endswith(")")
    if bracketed:
        text = text[1:-1].strip()
    for _ in range(2):  # the sign can sit on either side of the currency symbol: -$5, $-5
        if text[:1] in "+-" and text:
            sign, text = (-sign if text[0] == "-" else sign), text[1:].strip()
        if unit is None and (match := _LEAD.match(text)):
            unit, text = match.group(1), text[match.end():]
    if text.endswith("%"):
        unit, text = "%", text[:-1].strip()
    elif unit is None and (match := _TRAIL.search(text)):
        unit, text = match.group(1), text[: match.start()]
    if text.endswith("-"):
        sign, text = -sign, text[:-1].strip()
    if not text or not _DIGITS[style].match(text) or not any(c.isdigit() for c in text):
        return None
    if style == "POINT":
        text = re.sub(r"[,\s'’]", "", text)
    else:
        text = re.sub(r"[.\s'’]", "", text).replace(",", ".")
    number = (-1 if bracketed else sign) * float(text)  # (-5) is written twice negative but means -5
    return (number / 100, "%") if unit == "%" else (number, CURRENCY.get(unit or "", unit))


def parse_whole(value: Any, style: str = "POINT") -> int | None:
    """The exact whole number. Going through a float would change numbers above 2^53."""
    if type(value) is str and len(value) < 19 and value.isdecimal() and value.isascii():
        return int(value)
    result = parse_number(value, style)
    if result is None or result[0] != int(result[0]) or abs(result[0]) >= INT64:
        return None
    if abs(result[0]) < 2**53 or isinstance(value, float | np.floating):
        return int(result[0])
    if isinstance(value, str):
        if _SCIENTIFIC.match(value.strip()):
            return int(result[0])
        digits = int(re.sub(r"\D", "", value.split("." if style == "POINT" else ",")[0]))
        value = -digits if result[0] < 0 else digits
    return int(value) if abs(int(value)) < INT64 else None


def keeps_as_text(value: Any) -> bool:
    """Account codes and long identifiers lose information as numbers."""
    if isinstance(value, int) and not isinstance(value, bool):
        return abs(value) > 999_999_999_999_999
    if not isinstance(value, str):
        return False
    return bool(_LEADING_ZERO.match(value) or _PHONE.match(value)) or (value.lstrip("+-").isdigit() and len(value.lstrip("+-")) > 15)


def parse_bool(value: Any) -> bool | None:
    if isinstance(value, bool | np.bool_):
        return bool(value)
    text = str(value).strip().lower()
    text = text[:-2] if text in ("1.0", "0.0") else text
    return True if text in TRUE else False if text in FALSE else None


_MONTHS = {m: i for i, names in enumerate(
    ("jan january", "feb february", "mar march", "apr april", "may", "jun june", "jul july", "aug august",
     "sep sept september", "oct october", "nov november", "dec december"), 1) for m in names.split()}
_TIME = r"(?:[T ,]+(?P<h>\d{1,2}):(?P<mi>\d{2})(?::(?P<s>\d{2})(?:[.,](?P<f>\d{1,9}))?)?\s*(?P<ap>[AaPp][Mm])?\s*(?:Z|[+-]\d{2}:?\d{2})?)?"
_ISO = re.compile(rf"^(?P<y>\d{{4}})([-/.])(?P<m>\d{{1,2}})\2(?P<d>\d{{1,2}}){_TIME}$")
_NUMERIC = re.compile(rf"^(?P<a>\d{{1,2}})([-/.])(?P<b>\d{{1,2}})\2(?P<y>\d{{4}}|\d{{2}}){_TIME}$")
_DAY_MONTH = re.compile(rf"^(?:[A-Za-z]{{3,9}},?\s+)?(?P<d>\d{{1,2}})(?:st|nd|rd|th)?[-/ ]+(?P<mon>[A-Za-z]{{3,9}})\.?[-/ ,]+(?P<y>\d{{4}}|\d{{2}}){_TIME}$")
_MONTH_DAY = re.compile(rf"^(?:[A-Za-z]{{3,9}},\s+)?(?P<mon>[A-Za-z]{{3,9}})\.?[-/ ]+(?P<d>\d{{1,2}})(?:st|nd|rd|th)?,?[-/ ]+(?P<y>\d{{4}}){_TIME}$")
_MONTH_YEAR = re.compile(r"^(?P<mon>[A-Za-z]{3,9})[-/ ,]+(?P<y>\d{4})$")


def parse_datetime(value: Any, order: str = "DMY", serials: bool = False) -> datetime | None:
    """ISO first, then numeric dates in the given order, then month names. Zone offsets are dropped."""
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):  # an Excel serial only when the user asked for a date
        return datetime(1899, 12, 30) + timedelta(days=float(value)) if serials and 1 <= value < 110_000 else None
    text = str(value).strip()
    if not text or not any(c.isdigit() for c in text) or len(text) > 60:
        return None
    if match := _ISO.match(text):
        parts = match.groupdict()
        year, month, day = int(parts["y"]), int(parts["m"]), int(parts["d"])
    elif match := _NUMERIC.match(text):
        parts = match.groupdict()
        first, second = int(parts["a"]), int(parts["b"])
        day, month = (first, second) if order == "DMY" else (second, first)
        year = int(parts["y"])
    elif match := (_DAY_MONTH.match(text) or _MONTH_DAY.match(text) or _MONTH_YEAR.match(text)):
        parts = match.groupdict()
        month = _MONTHS.get(parts["mon"].lower(), 0)
        year, day = int(parts["y"]), int(parts.get("d") or 1)
    else:
        return None
    if len(parts["y"]) == 2:
        year += 2000 if year < 70 else 1900
    hour = int(parts.get("h") or 0)
    if half := parts.get("ap"):
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.lower() == "pm" else 0)
    try:
        parsed = datetime(year, month, day, hour, int(parts.get("mi") or 0), int(parts.get("s") or 0),
                          int((parts.get("f") or "0").ljust(6, "0")[:6]))
    except ValueError:
        return None
    return parsed if year >= 1678 else None  # older years are nearly always typing errors


def date_order_votes(values: list[Any]) -> Counter[str]:
    """DMY or MDY for each numeric date whose day part exceeds 12; AMBIGUOUS for the others."""
    votes: Counter[str] = Counter()
    for value in values:
        if isinstance(value, str) and (match := _NUMERIC.match(value.strip())):
            first, second = int(match["a"]), int(match["b"])
            if first > 12 >= second:
                votes["DMY"] += 1
            elif second > 12 >= first:
                votes["MDY"] += 1
            elif first != second:
                votes["AMBIGUOUS"] += 1
    return votes


# Three digits after a single mark decide nothing ("1,500"), except after a zero: "0,125" is always a decimal.
_COMMA_STYLE = re.compile(r"\d\.\d{3},\d+\D*$|^\D*\d+,(?:\d{1,2}|\d{4,})\D*$|^\D*0,\d+\D*$|^\D*\d{1,3}(?:\.\d{3}){2,}\D*$")
_POINT_STYLE = re.compile(r"\d,\d{3}\.\d+\D*$|^\D*\d+\.(?:\d{1,2}|\d{4,})\D*$|^\D*0\.\d+\D*$|^\D*\d{1,3}(?:,\d{3}){2,}\D*$")
_UNDECIDED = re.compile(r"^\D*[1-9]\d{0,2}[.,]\d{3}\D*$")
_GROUP_SPACE = re.compile(r"(?<=\d)\s(?=\d{3}(?:\D|$))")


def decimal_style_votes(values: list[Any]) -> Counter[str]:
    """COMMA and POINT for numbers that show their style; UNDECIDED for ones such as "1.037"."""
    votes: Counter[str] = Counter()
    for value in values:
        if isinstance(value, str) and len(value) < 40 and any(c.isdigit() for c in value):
            value = _GROUP_SPACE.sub("", value)
            if _COMMA_STYLE.search(value) and parse_number(value, "COMMA"):
                votes["COMMA"] += 1
            elif _POINT_STYLE.search(value) and parse_number(value, "POINT"):
                votes["POINT"] += 1
            elif _UNDECIDED.match(value) and parse_number(value, "POINT"):
                votes["UNDECIDED"] += 1
    return votes


# --- columns -----------------------------------------------------------------------------------------


def sample_of(column: pd.Series) -> pd.Series:
    values = column.dropna()
    if len(values) < SAMPLE_ALL_BELOW:
        return values
    half = SAMPLE_ALL_BELOW // 2
    return pd.concat([values.iloc[:half], values.iloc[half:].sample(half, random_state=7)])


def infer(column: pd.Series, style: str, order: str, flag_name: bool = False) -> str:
    """Section 9.1.2. A column of only 0 and 1 is BOOLEAN only when its name reads like a flag.

    Long columns are typed from a sample, then every distinct value is checked for the rare one that the
    type would silently change: a leading zero, a decimal or a time of day.
    """
    found = _infer(column, style, order, flag_name)
    if len(column) <= SAMPLE_ALL_BELOW or found not in ("INTEGER", "DECIMAL", "DATE"):
        return found
    distinct = column.dropna().unique().tolist()
    if found == "DATE":
        return "DATETIME" if any(_has_time(v, order) for v in distinct) else found
    if any(keeps_as_text(v) for v in distinct):
        return "TEXT"
    if found == "INTEGER" and any(_has_decimals(v, style) or _too_big(v, style) for v in distinct):
        return "DECIMAL"
    return found


def _has_time(value: Any, order: str) -> bool:
    if isinstance(value, str) and ":" not in value:
        return False
    moment = parse_datetime(value, order)
    return moment is not None and (moment.hour, moment.minute, moment.second, moment.microsecond) != (0, 0, 0, 0)


def _too_big(value: Any, style: str) -> bool:
    if isinstance(value, str) and len(value) < 19 and "e" not in value.lower():
        return False
    number = parse_number(value, style)
    return number is not None and abs(number[0]) >= INT64


def _infer(column: pd.Series, style: str, order: str, flag_name: bool) -> str:
    counts: Counter[Any] = Counter(sample_of(column).tolist())
    total = counts.total()
    if not total:
        return "TEXT"

    def share(test: Callable[[Any], bool]) -> float:
        return sum(int(n) for v, n in counts.items() if test(v)) / total

    distinct = list(counts)
    if share(lambda v: parse_bool(v) is not None) >= 0.98:
        digits_only = all(str(v) in ("0", "1", "0.0", "1.0") for v in distinct if parse_bool(v) is not None)
        if not digits_only or flag_name or any(isinstance(v, bool) for v in distinct):
            return "BOOLEAN"
    if any(keeps_as_text(v) for v in distinct):
        return "TEXT"
    numbers = {v: parse_number(v, style) for v in distinct}
    if share(lambda v: numbers[v] is not None) >= 0.98:
        whole = share(lambda v: (n := numbers[v]) is not None and n[0] == int(n[0]) and n[1] != "%"
                      and abs(n[0]) < INT64 and not _has_decimals(v, style))
        return "INTEGER" if whole >= 0.98 and whole == share(lambda v: numbers[v] is not None) else "DECIMAL"
    dates = {v: parse_datetime(v, order) for v in distinct}
    if share(lambda v: dates[v] is not None) >= 0.95:
        return "DATE" if all(d is None or (d.hour, d.minute, d.second, d.microsecond) == (0, 0, 0, 0)
                             for d in dates.values()) else "DATETIME"
    return "TEXT"


def _has_decimals(value: Any, style: str) -> bool:
    """`12.00` is an amount, not a whole number, even though its value is whole."""
    if isinstance(value, float):
        return not value.is_integer()
    mark = "." if style == "POINT" else ","
    return isinstance(value, str) and bool(re.search(rf"\{mark}\d+\D*$", value))


@dataclass
class Converted:
    values: pd.Series
    failed: np.ndarray
    unit: str | None = None
    units_seen: set[str] = field(default_factory=set)
    examples: list[str] = field(default_factory=list)
    plain: int = 0  # numbers written without a unit


def to_text(value: Any) -> str | None:
    if value is None or (isinstance(value, float) and math.isnan(value)):
        return None
    if isinstance(value, datetime):
        return value.date().isoformat() if (value.hour, value.minute, value.second) == (0, 0, 0) else value.isoformat(" ", "seconds")
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        return str(int(value))
    return str(value)


def convert(column: pd.Series, data_type: str, style: str = "POINT", order: str = "DMY") -> Converted:
    """Convert a raw column. Values that do not parse become NULL and are reported."""
    codes, distinct = pd.factorize(column.to_numpy(dtype=object), use_na_sentinel=True)
    units: Counter[str] = Counter()
    plain = 0
    parsed: Any
    if data_type == "TEXT":
        parsed = np.array([to_text(v) for v in distinct] + [None], dtype=object)
        values = pd.Series(parsed[codes], index=column.index, dtype=object)
    elif data_type in ("INTEGER", "DECIMAL"):
        whole = data_type == "INTEGER"
        numbers = np.zeros(len(distinct) + 1, dtype=np.int64) if whole else np.full(len(distinct) + 1, np.nan)
        missing = np.ones(len(distinct) + 1, dtype=bool)
        counts = np.bincount(codes[codes >= 0], minlength=len(distinct) + 1)
        for i, value in enumerate(distinct):
            result = parse_number(value, style)
            number = None if result is None else parse_whole(value, style) if whole else result[0]
            if result is not None and number is not None:
                numbers[i], missing[i] = number, False
                if result[1]:
                    units[result[1]] += int(counts[i])
                else:
                    plain += int(counts[i])
        values = pd.Series(pd.arrays.IntegerArray(numbers[codes], missing[codes]) if whole else numbers[codes],
                           index=column.index)
    elif data_type in ("DATE", "DATETIME"):
        parsed = [parse_datetime(v, order, serials=True) for v in distinct]
        if data_type == "DATE":
            parsed = [d and d.replace(hour=0, minute=0, second=0, microsecond=0) for d in parsed]
        stamps = np.array([np.datetime64(d, "us") if d else np.datetime64("NaT", "us") for d in parsed]
                          + [np.datetime64("NaT", "us")], dtype="datetime64[us]")
        values = pd.Series(stamps[codes], index=column.index)
    elif data_type == "BOOLEAN":
        parsed = np.array([parse_bool(v) for v in distinct] + [None], dtype=object)
        values = pd.Series(parsed[codes], index=column.index).astype("boolean")
    else:
        raise ValueError(data_type)
    failed = values.isna().to_numpy() & (codes >= 0)
    bad = list(dict.fromkeys(codes[failed].tolist()))[:3]
    return Converted(values, failed, units.most_common(1)[0][0] if units else None, set(units),
                     [str(to_text(distinct[c]))[:40] for c in bad], plain)
