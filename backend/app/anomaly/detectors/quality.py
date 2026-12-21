"""Data-quality detectors: duplicates, probable typos, gaps and impossible values."""

from collections import defaultdict
from datetime import date, datetime

import numpy as np
import pandas as pd

from app.anomaly.common import MAX_ROW_IDS, Finding, Report, Thresholds, present, show, title
from app.anomaly.detectors.timeseries import FREQUENCY, Granularity

MAX_SETS = 50


def duplicate_rows(table: pd.DataFrame) -> Report:
    """Rows equal in every column. The index holds source row numbers."""
    if len(table) < 2 or table.shape[1] < 1:
        return Report()
    codes = pd.DataFrame({c: pd.factorize(table[c], use_na_sentinel=True)[0] for c in table.columns}, index=table.index)
    repeated = codes[codes.duplicated(keep=False)]
    sets: dict[tuple[int, ...], list[int]] = defaultdict(list)
    for row, key in zip(repeated.index, repeated.itertuples(index=False, name=None), strict=True):
        sets[key].append(int(row))
    method = "Exact comparison of all columns"
    if len(sets) > MAX_SETS:
        extra = len(repeated) - len(sets)
        rows = [r for group in sets.values() for r in group[1:]]
        return Report([Finding("DUPLICATE_ROW", method, None, float(len(sets)), "MEDIUM",
                               f"{len(sets):,} different rows occur more than once, {extra:,} surplus copies in total. If each row "
                               "should be unique, totals are too high.", None, rows[:MAX_ROW_IDS], len(repeated))])
    return Report([
        Finding("DUPLICATE_ROW", method, None, float(len(rows)), "MEDIUM",
                f"Source rows {_listed(rows)} are identical in every column. If this is the same record entered "
                f"{'twice' if len(rows) == 2 else f'{len(rows)} times'}, totals are too high.",
                None, rows[:MAX_ROW_IDS], len(rows), observed=float(len(rows)), high=1.0, low=1.0)
        for rows in sorted(sets.values(), key=lambda r: (-len(r), r[0]))
    ])


def _listed(rows: list[int]) -> str:
    shown = [str(r) for r in rows[:5]]
    return " and ".join(shown) if len(rows) == 2 else ", ".join(shown) + (" and others" if len(rows) > 5 else "")


def distance(a: str, b: str, limit: int) -> int:
    """Edits between two words; swapping two neighbouring letters counts as one. Stops above `limit`."""
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    before: list[int] = []
    previous = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        current = [i]
        for j, y in enumerate(b, 1):
            cost = min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (x != y))
            if i > 1 and j > 1 and x == b[j - 2] and a[i - 2] == y:
                cost = min(cost, before[j - 2] + 1)
            current.append(cost)
        if min(current) > limit:
            return limit + 1
        before, previous = previous, current
    return previous[-1]


def _fold(text: str) -> str:
    return " ".join(text.casefold().split())


def _similar(rare: str, common: str) -> bool:
    """Two edits in "Nroth" are a typo; two edits in "A1" are a different code."""
    a, b = _fold(rare), _fold(common)
    if a == b:
        return True
    if [c for c in a if c.isdigit()] != [c for c in b if c.isdigit()]:
        return False  # "Model 3" and "Model 4" differ on purpose
    limit = 2 if min(len(a), len(b)) >= 7 else 1 if min(len(a), len(b)) >= 4 else 0
    return limit > 0 and distance(a, b, limit) <= limit


def rare_categories(values: pd.Series, column: str, t: Thresholds) -> Report:
    """Rare labels that look like a frequent one: probable typos or inconsistent spelling."""
    texts = values.dropna().astype(str)
    if len(texts) < t.min_points:
        return Report(skipped=f"{title(column)} has only {len(texts)} values; at least {t.min_points} are needed")
    counts = texts.value_counts()
    total = int(counts.sum())
    frequent = [(str(v), int(n)) for v, n in counts.items() if n / total >= t.rare_share]
    folded = {_fold(v): (v, n) for v, n in reversed(frequent)}
    report = Report()
    for value, n in counts.items():
        value, n = str(value), int(n)
        same = folded.get(_fold(value))
        if same and same[0] != value and same[1] >= 5 * n:
            match = same  # only case or spacing differs, so it is certain even when it is not so rare
        elif n / total < t.rare_share:
            match = next(((v, m) for v, m in frequent if m >= 5 * n and _similar(value, v)), None)  # type: ignore[assignment]
        else:
            continue
        if match is None:
            continue
        rows = [int(r) for r in texts.index[texts == value]]
        report.findings.append(Finding(
            "RARE_CATEGORY", "Rare value within two letters of a frequent one", column, float(match[1] / n), "LOW",
            f"{title(column)} “{value}” occurs in {n:,} {'row' if n == 1 else 'rows'} and looks like “{match[0]}”, which occurs in "
            f"{match[1]:,}. Probably a typing error or an inconsistent label.", None, rows[:MAX_ROW_IDS], n,
            observed=float(n), context={"value": value, "similar": match[0]}))
    if not report.findings and len(counts) > 1 and 1 / total >= t.rare_share:  # even a single occurrence is no rarity here
        report.skipped = f"{title(column)} has only {total} values, too few to tell a rare label from a common one"
    return report


def missing_granularity(times: pd.Series) -> Granularity | None:
    """The finest period with enough rows (median of 20) for a share of empty cells to mean something."""
    for option in ("DAY", "WEEK", "MONTH"):
        counts = times.dt.to_period(FREQUENCY[option]).value_counts()
        if len(counts) >= 6 and counts.median() >= 20:
            return option  # type: ignore[return-value]
    return None


def missing_shares(values: pd.Series, times: pd.Series, granularity: Granularity) -> pd.DataFrame:
    known = times.notna()
    periods = times[known].dt.to_period(FREQUENCY[granularity])
    return values[known].isna().groupby(periods).agg(["mean", "sum", "count"]).sort_index()


def missing_spikes(values: pd.Series, times: pd.Series, column: str, t: Thresholds, time_column: str = "") -> Report:
    """Runs of periods in which a column is empty far more often than overall."""
    times = pd.to_datetime(times)
    empty = values.isna()
    overall = float(empty.mean()) if len(values) else 0.0
    step = missing_granularity(times.dropna()) if 0 < overall < 1 and len(values) >= t.min_points else None
    if step is None:
        return Report(skipped=f"too few rows per period to see where {title(column).lower()} is empty more often") if 0 < overall < 1 else Report()
    shares = missing_shares(values, times, step)
    limit = max(3 * overall, 0.2)
    flagged = shares[(shares["mean"] >= 0.2) & (shares["mean"] > 3 * overall) & (shares["count"] >= 5)]
    runs: list[list[pd.Period]] = []
    for period in flagged.index:
        if runs and (period - runs[-1][-1]).n == 1:
            runs[-1].append(period)
        else:
            runs.append([period])
    report = Report()
    periods = times.dt.to_period(FREQUENCY[step])
    for run in runs:
        part = flagged.loc[run]
        share = float(part["sum"].sum() / part["count"].sum())
        start, end = run[0].start_time.date(), min(run[-1].end_time, times.max()).date()
        rows = values.index[empty & periods.isin(run)]
        report.findings.append(Finding(
            "MISSING_SPIKE", f"Share of empty cells per {step.lower()} against the whole column", column, share / overall, "MEDIUM",
            f"{title(column)} is empty in {share:.0%} of the rows from {start} to {end}, compared with {overall:.1%} overall.",
            None, [int(r) for r in rows[:MAX_ROW_IDS]], len(rows), str(start), str(end), share, 0.0, min(1.0, limit),
            {"granularity": step, "time_column": time_column}))
    report.findings.sort(key=lambda f: -f.score)
    return report


def invalid_values(values: pd.Series, column: str, t: Thresholds, *, unit: str | None = None, is_date: bool = False,
                   today: date | None = None) -> Report:
    """Single values that break a rule which at least 99% of the column follows."""
    if is_date:
        return _invalid_dates(values, column, t, today or date.today())
    numbers = present(values)
    if len(numbers) < t.min_points:
        return Report(skipped=f"{title(column)} has only {len(numbers)} values; at least {t.min_points} are needed")
    report = Report()

    def add(bad: pd.Series, rule: str, low: float | None, high: float | None, method: str) -> None:
        for row, value in bad.items():
            away = abs(float(value) - (low if low is not None and value < low else high or 0.0))
            report.findings.append(Finding(
                "INVALID_VALUE", method, column, min(away / spread, 1e6), "MEDIUM",
                f"{title(column)} in source row {row} is {show(float(value), unit)}, although {rule}.", None, [int(row)], 1,  # type: ignore[call-overload]
                observed=float(value), low=low, high=high))

    spread = float(np.median(np.abs(numbers))) or 1.0
    negative = numbers[numbers < 0]
    percent = unit == "%" or bool(set(column.split("_")) & {"pct", "percent", "percentage"})
    if 0 < len(negative) <= 0.01 * len(numbers):
        add(negative, f"{_share(1 - len(negative) / len(numbers))} of the values are zero or more", 0.0, None,
            "Sign check: the column is at least 99% non-negative")
    if percent:
        top = 1.0 if unit == "%" or (numbers.abs() <= 1).mean() >= 0.99 else 100.0
        outside, within = numbers[numbers > top], float(numbers.between(0, top).mean())
        if len(outside) and within >= 0.99:  # a growth rate may well be negative or above 100%
            add(outside, f"percentages normally lie between 0% and 100% and {_share(within)} of the values do",
                0.0, top, "Range check: at least 99% of the percentages are between 0% and 100%")
    return report


def _share(value: float) -> str:
    return f"{np.floor(value * 1000) / 10:.1f}%"


def impossible_dates(values: pd.Series, t: Thresholds) -> set[int]:
    """Rows whose date is certainly wrong. Anything that looks at periods leaves them out."""
    return {r for f in _invalid_dates(values, "", t, date.today()).findings for r in f.row_ids}


def _invalid_dates(values: pd.Series, column: str, t: Thresholds, today: date) -> Report:
    moments = pd.to_datetime(values).dropna()
    if len(moments) < t.min_points:
        return Report(skipped=f"{title(column)} has only {len(moments)} values; at least {t.min_points} are needed")
    report = Report()
    early, late = datetime(1990, 1, 1), datetime(today.year, today.month, today.day, 23, 59, 59)
    for bad, reason in ((moments[moments < early], "before 1990"), (moments[moments > late], "in the future")):
        if not 0 < len(bad) <= 0.01 * len(moments):
            continue  # a column of birth dates or deadlines is not wrong
        for row, value in bad.items():
            report.findings.append(Finding(
                "INVALID_VALUE", "Date check: at least 99% of the dates are between 1990 and today", column,
                abs((value - (early if value < early else late)).days) / 365.25, "MEDIUM",
                f"{title(column)} in source row {row} is {value.date()}, which is {reason}, unlike the rest of the column.",
                None, [int(row)], 1, str(value.date()), str(value.date())))  # type: ignore[call-overload]
    return report
